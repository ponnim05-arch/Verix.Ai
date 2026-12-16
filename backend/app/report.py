"""One plain-dict report of verification results, built ONLY from stored results (after ensure_derived).

JSON, CSV and PDF exports all read this dict, so they cannot drift apart. Nothing is invented: a value that
was not read is None, a confidence that has no signal is None, a person's value is never shown as final.
"""

from collections.abc import Sequence
from datetime import datetime, timezone

from app.derived import ensure_derived
from app.events import iso_utc
from app.schema import DocumentResult, FieldRecord

APP_NAME = "VERIX"
TITLE = "VERIX — Verification Report"

STATE_LABELS = {
    "verified": "Verified",
    "recovered": "Recovered — verified by rule",
    "pending_verification": "Recovered — Pending Verification",
    "needs_review": "Needs Human Review",
    "human_reviewed": "Reviewed by you (not machine-verified)",
    "rejected": "Rejected",
    "not_processed": "Not Processed",
}
OUTCOME_LABELS = {
    "verified": "Verified",
    "recovered": "Recovered",
    "needs_review": "Needs Human Review",
    "not_processed": "Not Processed",
}
RECOVERY_LABELS = {
    "not_needed": "Not needed",
    "not_attempted": "Not attempted",
    "recovered": "Recovered, verified by rule",
    "pending_verification": "Suggestion awaiting verification",
    "unsuccessful": "Unsuccessful",
}
SUMMARY_COUNTS = (
    "fields", "verified", "recovered", "pending_verification", "needs_review", "human_reviewed", "rejected",
    "not_processed", "validations_failed", "recovery_attempts",
)


def _attempted(record: FieldRecord, result: DocumentResult) -> bool:
    return len(record.recovery_history) > 1 or any(e.field == record.field for e in result.recovery_events)


def _recovery_status(record: FieldRecord, result: DocumentResult) -> str:
    if record.status.value == "recovered_verified":
        return "recovered"
    if record.status.value == "verified":
        return "not_needed"
    if record.suggestion is not None:
        return "pending_verification"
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


def _field_row(record: FieldRecord, result: DocumentResult) -> dict:
    conf, review = record.confidence, record.review
    recovery = _recovery_status(record, result)
    return {
        "field": record.field,
        "extracted_value": record.original_value,
        "final_value": record.final_value,
        "confidence_score": conf.score if conf else None,
        "confidence_level": conf.level if conf else None,
        "confidence_estimated": conf.estimated if conf else None,
        "status": record.status.value,
        "state": record.state,
        "verification_status": STATE_LABELS[record.state or "needs_review"],
        "verification_note": record.verification,
        "recovery_status": recovery,
        "recovery_status_label": RECOVERY_LABELS[recovery],
        "validation_result": _validation_result(record, result),
        "source_page": record.source.page if record.source else None,
        "human_decision": review.decision if review else None,
        # a rejection is not an update: the rejected reading is reported separately and is never the person's value
        "human_value": review.value if review and review.decision != "rejected" else None,
        "rejected_reading": review.value if review and review.decision == "rejected" else None,
        "human_note": review.note if review else None,
    }


def _recoveries(result: DocumentResult) -> list[dict]:
    """Original reading against the recovered value: verified re-reads and suggestions awaiting a person."""
    out = []
    for record in result.fields:
        if record.status.value == "recovered_verified":
            method = record.recovery_history[-1].method if record.recovery_history else None
            out.append({
                "field": record.field, "original_value": record.original_value, "recovered_value": record.final_value,
                "kind": "verified", "method": method, "basis": record.verification,
            })
        elif record.suggestion is not None:
            s = record.suggestion
            out.append({
                "field": record.field, "original_value": record.original_value, "recovered_value": s.value,
                "kind": "suggestion", "method": s.method, "basis": s.basis,
            })
    return out


def _corrections(result: DocumentResult) -> list[dict]:
    out = []
    for record in result.fields:
        r = record.review
        if r is not None:
            out.append({
                "field": record.field,
                "original_value": r.previous_value if r.previous_value is not None else record.original_value,
                "updated_value": None if r.decision == "rejected" else r.value,
                "rejected_reading": r.value if r.decision == "rejected" else None,
                "decision": r.decision, "validation": r.validation, "at": r.at, "note": r.note,
            })
    return out


def _document(result: DocumentResult) -> dict:
    summary = result.summary.model_dump() if result.summary else {}
    return {
        "id": result.id,
        "filename": result.filename,
        "outcome": result.outcome,
        "outcome_label": OUTCOME_LABELS.get(result.outcome or "", "Unknown"),
        "summary": summary,
        "fields": [_field_row(f, result) for f in result.fields],
        "validations": [v.model_dump() for v in result.validations],
        "recovery_events": [e.model_dump() for e in result.recovery_events],
        "recoveries": _recoveries(result),
        "human_corrections": _corrections(result),
    }


def _overall(outcomes: list[str | None]) -> str | None:
    if not outcomes:
        return None
    if all(o == "not_processed" for o in outcomes):
        return "not_processed"
    if any(o in ("needs_review", "not_processed", None) for o in outcomes):
        return "needs_review"
    return "recovered" if "recovered" in outcomes else "verified"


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
