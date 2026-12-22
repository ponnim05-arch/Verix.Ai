"""Pipeline: load -> OCR -> extract -> the initial read -> the healing loop (`run_document`).

`process_document` is the INITIAL READ only: a field is `verified` when it passes the verification gate as read
(`heal.judge`: a confirming rule passes, whatever the OCR word confidence; a field no rule checks needs OCR
confidence >= 0.85), else `not_recoverable` with reason "Awaiting healing" (its first reading is kept as attempt 1
of `recovery_history`). A field whose label is not on the page has no record when it is optional and is
`not_recoverable` ("Not found on the document") when it is not. Nothing is re-read, derived or filled here:
`heal.heal_document` is the single healing path, and `run_document` runs both.
"""

import os
import uuid
from collections.abc import Callable
from datetime import date, datetime
from pathlib import Path

import numpy as np
import pytesseract

from app.config import FIELDS, OPTIONAL_FIELDS
from app.confidence import ACCEPT_THRESHOLD
from app.derived import ensure_derived
from app.events import read_events
from app.extract import Candidate, detect_tax_inclusive, extract_candidates, mentions_gst
from app.heal import (  # noqa: F401  (field_confidence is re-exported for callers of the pipeline)
    AWAITING_HEALING, NOT_FOUND, RULE_FIELDS, HealLimits, confident_note, field_confidence, heal_document, judge, utcnow,
)
from app.history import HistoryDoc
from app.loader import LoadedPage, load_first_page
from app.ocr import SHARPEN_PASSES, Word, ocr_page, ocr_page_enhanced
from app.recovery import VisionProvider
from app.remote_ocr import config_from_env, merge_candidates, remote_words
from app.rules import RULE_INPUTS, run_rule, text_problem
from app.schema import Attempt, DocumentResult, Event, FieldRecord, FieldStatus, Source
from app.textlayer import text_words

Texts = dict[str, str | None]


class OcrUnavailable(Exception):
    """Tesseract is not installed or not runnable: nothing can be read, so say so."""


OCR_FAILED_WARNING = "Text recognition failed on page 1, so nothing could be read from it."
REMOTE_FAILED_WARNING = "The second OCR service did not answer, so only the built-in OCR was used."


def _safe_ocr(image: np.ndarray, warnings: list[str]) -> list[Word]:
    try:
        return ocr_page(image)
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


def _fill_missing(image: np.ndarray, words: list[Word], candidates: dict[str, Candidate]) -> list[Word]:
    """Enhanced passes (sharpened, enlarged) for a soft page. A pass can only ADD a field the first read did not find;
    it never replaces a reading, and what it adds still has to pass the verification gate like any other reading."""
    for index in range(len(SHARPEN_PASSES)):
        if all(f in candidates for f in KEY_FIELDS):
            break
        try:
            extra = ocr_page_enhanced(image, index)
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


def _initial_read(path: Path, loaded: LoadedPage, today: date) -> tuple[DocumentResult, list[Word]]:
    image = loaded.image
    warnings = [f"Only page 1 of {loaded.page_count} processed"] if loaded.page_count > 1 else []
    words = _safe_ocr(image, warnings)
    candidates = extract_candidates(words)
    if words:  # no words at all = nothing to enhance (a blank page, a failed read)
        words = _fill_missing(image, words, candidates)
    agreed: set[str] = set()
    service = config_from_env(os.environ)
    if service is not None:  # the optional second engine (PaddleOCR service): the page image is sent only when it is set up
        second = remote_words(image, service)
        if second is None:
            warnings.append(REMOTE_FAILED_WARNING)
        elif second:
            candidates, agreed = merge_candidates(candidates, extract_candidates(second), today)
            words = words + second  # for the page-wide checks below (a GST word, 'inclusive of tax'); nothing re-reads them
    inclusive = detect_tax_inclusive(words)
    # A field the page is expected to carry gets a record even when unread; the GSTIN only on a GST invoice (a US or
    # EU invoice prints none, and its absence must not make the document partial).
    expected = [f for f in FIELDS if f not in OPTIONAL_FIELDS and (f != "gstin" or mentions_gst(words))]
    # A key means "the page has this line": an optional line the page does not print has no key, so the
    # totals check does not read it (an unreadable printed discount, by contrast, has a None value).
    texts: Texts = {
        f: (candidates[f].text or None) if f in candidates else None
        for f in FIELDS if f in candidates or f in expected
    }
    records: dict[str, FieldRecord] = {}

    def record(field: str, rate: str | None) -> FieldRecord:
        cand = candidates[field]
        text = cand.text or None
        source = Source(page=1, bbox=list(cand.bbox))
        if text is not None:
            if field in RULE_FIELDS:
                state, notes = judge(field, text, texts, today, inclusive=inclusive, rate=rate)
            elif field in agreed and text_problem(field, text) is None:
                state, notes = "passed", ["two independent OCR engines read the same text"]
            elif cand.conf >= ACCEPT_THRESHOLD and text_problem(field, text) is None:
                state, notes = "passed", [confident_note(cand.conf, "ocr")]
            else:
                state, notes = "not_checked", []
            if state == "passed":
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
                      if name != "gstin" or "gstin" in records],
        tax_inclusive=inclusive,
        warnings=warnings,
        validated_on=today.isoformat(),
    )
    return ensure_derived(result, today), words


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
) -> tuple[DocumentResult, np.ndarray]:
    """Load -> OCR (+ the PDF text layer) -> initial read -> heal. Returns the result and the page image.

    `loaded` is the page when the caller already decoded it (the upload request does, to store the image).
    Raises loader.UnsupportedDocument for a file that cannot be read and OcrUnavailable when Tesseract is missing.
    """
    path = Path(path)
    today = today or date.today()
    loaded = loaded or load_first_page(path)
    initial, words = _initial_read(path, loaded, today)
    if progress is not None:
        for event in read_events(initial, (now or utcnow)()):
            progress(event)
    extra = {"clock": clock} if clock is not None else {}
    if now is not None:
        extra["now"] = now
    try:
        result = heal_document(
            initial, loaded.image, words=words, text_words=text_words(path), vision=vision, history=history,
            limits=limits or HealLimits(), progress=progress, today=today, **extra,
        )
    except pytesseract.TesseractNotFoundError as exc:
        raise OcrUnavailable("Tesseract OCR is not installed or not on the PATH") from exc
    return result, loaded.image
