"""The audit timeline of one processed document, built from its result.

Messages carry field names and machine readings only. Never a filename and never a reviewer's note.
"""

from datetime import datetime, timezone

from app.schema import DocumentResult, Event, FieldStatus

MAX_VALUE_CHARS = 120

_RULE_LABELS = {
    "totals": "Totals check",
    "gst_rate": "GST rate check",
    "date": "Date check",
    "gstin": "GSTIN check",
}
_STEP_LABELS = {
    "enhance_reocr": "Enhanced re-read of",
    "alt_ocr": "Alternative OCR of",
    "vision_model": "Vision model read of",
    "preprocess_contrast": "Contrast-enhanced re-read of",
    "preprocess_deskew": "Deskewed re-read of",
    "preprocess_binarize": "Binarized re-read of",
    "text_layer": "Text-layer read of",
    "constrained": "Constrained re-read of",
    "derive": "Calculation of",
    "history": "History lookup for",
}


def iso_utc(moment: datetime) -> str:
    """UTC ISO-8601 with a Z suffix, whole seconds. A naive datetime is taken as UTC."""
    if moment.tzinfo is not None:
        moment = moment.astimezone(timezone.utc)
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def _short(value: str) -> str:
    return value if len(value) <= MAX_VALUE_CHARS else value[: MAX_VALUE_CHARS - 3] + "..."


def build_events(result: DocumentResult, now: datetime) -> list[Event]:
    at = iso_utc(now)
    events = [Event(at=at, kind="upload", message="Document uploaded and page 1 read")]

    for record in result.fields:
        if record.original_value:
            message = f"Read {record.field}: {_short(record.original_value)}"
        else:
            message = f"Could not read {record.field}"
        events.append(Event(at=at, kind="ocr", field=record.field, message=message))

    for rule in result.rule_results:
        label = _RULE_LABELS.get(rule.name, f"{rule.name} check")
        outcome = "passed" if rule.passed else "failed"
        events.append(
            Event(at=at, kind="rule", message=_short(f"{label} {outcome}: {rule.detail}"))
        )

    for record in result.fields:
        for attempt in record.recovery_history[1:]:
            step = _STEP_LABELS.get(attempt.method, "Re-read of")
            outcome = f"read {_short(attempt.result)}" if attempt.result else "no reading"
            kind = "vision" if attempt.method == "vision_model" else "recovery"
            events.append(
                Event(at=at, kind=kind, field=record.field, message=f"{step} {record.field}: {outcome}")
            )

    def count(*statuses: FieldStatus) -> int:
        return sum(f.status in statuses for f in result.fields)

    events.append(
        Event(
            at=at,
            kind="rule",
            message=(
                f"Verification finished: {count(FieldStatus.VERIFIED)} verified, "
                f"{count(FieldStatus.HEALED)} auto-healed, "
                f"{count(FieldStatus.DERIVED, FieldStatus.FROM_HISTORY)} filled, "
                f"{count(FieldStatus.NOT_RECOVERABLE)} not recoverable"
            ),
        )
    )
    return events


MAX_EVENTS = 300
_TRIMMABLE = ("review", "export")


def append_event(result: DocumentResult, event: Event) -> None:
    """Append to the timeline, keeping it bounded: when full, the oldest review/export line goes first.

    The upload, OCR, rule and recovery history is never dropped.
    """
    if len(result.events) >= MAX_EVENTS:
        for index, old in enumerate(result.events):
            if old.kind in _TRIMMABLE:
                del result.events[index]
                break
    result.events.append(event)
