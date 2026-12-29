"""Pipeline: load -> OCR -> extract -> the initial read -> the healing loop (`run_document`).

`process_document` is the INITIAL READ only: a field is `verified` when it passes the verification gate as read
(`heal.judge`: a confirming rule passes, whatever the OCR word confidence; a field no rule checks needs OCR
confidence >= 0.85), else `not_recoverable` with reason "Awaiting healing" (its first reading is kept as attempt 1
of `recovery_history`). A field whose label is not on the page has no record when it is optional and is
`not_recoverable` ("Not found on the document") when it is not. Nothing is re-read, derived or filled here:
`heal.heal_document` is the single healing path, and `run_document` runs both.
"""

import os
import re
import uuid
from collections.abc import Callable
from datetime import date, datetime
from pathlib import Path

import numpy as np
import pytesseract

from app.config import FIELDS, OPTIONAL_FIELDS
from app.confidence import ACCEPT_THRESHOLD
from app.currency import page_currency, with_rupee_sign
from app.derived import ensure_derived
from app.details import Read, find_details
from app.events import read_events
from app.extract import (
    AMOUNT_FIELDS, RATE_LABELS, Candidate, _token, detect_tax_inclusive, document_kind, extract_candidates, mentions_gst,
)
from app.money import parse_amount
from app.heal import (  # noqa: F401  (field_confidence is re-exported for callers of the pipeline)
    AWAITING_HEALING, CLEAR_READING, NOT_FOUND, RULE_FIELDS, HealLimits, confident_note, field_confidence, heal_document, judge, proved, utcnow,
)
from app.history import HistoryDoc
from app.items import read_tables, settle
from app.loader import LoadedPage, load_first_page
from app.ocr import CONFIRM_PASSES, SHARPEN_PASSES, Word, clean_for_reading, erase_rules, ocr_page, ocr_page_enhanced
from app.proof import total_proofs
from app.recovery import VisionProvider
from app.remote_ocr import RULE_PREFERRED, config_from_env, merge_candidates, remote_words, same_text
from app.rules import RULE_INPUTS, amounts_agree, rule_applies, run_rule, text_problem
from app.schema import Attempt, Detail, DocumentResult, Event, FieldRecord, FieldStatus, Source
from app.textlayer import text_words

Texts = dict[str, str | None]


class OcrUnavailable(Exception):
    """Tesseract is not installed or not runnable: nothing can be read, so say so."""


OCR_FAILED_WARNING = "Text recognition failed on page 1, so nothing could be read from it."
REMOTE_FAILED_WARNING = "The second OCR service did not answer, so only the built-in OCR was used."


def _safe_ocr(image: np.ndarray, warnings: list[str]) -> list[Word]:
    try:
        return ocr_page(clean_for_reading(image))
    except pytesseract.TesseractNotFoundError as exc:
        raise OcrUnavailable("Tesseract OCR is not installed or not on the PATH") from exc
    except Exception:  # an unreadable page must not crash the pipeline, but must be said: in a fixed sentence,
        warnings.append(OCR_FAILED_WARNING)  # since an OCR error can carry a temp path or stderr
        return []


# Fields a GST / sales invoice nearly always prints: when the first read misses one, the page is read again enhanced.
KEY_FIELDS = ("invoice_number", "date", "subtotal", "tax", "total")
# A date is confirmed by its FORMAT only, so a wrong digit passes ('12-May-2022' for '12-May-2021', read at 0.16 from a
# JPEG copy was verified in a measured run): an enhanced pass may add a date only when OCR is reasonably sure of it.
ENHANCED_DATE_MIN_CONF = 0.6


UNREADABLE_WARNING = (
    "No invoice details could be read from this document. VERIX reads printed invoices in English: handwriting, "
    "other languages and very poor scans are not supported."
)


def _placed(words: list[Word], number: int, top: int) -> list[Word]:
    """Words read from one page's part of the image, moved to their place in the whole."""
    return [Word(w.text, w.conf, (w.bbox[0], w.bbox[1] + top, w.bbox[2], w.bbox[3] + top), number) for w in words]


def _enhanced(loaded: LoadedPage, index: int, numbers: set[int]) -> list[Word]:
    """One sharpened read of the pages in `numbers` (each costs seconds on a small host, so only those that matter)."""
    return [
        w for number, top, page in loaded.pages() if number in numbers
        for w in _placed(ocr_page_enhanced(page, index), number, top)
    ]


