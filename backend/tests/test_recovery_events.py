"""The initial pipeline logs every recovery attempt as a RecoveryEvent (run 0) and offers suggestions, never values."""

from datetime import datetime, timezone

import numpy as np
import pytest
from PIL import Image

from app import pipeline as pipeline_module
from app.extract import Candidate
from app.pipeline import process_document
from app.recovery import NullVisionProvider, RecoveryBudget
from app.samples import render_sample
from app.schema import FieldStatus, RecoveryEvent

NOW = datetime(2026, 1, 2, 3, 4, 5, tzinfo=timezone.utc)
EVENT_FIELDS = set(RecoveryEvent.model_fields)


class FakeVision:
    def __init__(self, reply=None):
        self.reply, self.calls = reply, 0

    def read_region(self, image, field):
        self.calls += 1
        return self.reply


def sample(tmp_path, name):
    path = tmp_path / f"{name}.png"
    path.write_bytes(render_sample(name))
    return path


def run(tmp_path, name, **kw):
    kw.setdefault("now", lambda: NOW)
    return process_document(sample(tmp_path, name), **kw)


def events_of(result, field):
    return [e for e in result.recovery_events if e.field == field]


def test_a_clean_invoice_logs_only_the_recoveries_it_needed(tmp_path):
    result = run(tmp_path, "clean")
    assert {e.field for e in result.recovery_events} <= {"gstin"}  # the low-confidence GSTIN is re-read
    for e in result.recovery_events:
        assert e.outcome == "recovered" or e.outcome == "unsuccessful"


def test_a_wrong_total_logs_each_attempt_with_the_arithmetic_diagnosis(tmp_path):
    result = run(tmp_path, "wrong_total", vision=FakeVision(None))
    events = events_of(result, "total")
    assert [e.method for e in events] == ["alt_ocr", "enhance_reocr", "vision_model"]
    assert [e.attempt for e in events] == [1, 2, 3]
    assert all(e.error_category == "arithmetic_mismatch" for e in events)
    assert all(e.run == 0 and e.field == "total" for e in events)
    assert [e.outcome for e in events] == ["unsuccessful", "unsuccessful", "human_review_required"]
    assert events[0].original_value == "Rs. 26,000.00"
    assert events[0].recovered_value == "Rs. 26,000.00"  # identical re-read: logged, not recovered
    assert "25000" in events[0].detected_error
    assert events[0].diagnosis
    assert events[0].validation_result == "failed"
    assert events[0].confidence_before == pytest.approx(0.96)
    assert events[0].confidence_after is not None
    assert events[2].recovered_value is None and events[2].confidence_after is None
    total = next(f for f in result.fields if f.field == "total")
    assert total.status == FieldStatus.NEEDS_REVIEW and total.final_value is None


def test_a_blurred_total_recovered_by_vision_logs_a_recovered_event(tmp_path):
    result = run(tmp_path, "blurred_total", vision=FakeVision("25,000.00"))
    events = events_of(result, "total")
    assert [e.method for e in events] == ["enhance_reocr", "alt_ocr", "vision_model"]
    assert [e.outcome for e in events] == ["unsuccessful", "unsuccessful", "recovered"]
    assert all(e.error_category == "unreadable_region" for e in events)
    assert events[-1].recovered_value == "25,000.00" and events[-1].validation_result == "passed"
    assert events[0].original_value is None and events[0].confidence_before is None
    assert events[-1].confidence_after is None  # a vision model reports no confidence


def test_event_fields_are_complete_and_ids_unique(tmp_path):
    result = run(tmp_path, "wrong_total", vision=FakeVision(None))
    assert result.recovery_events
    ids = [e.id for e in result.recovery_events]
    assert len(ids) == len(set(ids))
    for e in result.recovery_events:
        dumped = e.model_dump()
        assert set(dumped) == EVENT_FIELDS
        assert e.at == "2026-01-02T03:04:05Z"
        assert e.detected_error and e.diagnosis and e.id
        assert e.validation_result in ("passed", "failed", "not_checked")


