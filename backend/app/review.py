"""A person's decision on a field the machine could not verify.

Recording it never changes the field's status or final_value: the field stays needs_review (its derived
state becomes human_reviewed or rejected). Human approval is not system verification.

Decisions: confirmed (the machine reading is right), corrected (the person's own value),
accepted_suggestion (the person accepts the field's current suggestion), rejected (the person rejects the
machine reading and/or the suggestion; no value is typed).

Review.value is required by the model, so for `rejected` it holds the thing that was rejected: the field's
suggestion if there is one, else the machine reading, else the placeholder "(no reading)". Review.previous_value
is always the machine reading at save time. Review.validation tests the person's value (for rejected: nothing)
against the confirming rules (totals, date, gstin) with that value substituted for this field only; it is
informational and never promotes the field.

Error messages are fixed strings and never echo what the person typed. The audit event names the decision, the
machine reading, the person's value (length-capped) and the validation outcome, never the note.
"""

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict

from app.config import rules_from_env
from app.events import _short, append_event, iso_utc
from app.rules import RULE_INPUTS, present, run_rule
from app.schema import DocumentResult, Event, FieldRecord, FieldStatus, Review, ValidationState

NO_READING = "(no reading)"
_CONFIRMING = ("totals", "date", "gstin")  # the rules that can verify a field; gst_rate is a hint only

MAX_VALUE_CHARS = 200
MAX_NOTE_CHARS = 500


class ReviewBody(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    decision: Literal["confirmed", "corrected", "accepted_suggestion", "rejected"]
    value: str | None = None  # required except for `rejected`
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


def check_value(result: DocumentResult, record: FieldRecord, value: str, today: date) -> ValidationState:
    """The person's value run through the confirming rules that cover this field (others as final/original)."""
    enabled = rules_from_env()
    read = {f.field: (f.final_value if f.final_value is not None else (f.original_value or None)) for f in result.fields}
    read[record.field] = value
    outcomes: list[bool | None] = []
    for rule in _CONFIRMING:
        if rule not in enabled or record.field not in RULE_INPUTS[rule]:
            continue
        if not present(record.field, read):
            outcomes.append(False)  # the value itself cannot be read as what the rule needs
        elif not all(present(f, read) for f in RULE_INPUTS[rule]):
            outcomes.append(None)  # another input is missing: this rule cannot be evaluated
        else:
            outcomes.append(run_rule(rule, read, today).passed)
    if False in outcomes:
        return "failed"
    if not outcomes or None in outcomes:
        return "not_checked"
    return "passed"


def _decide(record: FieldRecord, body: ReviewBody) -> str:
    """The value to store for this decision (validated), or raise."""
    if body.decision == "rejected":
        if body.value is not None and body.value.strip():
            _clean_value(body.value)  # still validated if sent; it is not stored
        if record.suggestion is not None:
            return record.suggestion.value
        return record.original_value or NO_READING
    if body.value is None:
        raise ReviewRejected(422, "The value must be 1 to 200 printable characters.")
    value = _clean_value(body.value)
    if body.decision == "confirmed" and value != record.original_value:
        raise ReviewRejected(422, "To confirm, the value must match what was read from the document.")
    if body.decision == "accepted_suggestion" and (record.suggestion is None or value != record.suggestion.value):
        raise ReviewRejected(422, "To accept the suggestion, the value must match it.")
    return value


def _summary(name: str, review: Review) -> str:
    before = _short(review.previous_value) if review.previous_value else NO_READING
    after = "rejected" if review.decision == "rejected" else _short(review.value)
    return f"Review {review.decision} for {name}: {before} -> {after} (validation {review.validation.replace('_', ' ')})"


def apply_review(result: DocumentResult, name: str, body: ReviewBody, now: datetime) -> None:
    record = find_field(result, name)
    if record.status != FieldStatus.NEEDS_REVIEW:
        raise ReviewRejected(409, "Only a field that needs review can be reviewed.")
    value = _decide(record, body)
    note = _clean_note(body.note)
    existing = record.review
    if existing and (existing.decision, existing.value, existing.note) == (body.decision, value, note):
        return  # saving the same review again changes nothing and adds no audit line
    validation: ValidationState = (
        "not_checked" if body.decision == "rejected" else check_value(result, record, value, now.date())
    )
    at = iso_utc(now)
    review = Review(
        decision=body.decision, value=value, note=note, at=at,
        previous_value=record.original_value or None, validation=validation,
    )
    record.review = review
    append_event(result, Event(at=at, kind="review", field=name, message=_summary(name, review)))


def remove_review(result: DocumentResult, name: str, now: datetime) -> None:
    record = find_field(result, name)
    if record.review is None:
        raise ReviewRejected(404, "No review to remove.")
    was = record.review.decision
    record.review = None
    append_event(
        result,
        Event(at=iso_utc(now), kind="review", field=name, message=f"Review removed for {name} (was {was})"),
    )