def _fill_missing(loaded: LoadedPage, words: list[Word], candidates: dict[str, Candidate]) -> list[Word]:
    """Enhanced passes (sharpened, enlarged) for a soft page. A pass can only ADD a field the first read did not find;
    it never replaces a reading, and what it adds still has to pass the verification gate like any other reading."""
    ends = {loaded.numbers[0], loaded.numbers[-1]}  # the header is on the first page, the totals on the last
    for index in range(len(SHARPEN_PASSES)):
        if all(f in candidates for f in KEY_FIELDS):
            break
        try:
            extra = _enhanced(loaded, index, ends)
        except Exception:  # an enhanced pass is a bonus: the first read stands if it cannot run
            break
        found = extract_candidates(extra)
        for field in KEY_FIELDS:
            if field not in candidates and field in found:
                if field == "date" and found[field].conf < ENHANCED_DATE_MIN_CONF:
                    continue
                candidates[field] = found[field]
        words = words + extra
    return words


def _confirm_disputed(
    loaded: LoadedPage, candidates: dict[str, Candidate], theirs: dict[str, Candidate], agreed: set[str]
) -> None:
    """A blurry first read can spoil a name the second engine reads cleanly ('Retesh Exterprses'). Read the page again
    sharpened: a pass that gives the second engine's text exactly is the built-in engine agreeing with it."""
    disputed = [f for f, c in theirs.items() if f not in RULE_PREFERRED and f not in agreed and f in candidates and c.text]
    for index in range(len(CONFIRM_PASSES)):
        if not disputed:
            return
        try:
            pages = {loaded.page_of((candidates[f].bbox[1] + candidates[f].bbox[3]) / 2) for f in disputed}
            found = extract_candidates(_enhanced(loaded, index, pages))
        except Exception:  # a bonus pass: without it the field stays as the two first reads left it
            return
        for field in list(disputed):
            mine = found.get(field)
            if mine is not None and mine.conf > 0 and same_text(mine.text, theirs[field].text):  # conf 0: not a name
                candidates[field] = Candidate(
                    field, theirs[field].text, max(mine.conf, ACCEPT_THRESHOLD), candidates[field].bbox
                )
                agreed.add(field)
                disputed.remove(field)


def _no_tax_printed(candidates: dict[str, Candidate], words: list[Word]) -> bool:
    """A plain bill: no tax line, no tax word anywhere, and the subtotal alone gives the total. When the sum does not
    come out, a tax line may have been missed, so the tax stays a field that could not be read."""
    if "tax" in candidates or mentions_gst(words) or any(_token(w) in RATE_LABELS for w in words):
        return False
    amounts = {f: parse_amount(candidates[f].text) for f in ("subtotal", "total", "discount", "shipping") if f in candidates}
    if any(v is None for v in amounts.values()) or not {"subtotal", "total"} <= amounts.keys():
        return False
    return amounts_agree(amounts["subtotal"] - amounts.get("discount", 0) + amounts.get("shipping", 0), amounts["total"])


HALVES_MIN_CONF = 0.7
_HALVES = re.compile(r"tax is CGST (\S+) \+ SGST (\S+)")


def equal_halves(note: str) -> bool:
    """CGST and SGST are always the same amount, printed twice: when both are read alike, the tax was read right."""
    m = _HALVES.fullmatch(note)
    return bool(m) and parse_amount(m[1]) is not None and parse_amount(m[1]) == parse_amount(m[2])


