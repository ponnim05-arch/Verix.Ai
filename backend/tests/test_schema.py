import pytest
from pydantic import ValidationError

from app.schema import (
    Attempt, DocumentResult, Evidence, FieldRecord, FieldStatus, RecoveryEvent, Source, Summary,
)

ATTEMPTS = [
    Attempt(attempt=1, method="ocr", result="2,500", confidence=0.5),
    Attempt(attempt=2, method="enhance_reocr", result="25,000", confidence=0.9),
]


def record(status, **kw):
    base = dict(field="total", original_value="2,500", final_value="25,000", status=status, method="ocr")
    return FieldRecord(**{**base, **kw})


def test_status_values_are_exactly_the_five():
    assert [s.value for s in FieldStatus] == ["verified", "healed", "derived", "from_history", "not_recoverable"]


# ----------------------------------------------------------------------------- the validator, one case per status
def test_verified_needs_final_value_and_method():
    ok = record(FieldStatus.VERIFIED)
    assert ok.final_value == "25,000" and ok.checks_passed == [] and ok.reason is None
    with pytest.raises(ValidationError):
        record(FieldStatus.VERIFIED, final_value=None)
    with pytest.raises(ValidationError):
        record(FieldStatus.VERIFIED, method=None)


def test_not_recoverable_needs_no_value_and_a_reason():
    ok = record(FieldStatus.NOT_RECOVERABLE, final_value=None, method=None, reason="Not found on the document")
    assert ok.final_value is None and ok.reason
    with pytest.raises(ValidationError):  # a value
        record(FieldStatus.NOT_RECOVERABLE, final_value="25,000", reason="x")
    with pytest.raises(ValidationError):  # no reason
        record(FieldStatus.NOT_RECOVERABLE, final_value=None, method=None)
    with pytest.raises(ValidationError):  # an empty reason is no reason
        record(FieldStatus.NOT_RECOVERABLE, final_value=None, method=None, reason="")


def test_healed_needs_a_recovery_history():
    ok = record(FieldStatus.HEALED, method="enhance_reocr", recovery_history=ATTEMPTS)
    assert len(ok.recovery_history) == 2
    with pytest.raises(ValidationError):
        record(FieldStatus.HEALED, method="enhance_reocr", recovery_history=[])
    with pytest.raises(ValidationError):
        record(FieldStatus.HEALED, method=None, recovery_history=ATTEMPTS)


def test_derived_and_from_history_need_evidence():
    formula = Evidence(kind="formula", formula="subtotal + tax", inputs={"subtotal": "1,000.00", "tax": "180.00"})
    ok = record(FieldStatus.DERIVED, method="derive", evidence=formula)
    assert ok.evidence.inputs["tax"] == "180.00"
    with pytest.raises(ValidationError):
        record(FieldStatus.DERIVED, method="derive")
    history = Evidence(kind="history", source_documents=["a" * 32])
    assert record(FieldStatus.FROM_HISTORY, field="vendor_name", method="history", evidence=history).evidence.kind == "history"
    with pytest.raises(ValidationError):
        record(FieldStatus.FROM_HISTORY, field="vendor_name", method="history")
    with pytest.raises(ValidationError):
        record(FieldStatus.DERIVED, final_value=None, method="derive", evidence=formula)


def test_evidence_is_closed_and_the_bbox_bounded():
    assert Evidence(kind="document", page=1, bbox=[1, 2, 3, 4]).formula is None
    with pytest.raises(ValidationError):
        Evidence(kind="document", bbox=[1, 2, 3])
    with pytest.raises(ValidationError):
        Evidence(kind="guess")
    with pytest.raises(ValidationError):
        Evidence(kind="formula", surprise=1)


def test_removed_review_fields_are_gone():
    for name in ("review", "suggestion", "state", "reviewed_by", "verification"):
        assert name not in FieldRecord.model_fields
    with pytest.raises(ValidationError):
        record(FieldStatus.VERIFIED, review={"decision": "confirmed"})
    import app.schema as schema
    assert not hasattr(schema, "Review") and not hasattr(schema, "Suggestion")


