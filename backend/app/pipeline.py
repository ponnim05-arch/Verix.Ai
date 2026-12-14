"""Pipeline: load -> OCR -> extract -> validate -> recover -> verified result.

A field is VERIFIED only when a cross-check rule passes on it (or, if no rule can apply and it
never conflicted, its OCR confidence is high). A recovered value must come from a re-read of the
source region AND pass the rules. A value is never derived from arithmetic alone.
"""

import uuid
from datetime import date
from pathlib import Path

import numpy as np

from app.confidence import ACCEPT_THRESHOLD, decide, score_field
from app.extract import Candidate, extract_candidates
from app.loader import load_pages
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


def _checkable(field: str, texts: Texts) -> bool:
    """Could a re-read of `field` be checked by some rule (all other inputs present)?"""
    return any(
        field in inputs and all(_present(f, texts) for f in inputs if f != field)
        for inputs in RULE_INPUTS.values()
    )


def _history(cand: Candidate, attempts: list[Attempt]) -> list[Attempt]:
    """The original read is attempt 1, so the log shows why recovery started."""
    first = Attempt(attempt=1, method="ocr", result=cand.text or None, confidence=cand.conf)
    return [first] + [a.model_copy(update={"attempt": a.attempt + 1}) for a in attempts]


def _safe_ocr(image: np.ndarray) -> list[Word]:
    try:
        return ocr_words(image)
    except Exception:  # an unreadable page must not crash the pipeline
        return []


def process_document(
    path: Path,
    *,
    vision: VisionProvider | None = None,
    budget: RecoveryBudget = RecoveryBudget(),
    today: date | None = None,
) -> DocumentResult:
    vision = vision or NullVisionProvider()
    today = today or date.today()
    path = Path(path)
    pages = load_pages(path)
    image = pages[0]
    warnings = [f"Only page 1 of {len(pages)} processed"] if len(pages) > 1 else []

    candidates = extract_candidates(_safe_ocr(image))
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
                if decide(score) == "accept":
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
                if field not in conflicted and cand.text and cand.conf >= ACCEPT_THRESHOLD:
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
            if rules and all(r.passed for r in rules):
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
