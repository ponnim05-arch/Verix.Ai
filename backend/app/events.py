"""The audit timeline of one processed document: the job streams the upload, the page reading and every healing
step live (heal.py words each step with its real outcome); these builders add the page-1 readings and the closing
rule lines. A finished timeline is appended to, never rebuilt.

Messages carry field names and machine readings only. Never a filename.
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
def iso_utc(moment: datetime) -> str:
    """UTC ISO-8601 with a Z suffix, whole seconds. A naive datetime is taken as UTC."""
    if moment.tzinfo is not None:
        moment = moment.astimezone(timezone.utc)
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def _short(value: str) -> str:
    return value if len(value) <= MAX_VALUE_CHARS else value[: MAX_VALUE_CHARS - 3] + "..."


def read_events(result: DocumentResult, now: datetime) -> list[Event]:
    """One line per field as page 1 was read (before any healing): the reading, or that nothing was read."""
    at = iso_utc(now)
    return [
        Event(at=at, kind="ocr", field=record.field, message=(
            f"Read {record.field}: {_short(record.original_value)}" if record.original_value
            else f"Could not read {record.field}"
        ))
        for record in result.fields
    ]


def closing_events(result: DocumentResult, now: datetime) -> list[Event]:
    """The lines that close a finished job: one per rule result, then the counts. Healing attempts are NOT restated
    here: the healer streamed each one live with its real outcome (skipped, calculated, filled, rejected)."""
    at = iso_utc(now)
    events = []
    for rule in result.rule_results:
        label = _RULE_LABELS.get(rule.name, f"{rule.name} check")
        outcome = "passed" if rule.passed else "failed"
        events.append(Event(at=at, kind="rule", message=_short(f"{label} {outcome}: {rule.detail}")))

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
_TRIMMABLE = ("export",)


def append_event(result: DocumentResult, event: Event) -> None:
    """Append to the timeline, keeping it bounded: when full, the oldest export line goes first.

    The upload, OCR, rule and recovery history is never dropped.
    """
    if len(result.events) >= MAX_EVENTS:
        for index, old in enumerate(result.events):
            if old.kind in _TRIMMABLE:
                del result.events[index]
                break
    result.events.append(event)
