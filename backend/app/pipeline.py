"""Pipeline: load -> OCR -> extract -> validate -> recover -> verified result.

A field is VERIFIED only when a confirming rule passes on it. Only fields that have no rule at
all (invoice number, customer name) fall back to high OCR confidence and no conflict; a field
with a rule whose inputs are missing goes to human review. A recovered value must come from a re-read of the
source region AND pass the rules. A value is never derived from arithmetic alone.
"""

import uuid
from datetime import date
from pathlib import Path

import numpy as np
import pytesseract

from app.confidence import ACCEPT_THRESHOLD, decide, score_field
from app.extract import Candidate, extract_candidates
from app.loader import LoadedPage, load_first_page
from app.money import parse_amount
from app.ocr import Word, ocr_words
from app.recovery import NullVisionProvider, RecoveryBudget, VisionProvider, recover_field
from app.rules import check_date, check_gst_rate, check_gstin, check_totals
from app.schema import Attempt, DocumentResult, FieldRecord, FieldStatus, RuleResult, Source

FIELDS = ["invoice_number", "date", "customer_name", "subtotal", "tax", "total", "gstin"]
AMOUNT_FIELDS = {"subtotal", "tax", "total"}
RULE_INPUTS: dict[str, tuple[str, ...]] = {
    "totals": ("subtotal", "tax", "total"),
    "gst_rate": ("subtotal", "tax"),
    "date": ("date",),
    "gstin": ("gstin",),
}

# gst_rate is a plausibility check: it can fail a field and hint at which reading is the suspect,
# but its tolerance lets a wrong low digit pass, so it never verifies a field or accepts a re-read.
CONFIRMING_RULES = ("totals", "date", "gstin")
RULE_FIELDS = {f for inputs in RULE_INPUTS.values() for f in inputs}

Texts = dict[str, str | None]


def _present(field: str, texts: Texts) -> bool:
    value = texts.get(field)
    if field in AMOUNT_FIELDS:
        return bool(value) and parse_amount(value) is not None
    return bool(value)


def _run_rule(name: str, texts: Texts, today: date) -> RuleResult:
    def amount(field: str):
        value = texts.get(field)
        return parse_amount(value) if value else None

    if name == "totals":
        return check_totals(amount("subtotal"), amount("tax"), amount("total"))
    if name == "gst_rate":
        return check_gst_rate(amount("subtotal"), amount("tax"))
    if name == "date":
        return check_date(texts.get("date") or None, today)
    return check_gstin(texts.get("gstin") or None)


def _applicable(field: str, texts: Texts, today: date) -> list[RuleResult]:
    """Rules touching `field` whose inputs are all present, evaluated on `texts`."""
    return [
        _run_rule(name, texts, today)
        for name, inputs in RULE_INPUTS.items()
        if field in inputs and all(_present(f, texts) for f in inputs)
    ]


def _confirmed(rules: list[RuleResult]) -> bool:
    """True when every applicable rule passed and at least one of them is a confirming rule."""
    return (
        bool(rules)
        and all(r.passed for r in rules)
        and any(r.name in CONFIRMING_RULES for r in rules)
    )


def _checkable(field: str, texts: Texts) -> bool:
    """Could a re-read of `field` be confirmed by a rule (all other inputs present)?"""
    return any(
        field in inputs and all(_present(f, texts) for f in inputs if f != field)
        for name, inputs in RULE_INPUTS.items()
        if name in CONFIRMING_RULES
    )


def _history(cand: Candidate, attempts: list[Attempt]) -> list[Attempt]:
    """The original read is attempt 1, so the log shows why recovery started."""
    first = Attempt(attempt=1, method="ocr", result=cand.text or None, confidence=cand.conf)
    return [first] + [a.model_copy(update={"attempt": a.attempt + 1}) for a in attempts]


class OcrUnavailable(Exception):
    """Tesseract is not installed or not runnable: nothing can be read, so say so."""


def _safe_ocr(image: np.ndarray, warnings: list[str]) -> list[Word]:
    try:
        return ocr_words(image)
    except pytesseract.TesseractNotFoundError as exc:
        raise OcrUnavailable("Tesseract OCR is not installed or not on the PATH") from exc
    except Exception as exc:  # an unreadable page must not crash the pipeline, but must be said
        warnings.append(f"OCR failed on page 1: {exc}")
        return []


