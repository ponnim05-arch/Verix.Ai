"""RecoveryEvents: one record per recovery attempt on a failing field.

Ids are deterministic (`r<run>-<field>-<attempt>`), so applying the same recovery twice never duplicates an
event (`merge_events` drops ids already present). `attempt` counts the steps of that field in that run from 1.
`recovered_value` is what the step produced (even when it was rejected or identical to the original);
only `outcome == "recovered"` means a confirming rule accepted it. Confidence figures are real signals only:
`confidence_before` is the OCR word confidence of the original reading, `confidence_after` that of the
re-read (None when the original is empty or the step, such as a vision model, reports none).
"""

from app.diagnose import Diagnosis
from app.schema import Attempt, RecoveryEvent, ValidationState


def event_id(run: int, field: str, attempt: int) -> str:
    return f"r{run}-{field}-{attempt}"


def field_events(
    *,
    run: int,
    field: str,
    original_value: str | None,
    original_conf: float | None,
    diagnosis: Diagnosis,
    attempts: list[Attempt],
    validations: list[ValidationState],
    recovered: bool,
    at: str,
) -> list[RecoveryEvent]:
    """The events of one field in one run. `attempts` are numbered 1..n; a recovered field's last one was accepted."""
    events: list[RecoveryEvent] = []
    last = len(attempts) - 1
    for index, attempt in enumerate(attempts):
        outcome = "recovered" if recovered and index == last else "unsuccessful"
        events.append(RecoveryEvent(
            id=event_id(run, field, attempt.attempt), run=run, at=at, field=field, attempt=attempt.attempt,
            original_value=original_value, detected_error=diagnosis.detected_error,
            error_category=diagnosis.category, diagnosis=diagnosis.diagnosis, method=attempt.method,
            recovered_value=attempt.result, confidence_before=original_conf, confidence_after=attempt.confidence,
            validation_result=validations[index] if index < len(validations) else "not_checked",
            outcome=outcome,
        ))
    return events


def merge_events(existing: list[RecoveryEvent], new: list[RecoveryEvent]) -> list[RecoveryEvent]:
    """`existing` followed by the events of `new` whose ids are not already there."""
    seen = {e.id for e in existing}
    merged = list(existing)
    for event in new:
        if event.id not in seen:
            seen.add(event.id)
            merged.append(event)
    return merged
