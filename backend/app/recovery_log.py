"""RecoveryEvents: one record per healing attempt on a failing field (built by `heal`).

Ids are deterministic (`r<run>-<field>-<attempt>`), so applying the same recovery twice never duplicates an
event (`merge_events` drops ids already present). `attempt` is the attempt's number in the field's
`recovery_history` (1 is the first read). `recovered_value` is what the step produced (even when it was rejected or
identical to the original); only `outcome == "recovered"` means the verification gate accepted it (or, for derive
and history, that the value was filled); `skipped` means the step could not run (no vision provider, budget used). Confidence figures are real signals only:
`confidence_before` is the OCR word confidence of the original reading, `confidence_after` that of the
re-read (None when the original is empty or the step, such as a vision model, reports none).
"""

from app.schema import RecoveryEvent


def event_id(run: int, field: str, attempt: int) -> str:
    return f"r{run}-{field}-{attempt}"


def merge_events(existing: list[RecoveryEvent], new: list[RecoveryEvent]) -> list[RecoveryEvent]:
    """`existing` followed by the events of `new` whose ids are not already there."""
    seen = {e.id for e in existing}
    merged = list(existing)
    for event in new:
        if event.id not in seen:
            seen.add(event.id)
            merged.append(event)
    return merged