def process_document(
    path: Path,
    *,
    vision: VisionProvider | None = None,
    budget: RecoveryBudget = RecoveryBudget(),
    today: date | None = None,
    loaded: LoadedPage | None = None,
) -> DocumentResult:
    vision = vision or NullVisionProvider()
    today = today or date.today()
    path = Path(path)
    loaded = loaded or load_first_page(path)
    image = loaded.image
    warnings = [f"Only page 1 of {loaded.page_count} processed"] if loaded.page_count > 1 else []

    candidates = extract_candidates(_safe_ocr(image, warnings))
    texts: Texts = {f: (candidates[f].text or None) if f in candidates else None for f in FIELDS}
    records: dict[str, FieldRecord] = {}
    conflicted: set[str] = set()

    for field in FIELDS:
        if field not in candidates:
            records[field] = FieldRecord(
                field=field, original_value=None, final_value=None,
                status=FieldStatus.NEEDS_REVIEW,
            )

    def source(field: str) -> Source:
        return Source(page=1, bbox=candidates[field].bbox)

    def verified_by_rules(field: str, rules: list[RuleResult]) -> None:
        cand = candidates[field]
        records[field] = FieldRecord(
            field=field, original_value=cand.text, final_value=cand.text,
            status=FieldStatus.VERIFIED, source=source(field),
            verification="; ".join(r.detail for r in rules),
        )

    pending = [f for f in FIELDS if f in candidates]
    while pending:
        for field in list(pending):
            rules = _applicable(field, texts, today)
            if not rules:
                continue
            if all(r.passed for r in rules):
                score = score_field(candidates[field].conf, True, 1, 1)
                if _confirmed(rules) and decide(score) == "accept":
                    verified_by_rules(field, rules)
                    pending.remove(field)
            else:
                conflicted.add(field)
        if not pending:
            break

        eligible = [f for f in pending if _checkable(f, texts)]
        if not eligible:
            for field in pending:
                cand = candidates[field]
                weak_ok = field not in RULE_FIELDS  # a field with a rule needs that rule to pass
                if weak_ok and field not in conflicted and cand.text and cand.conf >= ACCEPT_THRESHOLD:
                    records[field] = FieldRecord(
                        field=field, original_value=cand.text, final_value=cand.text,
                        status=FieldStatus.VERIFIED, source=source(field),
                        verification=(
                            f"read from source region, confidence {cand.conf:.2f} "
                            "(no cross-check rule applicable)"
                        ),
                    )
                else:
                    records[field] = FieldRecord(
                        field=field, original_value=cand.text or None, final_value=None,
                        status=FieldStatus.NEEDS_REVIEW, source=source(field),
                    )
            break

        def exonerated(field: str) -> bool:
            return any(r.passed for r in _applicable(field, texts, today))

        suspect = min(
            eligible,
            key=lambda f: (exonerated(f), candidates[f].conf, FIELDS.index(f)),
        )
        cand = candidates[suspect]

        def accept(text: str, field: str = suspect) -> str | None:
            trial = {**texts, field: text}
            rules = _applicable(field, trial, today)
            if _confirmed(rules):
                return "; ".join(r.detail for r in rules)
            return None

        outcome = recover_field(
            image, suspect, cand.bbox, accept=accept, vision=vision, budget=budget
        )
        if outcome.value is not None:
            texts[suspect] = outcome.value
            records[suspect] = FieldRecord(
                field=suspect, original_value=cand.text or None, final_value=outcome.value,
                status=FieldStatus.RECOVERED_VERIFIED, source=source(suspect),
                recovery_history=_history(cand, outcome.attempts), verification=outcome.verification,
            )
        else:
            texts[suspect] = None  # an unverified reading must not vouch for other fields
            records[suspect] = FieldRecord(
                field=suspect, original_value=cand.text or None, final_value=None,
                status=FieldStatus.NEEDS_REVIEW, source=source(suspect),
                recovery_history=_history(cand, outcome.attempts),
            )
        pending.remove(suspect)

    ordered = [records[f] for f in FIELDS]
    final_texts: Texts = {r.field: r.final_value for r in ordered}
    return DocumentResult(
        id=uuid.uuid4().hex,
        filename=path.name,
        fields=ordered,
        rule_results=[_run_rule(name, final_texts, today) for name in RULE_INPUTS],
        warnings=warnings,
    )