def test_valid_healed_roundtrips_json():
    original = record(
        FieldStatus.HEALED, method="vision_model", source=Source(page=1, bbox=(412, 690, 520, 718)),
        recovery_history=ATTEMPTS[:1] + [Attempt(attempt=2, method="vision_model", result="25,000", confidence=None)],
        checks_passed=["totals: subtotal + tax = total"],
    )
    assert FieldRecord.model_validate_json(original.model_dump_json()) == original


def test_new_attempt_methods_exist():
    for method in ("text_layer", "constrained", "derive", "history"):
        assert Attempt(attempt=1, method=method, result="x", confidence=None).method == method
    with pytest.raises(ValidationError):
        Attempt(attempt=1, method="human", result="x", confidence=None)


def test_recovery_event_outcomes():
    def event(outcome):
        return RecoveryEvent(
            id="r0-total-1", run=0, at="2026-12-15T10:00:00Z", field="total", attempt=1, original_value="1",
            detected_error="x", error_category="ocr_misread", diagnosis="d", method="alt_ocr", recovered_value=None,
            confidence_before=None, confidence_after=None, validation_result="not_checked", outcome=outcome,
        )

    for outcome in ("recovered", "unsuccessful", "skipped"):
        assert event(outcome).outcome == outcome
    for gone in ("awaiting_verification", "human_review_required"):
        with pytest.raises(ValidationError):
            event(gone)


def test_attempt_confidence_may_be_unreported():
    attempt = Attempt(attempt=3, method="vision_model", result="25,000", confidence=None)
    assert attempt.confidence is None


def test_json_schema_is_frontend_friendly():
    """The frontend generates TypeScript from this schema: bbox needs typed items, models are closed."""
    schema = DocumentResult.model_json_schema()
    defs = schema["$defs"]
    bbox = defs["Source"]["properties"]["bbox"]
    assert bbox["items"]["type"] == "integer"
    assert (bbox["minItems"], bbox["maxItems"]) == (4, 4)
    for name in ("FieldRecord", "Source", "Attempt", "RuleResult", "Evidence", "Summary"):
        assert defs[name]["additionalProperties"] is False, name
    assert schema["additionalProperties"] is False


def test_document_defaults_and_derived_fields():
    doc = DocumentResult(id="a" * 32, filename="x.png", fields=[], rule_results=[])
    assert doc.processing == "done" and doc.outcome is None and doc.summary is None and doc.events == []
    for state in ("queued", "running", "done", "failed"):
        assert DocumentResult(id="a" * 32, filename="x", fields=[], rule_results=[], processing=state).processing == state
    with pytest.raises(ValidationError):
        DocumentResult(id="a" * 32, filename="x", fields=[], rule_results=[], processing="paused")
    for outcome in ("processing", "complete", "partial", "failed"):
        assert DocumentResult(id="a" * 32, filename="x", fields=[], rule_results=[], outcome=outcome).outcome == outcome
    with pytest.raises(ValidationError):
        DocumentResult(id="a" * 32, filename="x", fields=[], rule_results=[], outcome="needs_review")


def test_summary_has_the_new_counts():
    assert list(Summary.model_fields) == [
        "fields", "verified", "healed", "derived", "from_history", "not_recoverable",
        "validations_failed", "attempts",
    ]


def test_document_events_default_empty_and_are_closed():
    from app.schema import Event

    event = Event(at="2026-12-15T10:00:00Z", kind="recovery", field="total", message="Total unclear -> re-read")
    assert event.kind == "recovery"
    with pytest.raises(ValidationError):
        Event(at="2026-12-15T10:00:00Z", kind="mystery", message="x")


def test_new_models_stay_closed_and_bounded():
    from app.schema import Confidence

    with pytest.raises(ValidationError):
        Confidence(score=1.5, level="high", signals=[], method="m")
