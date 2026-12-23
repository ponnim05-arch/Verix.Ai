"""One plain-dict report of verification results, built ONLY from stored results (after ensure_derived).

JSON, CSV and PDF exports all read this dict, so they cannot drift apart. Nothing is invented: a value that
was not read is None, a confidence that has no signal is None, a filled value is labelled as filled.
"""

from collections.abc import Sequence
from datetime import datetime, timezone

from app.derived import ensure_derived
from app.events import iso_utc
from app.schema import DocumentResult, FieldRecord, FieldStatus

APP_NAME = "VERIX"
TITLE = "VERIX — Verification Report"

STATUS_LABELS = {
    "verified": "Verified",
    "healed": "Auto-healed",
    "derived": "Derived (calculated)",
    "from_history": "Filled from history",
    "not_recoverable": "Not recoverable",
}
OUTCOME_LABELS = {
    "processing": "Processing",
    "complete": "Complete",
    "partial": "Partial",
    "failed": "Failed",
}
RECOVERY_LABELS = {
    "not_needed": "Not needed",
    "not_attempted": "Not attempted",
    "healed": "Auto-healed: re-read, passed the verification gate",
    "filled": "Filled by the agent",
    "unsuccessful": "Unsuccessful",
}
SUMMARY_COUNTS = (
    "fields", "verified", "healed", "derived", "from_history", "not_recoverable", "validations_failed", "attempts",
)


def _attempted(record: FieldRecord, result: DocumentResult) -> bool:
    return len(record.recovery_history) > 1 or any(e.field == record.field for e in result.recovery_events)


def _recovery_status(record: FieldRecord, result: DocumentResult) -> str:
    status = record.status.value
    if status == "verified":
        return "not_needed"
    if status == "healed":
        return "healed"
    if status in ("derived", "from_history"):
        return "filled"
    return "unsuccessful" if _attempted(record, result) else "not_attempted"


_CONFIRMING = ("totals", "date", "gstin")


def _confirms(rule: str, field: str) -> bool:
    """A passing check counts as 'passed' for a field only when it confirms it: totals, date and GSTIN, or the
    field's own invoice-number format. The GST-rate check is a hint and a presence check proves nothing."""
    return rule in _CONFIRMING or (rule == "invoice_number" and field == "invoice_number")


def _validation_result(record: FieldRecord, result: DocumentResult) -> str:
    """failed only when this field itself caused a failed check; passed when a confirming check covering it
    passed; not_checked otherwise (no check, only hints, or the checks that cover it failed for other fields)."""
    covering = [v for v in result.validations if record.field in v.fields]
    if any(v.status == "failed" and record.field in v.failing_fields for v in covering):
        return "failed"
    return "passed" if any(v.status == "passed" and _confirms(v.rule, record.field) for v in covering) else "not_checked"


def _evidence_summary(record: FieldRecord) -> str | None:
    """One line on what a value rests on: the formula and its inputs, the earlier documents, or the page region."""
    evidence = record.evidence
    if evidence is not None and evidence.formula:
        inputs = ", ".join(f"{k}={v}" for k, v in (evidence.inputs or {}).items())
        return f"{evidence.formula} ({inputs})" if inputs else evidence.formula
    if evidence is not None and evidence.source_documents:
        return "verified in earlier documents: " + ", ".join(evidence.source_documents)
    page, bbox = (evidence.page, evidence.bbox) if evidence is not None and evidence.bbox else (None, None)
    if bbox is None and record.source is not None:
        page, bbox = record.source.page, record.source.bbox
    return None if bbox is None else f"page {page}, region {','.join(str(n) for n in bbox)}"


def _field_row(record: FieldRecord, result: DocumentResult) -> dict:
    conf = record.confidence
    recovery = _recovery_status(record, result)
    return {
        "field": record.field,
        "original_value": record.original_value,
        "final_value": record.final_value,
        "confidence_score": conf.score if conf else None,
        "confidence_level": conf.level if conf else None,
        "confidence_estimated": conf.estimated if conf else None,
        "status": record.status.value,
        "status_label": STATUS_LABELS[record.status.value],
        "method": record.method,
        "evidence_summary": _evidence_summary(record),
        "checks_passed": list(record.checks_passed),
        "attempts": max(len(record.recovery_history) - 1, 0),
        "verification_note": "; ".join(record.checks_passed) or record.reason,
        "recovery_status": recovery,
        "recovery_status_label": RECOVERY_LABELS[recovery],
        "validation_result": _validation_result(record, result),
        "source_page": record.source.page if record.source else None,
    }


def _recoveries(result: DocumentResult) -> list[dict]:
    """Original reading against the value the agent filled in: healed, derived and from-history fields."""
    out = []
    for record in result.fields:
        if record.status == FieldStatus.NOT_RECOVERABLE or record.status == FieldStatus.VERIFIED:
            continue
        basis = _evidence_summary(record) if record.evidence is not None else "; ".join(record.checks_passed)
        out.append({
            "field": record.field, "original_value": record.original_value, "recovered_value": record.final_value,
            "kind": record.status.value, "method": record.method, "basis": basis,
        })
    return out


def _document(result: DocumentResult) -> dict:
    summary = result.summary.model_dump() if result.summary else {}
    return {
        "id": result.id,
        "filename": result.filename,
        "pages": next((w for w in result.warnings if w.startswith("Only page")), "All pages"),
        "outcome": result.outcome,
        "outcome_label": OUTCOME_LABELS.get(result.outcome or "", "Unknown"),
        "summary": summary,
        "fields": [_field_row(f, result) for f in result.fields],
        "validations": [v.model_dump() for v in result.validations],
        "recovery_events": [e.model_dump() for e in result.recovery_events],
        "recoveries": _recoveries(result),
    }


def _overall(outcomes: list[str | None]) -> str | None:
    if not outcomes:
        return None
    for state in ("processing", "failed", "partial"):
        if state in outcomes:
            return state
    return "complete"


def build_report(
    results: DocumentResult | Sequence[DocumentResult], now: datetime | None = None
) -> dict:
    """The report for one document (scope "document") or a list of them (scope "library")."""
    single = isinstance(results, DocumentResult)
    items = [ensure_derived(r) for r in ([results] if single else results)]  # type: ignore[list-item]
    docs = [_document(r) for r in items]
    summary: dict = {name: sum(d["summary"].get(name, 0) for d in docs) for name in SUMMARY_COUNTS}
    outcome = _overall([d["outcome"] for d in docs])
    summary["outcome"] = outcome
    summary["outcome_label"] = OUTCOME_LABELS[outcome] if outcome else "No documents"
    return {
        "app": APP_NAME,
        "title": TITLE,
        "generated_at": iso_utc(now or datetime.now(timezone.utc)),
        "scope": "document" if single else "library",
        "document_count": len(docs),
        "summary": summary,
        "documents": docs,
    }