def test_the_budget_limits_attempts_and_the_event_log(tmp_path):
    result = run(tmp_path, "wrong_total", vision=FakeVision(None), budget=RecoveryBudget(max_attempts=2))
    assert [e.method for e in events_of(result, "total")] == ["alt_ocr", "vision_model"]
    result = run(tmp_path, "wrong_total", vision=FakeVision(None), budget=RecoveryBudget(max_attempts=5))
    assert [e.method for e in events_of(result, "total")] == [
        "alt_ocr", "enhance_reocr", "preprocess_binarize", "preprocess_contrast", "vision_model",
    ]


def test_the_env_default_budget_is_three(tmp_path, monkeypatch):
    monkeypatch.delenv("VERIX_RECOVERY_ATTEMPTS", raising=False)
    result = run(tmp_path, "wrong_total", vision=FakeVision(None))
    assert len(events_of(result, "total")) == 3
    monkeypatch.setenv("VERIX_RECOVERY_ATTEMPTS", "2")
    result = run(tmp_path, "wrong_total", vision=FakeVision(None))
    assert len(events_of(result, "total")) == 2


def test_summary_recovery_attempts_counts_the_events(tmp_path):
    result = run(tmp_path, "wrong_total", vision=FakeVision(None))
    assert result.summary.recovery_attempts == len(result.recovery_events)


# --- suggestions ---

@pytest.fixture
def blank_png(tmp_path):
    path = tmp_path / "blank.png"
    Image.fromarray(np.full((2339, 1654, 3), 255, dtype=np.uint8)).save(path)
    return path


def read_as(monkeypatch, **fields):
    candidates = {
        name: Candidate(name, text, 0.97, [100, 100 + 120 * i, 600, 160 + 120 * i])
        for i, (name, text) in enumerate(fields.items())
    }
    monkeypatch.setattr(pipeline_module, "extract_candidates", lambda words: candidates)


def test_a_one_character_gstin_fix_is_a_suggestion_never_a_value(blank_png, monkeypatch):
    read_as(monkeypatch, gstin="27AAPFUO939F1ZV")
    result = process_document(blank_png, now=lambda: NOW)
    gstin = next(f for f in result.fields if f.field == "gstin")
    assert gstin.status == FieldStatus.NEEDS_REVIEW and gstin.final_value is None
    assert gstin.suggestion is not None
    assert gstin.suggestion.value == "27AAPFU0939F1ZV"
    assert gstin.suggestion.method == "format_correction" and gstin.suggestion.validation == "passed"
    assert gstin.suggestion.at == "2026-01-02T03:04:05Z"
    assert gstin.state == "pending_verification"
    last = events_of(result, "gstin")[-1]
    assert last.method == "format_correction" and last.outcome == "awaiting_verification"
    assert last.recovered_value == "27AAPFU0939F1ZV" and last.validation_result == "passed"
    assert last.error_category == "invalid_format"


def test_an_unfixable_gstin_gets_no_suggestion_and_ends_in_human_review(blank_png, monkeypatch):
    read_as(monkeypatch, gstin="27AAPFU0939F1ZW")
    result = process_document(blank_png, now=lambda: NOW)
    gstin = next(f for f in result.fields if f.field == "gstin")
    assert gstin.suggestion is None and gstin.state == "needs_review"
    assert events_of(result, "gstin")[-1].outcome == "human_review_required"


def test_a_date_normalisation_is_a_suggestion_not_a_value(blank_png, monkeypatch):
    read_as(monkeypatch, date="14.03.2025")
    result = process_document(blank_png, now=lambda: NOW)
    date_field = next(f for f in result.fields if f.field == "date")
    assert date_field.status == FieldStatus.NEEDS_REVIEW and date_field.final_value is None
    assert date_field.suggestion is not None and date_field.suggestion.value == "14/03/2025"
    assert date_field.suggestion.validation == "passed"


def test_verified_fields_never_carry_a_suggestion(tmp_path):
    result = run(tmp_path, "clean")
    assert all(f.suggestion is None for f in result.fields)