def _initial_read(path: Path, loaded: LoadedPage, today: date) -> tuple[DocumentResult, list[Word], list[list[Word]]]:
    warnings = []
    if loaded.page_count > len(loaded.numbers):
        read = ", ".join(str(n) for n in loaded.numbers)
        warnings.append(f"Only {'pages' if len(loaded.numbers) > 1 else 'page'} {read} of {loaded.page_count} processed")
    words = [w for number, top, page in loaded.pages() for w in _placed(_safe_ocr(page, warnings), number, top)]
    candidates = extract_candidates(words)
    reads = [words]  # one list per read: what a whole LINE says is judged on each, since mixed reads double every word
    if words:  # no words at all = nothing to enhance (a blank page, a failed read)
        words = _fill_missing(loaded, words, candidates)
        reads.append(words[len(reads[0]):])
    agreed: set[str] = set()
    service = config_from_env(os.environ)
    if service is not None:  # the optional second engine (PaddleOCR service): the page image is sent only when it is set up
        second = []
        for number, top, page in loaded.pages():
            answer = remote_words(page, service)
            if answer is None:  # it is not answering: do not wait for it again on the next page
                warnings.append(REMOTE_FAILED_WARNING)
                break
            second += _placed(answer, number, top)
        if second:
            theirs = extract_candidates(second)
            candidates, agreed = merge_candidates(candidates, theirs, today)
            _confirm_disputed(loaded, candidates, theirs, agreed)
            words = words + second  # for the page-wide word checks below (a GST word); nothing re-reads them
            reads.append(second)
    if OCR_FAILED_WARNING not in warnings and not any(f in candidates for f in KEY_FIELDS):
        warnings.append(UNREADABLE_WARNING)
    inclusive = any(detect_tax_inclusive(read) for read in reads)
    # A field the page is expected to carry gets a record even when unread; the GSTIN only on a GST invoice (a US or
    # EU invoice prints none, and its absence must not make the document partial).
    absent = set() if mentions_gst(words) else {"gstin"}
    if _no_tax_printed(candidates, words):
        absent.add("tax")
    expected = [f for f in FIELDS if f not in OPTIONAL_FIELDS and f not in absent]
    # A key means "the page has this line": an optional line the page does not print has no key, so the
    # totals check does not read it (an unreadable printed discount, by contrast, has a None value).
    texts: Texts = {
        f: (candidates[f].text or None) if f in candidates else None
        for f in FIELDS if f in candidates or f in expected
    }
    records: dict[str, FieldRecord] = {}
    proofs = total_proofs(reads)

    def record(field: str, rate: str | None) -> FieldRecord:
        cand = candidates[field]
        text = cand.text or None
        source = Source(page=loaded.page_of((cand.bbox[1] + cand.bbox[3]) / 2), bbox=list(cand.bbox))
        if text is not None:
            if field in RULE_FIELDS:
                state, notes = judge(field, text, texts, today, inclusive=inclusive, rate=rate)
                if field == "total" and state != "passed" and (proof := proved(text, state, proofs)):
                    state, notes = "passed", [proof]
                elif field == "date" and state == "passed" and cand.conf < CLEAR_READING:
                    state, notes = "not_checked", []  # its format cannot show a misread digit: read it again first
                elif field == "tax" and state == "not_checked" and cand.conf >= HALVES_MIN_CONF and equal_halves(cand.note):
                    state, notes = "passed", ["agreement: CGST and SGST are printed on a line each with the same amount"]
            elif field in agreed and text_problem(field, text) is None:
                state, notes = "passed", ["two independent OCR engines read the same text"]
            elif cand.conf >= ACCEPT_THRESHOLD and text_problem(field, text) is None:
                state, notes = "passed", [confident_note(cand.conf, "ocr")]
            else:
                state, notes = "not_checked", []
            if state == "passed":
                if cand.note:
                    notes = [cand.note, *notes]
                return FieldRecord(
                    field=field, original_value=text, final_value=text, status=FieldStatus.VERIFIED, method="ocr",
                    source=source, checks_passed=notes,
                )
        return FieldRecord(
            field=field, original_value=text, final_value=None, status=FieldStatus.NOT_RECOVERABLE,
            reason=AWAITING_HEALING, source=source,
            recovery_history=[Attempt(attempt=1, method="ocr", result=text, confidence=cand.conf if text else None)],
        )

    if "tax_rate" in candidates:  # first: a verified printed rate can confirm amounts (rate_consistency)
        records["tax_rate"] = record("tax_rate", None)
    rate = records["tax_rate"].final_value if "tax_rate" in records else None
    for field in FIELDS:
        if field in records:
            continue
        if field in candidates:
            records[field] = record(field, rate)
        elif field in expected:
            records[field] = FieldRecord(
                field=field, original_value=None, final_value=None, status=FieldStatus.NOT_RECOVERABLE, reason=NOT_FOUND,
            )

    ordered = [records[f] for f in FIELDS if f in records]
    read_texts: Texts = {r.field: r.final_value if r.final_value is not None else r.original_value for r in ordered}
    ordered = [
        r.model_copy(update={
            "confidence": field_confidence(
                r, candidates[r.field].conf if r.field in candidates else None, read_texts, today, inclusive, rate,
            )
        })
        for r in ordered
    ]
    confirmed: Texts = {r.field: r.final_value for r in ordered}
    result = DocumentResult(
        id=uuid.uuid4().hex,
        filename=path.name,
        fields=ordered,
        rule_results=[run_rule(name, confirmed, today, inclusive=inclusive) for name in RULE_INPUTS
                      if rule_applies(name, records)],
        tax_inclusive=inclusive,
        kind=next((kind for read in reads if (kind := document_kind(read)) != "invoice"), "invoice"),
        currency=page_currency(words, texts.get("total")),
        warnings=warnings,
        validated_on=today.isoformat(),
    )
    return ensure_derived(result, today), words, reads


