"""The healing loop logs every attempt as a RecoveryEvent (success, failure and skip); a failed field is
not_recoverable with a reason, never a guess."""

from datetime import date, datetime, timezone

import numpy as np
import pytest
from PIL import Image

from app import pipeline as pipeline_module
from app.extract import Candidate
from app.heal import HealLimits
from app.pipeline import run_document
from app.samples import render_sample
from app.schema import FieldStatus, RecoveryEvent

NOW = datetime(2026, 1, 2, 3, 4, 5, tzinfo=timezone.utc)
TODAY = date(2026, 1, 1)
EVENT_FIELDS = set(RecoveryEvent.model_fields)
CLEANUPS = {"enhance_reocr", "alt_ocr", "preprocess_contrast", "preprocess_binarize", "preprocess_deskew"}


class FakeVision:
    def __init__(self, reply=None):
        self.reply, self.calls = reply, 0

    def read_region(self, image, field):
        self.calls += 1
        return self.reply if field == "total" else None


def sample(tmp_path, name):
    path = tmp_path / f"{name}.png"
    path.write_bytes(render_sample(name))
    return path


def run(tmp_path, name, limits=None, **kw):
    kw.setdefault("now", lambda: NOW)
    kw.setdefault("today", TODAY)
    return run_document(sample(tmp_path, name), limits=limits or HealLimits(), **kw)[0]


def events_of(result, field):
    return [e for e in result.recovery_events if e.field == field]


def test_a_clean_invoice_logs_no_recovery(tmp_path):
    assert run(tmp_path, "clean").recovery_events == []


def test_a_wrong_total_logs_each_attempt_with_the_arithmetic_diagnosis(tmp_path):
    result = run(tmp_path, "wrong_total", vision=FakeVision(None))
    events = events_of(result, "total")
    assert events[0].method == "alt_ocr"  # resolution first for a sum that does not add up
    assert {e.method for e in events} >= {"alt_ocr", "enhance_reocr", "vision_model"}
    # subtotal and tax are unconfirmed (the sum fails), so no amount is calculated from them to constrain the total
    assert "constrained" not in {e.method for e in events}
    assert [e.attempt for e in events] == list(range(2, len(events) + 2))  # attempt 1 is the first read
    assert all(e.error_category == "arithmetic_mismatch" for e in events)
    assert all(e.run == 0 and e.field == "total" for e in events)
    assert all(e.outcome == "unsuccessful" for e in events)
    assert events[0].original_value == "Rs. 26,000.00"
    assert events[0].recovered_value == "Rs. 26,000.00"  # identical re-read: logged, not recovered
    assert "25000" in events[0].detected_error
    assert events[0].validation_result == "failed"
    assert events[0].confidence_before == pytest.approx(0.96, abs=0.03)
    assert events[0].confidence_after is not None
    vision = next(e for e in events if e.method == "vision_model")
    assert vision.recovered_value is None and vision.confidence_after is None
    total = next(f for f in result.fields if f.field == "total")
    assert total.status == FieldStatus.NOT_RECOVERABLE and total.final_value is None
    assert total.reason.startswith("Could not be verified. Tried ")


def test_a_blurred_total_recovered_by_vision_logs_a_recovered_event(tmp_path):
    result = run(tmp_path, "blurred_total", vision=FakeVision("25,000.00"))
    events = events_of(result, "total")
    assert events[-1].method == "vision_model" and events[-1].outcome == "recovered"
    assert all(e.outcome == "unsuccessful" and e.method in CLEANUPS for e in events[:-1])
    assert all(e.error_category == "unreadable_region" for e in events)
    assert events[-1].recovered_value == "25,000.00" and events[-1].validation_result == "passed"
    assert events[-1].confidence_after is None  # a vision model reports no confidence
    total = next(f for f in result.fields if f.field == "total")
    assert total.status == FieldStatus.HEALED and total.final_value == "25,000.00"


def test_event_fields_are_complete_and_ids_unique(tmp_path):
    result = run(tmp_path, "wrong_total", vision=FakeVision(None))
    assert result.recovery_events
    ids = [e.id for e in result.recovery_events]
    assert len(ids) == len(set(ids))
    for e in result.recovery_events:
        assert set(e.model_dump()) == EVENT_FIELDS
        assert e.at == "2026-01-02T03:04:05Z"
        assert e.detected_error and e.diagnosis and e.id
        assert e.validation_result in ("passed", "failed", "not_checked")


def test_the_attempt_limit_bounds_the_event_log(tmp_path):
    for limit in (2, 5):
        result = run(tmp_path, "wrong_total", limits=HealLimits(max_attempts_per_field=limit), vision=FakeVision(None))
        made = [e for e in events_of(result, "total") if e.outcome != "skipped"]
        assert 1 <= len(made) <= limit


def test_summary_recovery_attempts_counts_the_events(tmp_path):
    result = run(tmp_path, "wrong_total", vision=FakeVision(None))
    assert result.summary.attempts == len(result.recovery_events)


# --- format fixes are not applied ---

@pytest.fixture
def blank_png(tmp_path):
    path = tmp_path / "blank.png"
    Image.fromarray(np.full((2339, 1654, 3), 255, dtype=np.uint8)).save(path)
    return path


def read_as(monkeypatch, **fields):
    candidates = {
        name: Candidate(name, text, 0.97, (100, 100 + 120 * i, 600, 160 + 120 * i))
        for i, (name, text) in enumerate(fields.items())
    }
    monkeypatch.setattr(pipeline_module, "extract_candidates", lambda words: candidates)


def test_a_one_character_gstin_fix_is_not_applied(blank_png, monkeypatch):
    read_as(monkeypatch, gstin="27AAPFUO939F1ZV")
    result = run_document(blank_png, limits=HealLimits(), now=lambda: NOW, today=TODAY)[0]
    gstin = next(f for f in result.fields if f.field == "gstin")
    assert gstin.status == FieldStatus.NOT_RECOVERABLE and gstin.final_value is None
    assert gstin.original_value == "27AAPFUO939F1ZV"
    assert events_of(result, "gstin")[-1].outcome in ("unsuccessful", "skipped")


def test_a_date_that_needs_normalising_is_not_applied(blank_png, monkeypatch):
    read_as(monkeypatch, date="14.03.2025")
    result = run_document(blank_png, limits=HealLimits(), now=lambda: NOW, today=TODAY)[0]
    date_field = next(f for f in result.fields if f.field == "date")
    assert date_field.status == FieldStatus.NOT_RECOVERABLE and date_field.final_value is None


def test_arithmetic_alone_never_becomes_a_value_from_unverified_amounts(blank_png, monkeypatch):
    read_as(monkeypatch, subtotal="Rs. 21,186.00", tax="Rs. 3,814.00")  # no printed rate: nothing confirms them
    result = run_document(blank_png, limits=HealLimits(), now=lambda: NOW, today=TODAY)[0]
    total = next(f for f in result.fields if f.field == "total")
    assert total.final_value is None and total.status == FieldStatus.NOT_RECOVERABLE


# --- ids and de-duplication ---

from app.recovery_log import merge_events  # noqa: E402


def test_ids_are_deterministic_and_merging_the_same_events_twice_adds_nothing(tmp_path):
    first = run(tmp_path, "wrong_total", vision=FakeVision(None))
    second = run(tmp_path, "wrong_total", vision=FakeVision(None))
    assert [e.id for e in first.recovery_events] == [e.id for e in second.recovery_events]
    assert merge_events(first.recovery_events, second.recovery_events) == first.recovery_events
    assert merge_events([], first.recovery_events + first.recovery_events) == first.recovery_events