def test_arithmetic_alone_never_becomes_a_value_or_a_suggestion_from_unverified_amounts(tmp_path):
    result = run(tmp_path, "missing_total")
    total = next(f for f in result.fields if f.field == "total")
    assert total.final_value is None and total.suggestion is None  # subtotal and tax are not verified


# --- ids, de-duplication, manual-run suggestions ---

from app.derived import ensure_derived  # noqa: E402
from app.recovery_log import merge_events  # noqa: E402
from app.recovery_run import RecoveryConflict, apply_run, recover_document  # noqa: E402
from app.schema import DocumentResult, FieldRecord, Source  # noqa: E402


def test_ids_are_deterministic_and_merging_the_same_events_twice_adds_nothing(tmp_path):
    first = run(tmp_path, "wrong_total", vision=FakeVision(None))
    second = run(tmp_path, "wrong_total", vision=FakeVision(None))
    assert [e.id for e in first.recovery_events] == [e.id for e in second.recovery_events]
    assert merge_events(first.recovery_events, second.recovery_events) == first.recovery_events
    assert merge_events([], first.recovery_events + first.recovery_events) == first.recovery_events


def _verified(name, value):
    return FieldRecord(field=name, original_value=value, final_value=value, status=FieldStatus.VERIFIED,
                       verification="rule passed", source=Source(page=1, bbox=[10, 10, 20, 20]))


def _doc_with_unread_total():
    return DocumentResult(id="a" * 32, filename="x.png", rule_results=[], fields=[
        _verified("subtotal", "Rs. 21,186.00"), _verified("tax", "Rs. 3,814.00"),
        FieldRecord(field="total", original_value=None, final_value=None, status=FieldStatus.NEEDS_REVIEW,
                    source=Source(page=1, bbox=[100, 300, 700, 360])),
    ])


def test_a_manual_run_offers_an_arithmetic_suggestion_from_verified_amounts_and_never_a_value():
    blank = np.full((600, 900, 3), 255, dtype=np.uint8)
    doc = _doc_with_unread_total()
    outcome = recover_document(doc, blank, NullVisionProvider(), budget=RecoveryBudget(max_attempts=3),
                               now=lambda: NOW)
    assert doc.fields[2].suggestion is None  # the input is not modified
    updated = ensure_derived(apply_run(doc.model_copy(deep=True), outcome))
    total = updated.fields[2]
    assert total.status == FieldStatus.NEEDS_REVIEW and total.final_value is None
    assert total.suggestion is not None and total.suggestion.value == "Rs. 25,000.00"
    assert total.suggestion.method == "arithmetic" and total.suggestion.validation == "not_checked"
    assert total.state == "pending_verification"
    last = [e for e in updated.recovery_events if e.field == "total"][-1]
    assert last.method == "arithmetic" and last.outcome == "awaiting_verification" and last.run == 1
    assert updated.recovery_runs == 1
    assert outcome.recovered == []


def test_applying_the_same_run_twice_is_a_conflict_and_never_duplicates_events():
    blank = np.full((600, 900, 3), 255, dtype=np.uint8)
    doc = _doc_with_unread_total()
    outcome = recover_document(doc, blank, NullVisionProvider(), budget=RecoveryBudget(max_attempts=3), now=lambda: NOW)
    once = apply_run(doc.model_copy(deep=True), outcome)
    with pytest.raises(RecoveryConflict):
        apply_run(once, outcome)
    assert len({e.id for e in once.recovery_events}) == len(once.recovery_events)


def test_apply_refuses_when_a_field_changed_under_it():
    blank = np.full((600, 900, 3), 255, dtype=np.uint8)
    doc = _doc_with_unread_total()
    outcome = recover_document(doc, blank, NullVisionProvider(), budget=RecoveryBudget(max_attempts=3), now=lambda: NOW)
    other = doc.model_copy(deep=True)
    other.fields[2].original_value = "Rs. 1.00"
    with pytest.raises(RecoveryConflict):
        apply_run(other, outcome)