def _show_rupees(result: DocumentResult) -> None:
    """The accepted amounts of a rupee page, with the sign OCR misread put right. `original_value` keeps the reading."""
    for record in result.fields:
        if record.field in AMOUNT_FIELDS and record.final_value:
            record.final_value = with_rupee_sign(record.final_value)
        if record.evidence and record.evidence.inputs:
            record.evidence.inputs = {
                k: with_rupee_sign(v) if k in AMOUNT_FIELDS else v for k, v in record.evidence.inputs.items()
            }


def _items_without_grid(loaded: LoadedPage, result: DocumentResult) -> None:
    """One more read for the item list alone, with the grid lines erased, on a page that has them."""
    try:
        words = [
            w for number, top, page in loaded.pages() if (plain := erase_rules(page)) is not None
            for w in _placed(ocr_page(plain), number, top)
        ]
    except Exception:  # a bonus read: without it the invoice simply has no item list
        return
    if words:
        items, note = settle([read_tables(words)], result)
        if items:
            result.items, result.items_note = items, note


def _details(loaded: LoadedPage, result: DocumentResult, reads: list[list[Word]], layer: list[Word] | None) -> list[Detail]:
    names = ["first reading", *["sharpened reading"] * (len(reads) - 1)]
    found = [Read(name, words) for name, words in zip(names, reads) if words]
    if layer:
        found.append(Read("PDF's own text", layer))
    try:
        return find_details(found, result, loaded.page_of)
    except Exception:  # an extra: the invoice is read without it
        return []


def process_document(path: Path, *, today: date | None = None, loaded: LoadedPage | None = None) -> DocumentResult:
    """The initial read of page 1 (see the module docstring). Healing is `heal.heal_document`."""
    path = Path(path)
    return _initial_read(path, loaded or load_first_page(path), today or date.today())[0]


def run_document(
    path: Path,
    *,
    vision: VisionProvider | None = None,
    history: list[HistoryDoc] | None = None,
    limits: HealLimits | None = None,
    progress: Callable[[Event], None] | None = None,
    now: Callable[[], datetime] | None = None,
    today: date | None = None,
    clock: Callable[[], float] | None = None,
    loaded: LoadedPage | None = None,
    on_words: Callable[[list[Word], list[Word] | None], None] | None = None,
) -> tuple[DocumentResult, np.ndarray]:
    """Load -> OCR (+ the PDF text layer) -> initial read -> heal. Returns the result and the page image.

    `loaded` is the page when the caller already decoded it (the upload request does, to store the image). `on_words`
    receives what OCR read and the PDF's own text (None for a scan), for the authenticity check.
    Raises loader.UnsupportedDocument for a file that cannot be read and OcrUnavailable when Tesseract is missing.
    """
    path = Path(path)
    today = today or date.today()
    loaded = loaded or load_first_page(path)
    initial, words, reads = _initial_read(path, loaded, today)
    if progress is not None:
        for event in read_events(initial, (now or utcnow)()):
            progress(event)
    layer = text_words(path, loaded)
    if on_words is not None:
        on_words(words, layer)
    extra = {"clock": clock} if clock is not None else {}
    if now is not None:
        extra["now"] = now
    try:
        result = heal_document(
            initial, loaded.image, words=words, text_words=layer, vision=vision, history=history,
            limits=limits or HealLimits(), progress=progress, today=today, proofs=total_proofs([*reads, layer or []]), **extra,
        )
    except pytesseract.TesseractNotFoundError as exc:
        raise OcrUnavailable("Tesseract OCR is not installed or not on the PATH") from exc
    if result.currency == "INR":
        _show_rupees(result)
    # the PDF's own text first, then the second engine, then Tesseract: the first list that adds up is used
    result.items, result.items_note = settle([read_tables(read) for read in [layer or [], *reversed(reads)]], result)
    if not result.items:
        _items_without_grid(loaded, result)
    result.details = _details(loaded, result, reads, layer)
    return result, loaded.image
