import pytest
from pydantic import ValidationError

from app.schema import Attempt, FieldRecord, FieldStatus, Source


def test_needs_review_requires_null_final_value():
    with pytest.raises(ValidationError):
        FieldRecord(
            field="total",
            original_value="2,500",
            final_value="25,000",
            status=FieldStatus.NEEDS_REVIEW,
        )


def test_verified_requires_verification_text():
    with pytest.raises(ValidationError):
        FieldRecord(
            field="total",
            original_value="25,000",
            final_value="25,000",
            status=FieldStatus.VERIFIED,
            verification=None,
        )


def test_recovered_requires_history():
    with pytest.raises(ValidationError):
        FieldRecord(
            field="total",
            original_value="2,500",
            final_value="25,000",
            status=FieldStatus.RECOVERED_VERIFIED,
            verification="subtotal + tax matches total",
            recovery_history=[],
        )


def test_valid_recovered_roundtrips_json():
    record = FieldRecord(
        field="total",
        original_value="2,500",
        final_value="25,000",
        status=FieldStatus.RECOVERED_VERIFIED,
        source=Source(page=1, bbox=(412, 690, 520, 718)),
        recovery_history=[
            Attempt(attempt=1, method="vision_model", result="25,000", confidence=0.93)
        ],
        verification="subtotal + tax matches total",
    )
    again = FieldRecord.model_validate_json(record.model_dump_json())
    assert again == record


def test_attempt_confidence_may_be_unreported():
    attempt = Attempt(attempt=3, method="vision_model", result="25,000", confidence=None)
    assert attempt.confidence is None


def test_json_schema_is_frontend_friendly():
    """The frontend generates TypeScript from this schema: bbox needs typed items, models are closed."""
    from app.schema import DocumentResult

    schema = DocumentResult.model_json_schema()
    defs = schema["$defs"]
    bbox = defs["Source"]["properties"]["bbox"]
    assert bbox["items"]["type"] == "integer"
    assert (bbox["minItems"], bbox["maxItems"]) == (4, 4)
    for name in ("FieldRecord", "Source", "Attempt", "RuleResult"):
        assert defs[name]["additionalProperties"] is False, name
    assert schema["additionalProperties"] is False


def test_human_review_never_changes_status_or_final_value():
    from app.schema import Review

    review = Review(decision="corrected", value="25,000", note="read from the paper copy", at="2026-12-15T10:00:00Z")
    field = FieldRecord(
        field="total",
        original_value="2,500",
        final_value=None,
        status=FieldStatus.NEEDS_REVIEW,
        review=review,
    )
    assert field.status == FieldStatus.NEEDS_REVIEW
    assert field.final_value is None
    assert field.review.value == "25,000"


def test_review_decision_is_closed_and_value_is_bounded():
    from app.schema import Review

    with pytest.raises(ValidationError):
        Review(decision="approved", value="1", at="2026-12-15T10:00:00Z")
    with pytest.raises(ValidationError):
        Review(decision="corrected", value="x" * 201, at="2026-12-15T10:00:00Z")
    with pytest.raises(ValidationError):
        Review(decision="corrected", value="", at="2026-12-15T10:00:00Z")


def test_only_needs_review_fields_can_carry_a_review():
    from app.schema import Review

    with pytest.raises(ValidationError):
        FieldRecord(
            field="total",
            original_value="25,000",
            final_value="25,000",
            status=FieldStatus.VERIFIED,
            verification="subtotal + tax matches total",
            review=Review(decision="confirmed", value="25,000", at="2026-12-15T10:00:00Z"),
        )


def test_document_events_default_empty_and_are_closed():
    from app.schema import DocumentResult, Event

    doc = DocumentResult(id="a" * 32, filename="x.png", fields=[], rule_results=[])
    assert doc.events == []
    event = Event(at="2026-12-15T10:00:00Z", kind="review", field="total", message="Human corrected the total")
    assert event.kind == "review"
    with pytest.raises(ValidationError):
        Event(at="2026-12-15T10:00:00Z", kind="mystery", message="x")
