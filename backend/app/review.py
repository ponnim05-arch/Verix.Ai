"""A person's decision on a field the machine could not verify.

Recording it never changes the field's status or final_value: the field stays needs_review.
Error messages are fixed strings and never echo what the person typed.
"""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict

from app.events import append_event, iso_utc
from app.schema import DocumentResult, Event, FieldRecord, FieldStatus, Review

MAX_VALUE_CHARS = 200
MAX_NOTE_CHARS = 500


class ReviewBody(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    decision: Literal["confirmed", "corrected"]
    value: str
    note: str | None = None


class ReviewRejected(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


def _clean_value(raw: str) -> str:
    value = raw.strip()
    if not value or len(value) > MAX_VALUE_CHARS or not value.isprintable():
        raise ReviewRejected(422, "The value must be 1 to 200 printable characters.")
    return value


def _clean_note(raw: str | None) -> str | None:
    note = (raw or "").strip()
    if not note:
        return None
    if len(note) > MAX_NOTE_CHARS or not all(c.isprintable() or c == "\n" for c in note):
        raise ReviewRejected(422, "The note must be at most 500 printable characters.")
    return note


def find_field(result: DocumentResult, name: str) -> FieldRecord:
    for record in result.fields:
        if record.field == name:
            return record
    raise ReviewRejected(404, "Field not found.")


def apply_review(result: DocumentResult, name: str, body: ReviewBody, now: datetime) -> None:
    record = find_field(result, name)
    if record.status != FieldStatus.NEEDS_REVIEW:
        raise ReviewRejected(409, "Only a field that needs review can be reviewed.")
    value = _clean_value(body.value)
    note = _clean_note(body.note)
    if body.decision == "confirmed" and value != record.original_value:
        raise ReviewRejected(422, "To confirm, the value must match what was read from the document.")
    at = iso_utc(now)
    record.review = Review(decision=body.decision, value=value, note=note, at=at)
    append_event(
        result,
        Event(at=at, kind="review", field=name, message=f"Review {body.decision} for {name}"),
    )


def remove_review(result: DocumentResult, name: str, now: datetime) -> None:
    record = find_field(result, name)
    if record.review is None:
        raise ReviewRejected(404, "No review to remove.")
    record.review = None
    append_event(
        result,
        Event(at=iso_utc(now), kind="review", field=name, message=f"Review removed for {name}"),
    )
