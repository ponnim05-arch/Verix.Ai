"""Fixes from the independent review of T1-T5a: I1 (vouching), I2 (stale rule_results), M3 (date drift), M4 (time limit)."""

from datetime import date, datetime, timezone

import numpy as np
import pytest

from app import recovery_run as rr
from app.derived import ensure_derived
from app.limits import manual_recovery_seconds_from_env
from app.recovery import NullVisionProvider, RecoveryBudget, RecoveryOutcome
from app.recovery_run import RecoveryConflict, apply_run, recover_document
from app.schema import Attempt, DocumentResult, FieldRecord, FieldStatus, Review, Source
from test_scenarios import FakeVision, field, make_client, recover, upload_sample

NOW = datetime(2026, 1, 2, 3, 4, 5, tzinfo=timezone.utc)
IMAGE = np.zeros((20, 20, 3), np.uint8)


def rec(name, original, conf=0.92, review=None, status=FieldStatus.NEEDS_REVIEW, final=None, extra_attempts=0):
    history = [Attempt(attempt=1, method="ocr", result=original, confidence=conf)]
    for i in range(extra_attempts):
        history.append(Attempt(attempt=i + 2, method="alt_ocr", result=original, confidence=conf))
    return FieldRecord(
        field=name, original_value=original, final_value=final, status=status,
        source=Source(page=1, bbox=[0, 0, 10, 10]), review=review, recovery_history=history,
        verification="confirmed by rule" if status != FieldStatus.NEEDS_REVIEW else None,
    )


def blank(name):
    return FieldRecord(field=name, original_value=None, final_value=None, status=FieldStatus.NEEDS_REVIEW)


def document(subtotal, tax, total):
    fields = [blank("invoice_number"), blank("date"), blank("customer_name"), subtotal, tax, total, blank("gstin")]
    return ensure_derived(DocumentResult(id="x" * 32, filename="f.png", fields=fields, rule_results=[], warnings=[]),
                          date(2026, 1, 1))


def fake_reader(replies, seen):
    """A controlled re-read: `replies` maps a field to the text the 'OCR' returns; accept() is the real gate."""

    def fake(image, name, bbox, *, accept, **kw):
        seen.append(name)
        text = replies.get(name)
        note = accept(text) if text else None
        attempts = [Attempt(attempt=1, method="alt_ocr", result=text, confidence=0.7 if text else None)]
        return RecoveryOutcome(text if note else None, note, attempts, ["passed" if note else "not_checked"])

    return fake


# ----------------------------------------------------------------------------- I1
def test_a_corrected_neighbour_never_vouches_for_a_misread_total(monkeypatch):
    """The person corrected subtotal 100.00 to 110.00. The machine reading 100.00 + tax 18.00 must not confirm a total of 118.00."""
    corrected = Review(decision="corrected", value="110.00", at="2026-01-01T00:00:00Z", previous_value="100.00")
    doc = document(rec("subtotal", "100.00", review=corrected), rec("tax", "18.00"), rec("total", "128.00"))
    seen: list[str] = []
    monkeypatch.setattr(rr, "recover_field", fake_reader({"total": "118.00"}, seen))
    outcome = recover_document(doc, IMAGE, NullVisionProvider(), budget=RecoveryBudget(), today=date(2026, 1, 1))
    assert "total" not in outcome.patches or outcome.patches["total"].status == FieldStatus.NEEDS_REVIEW
    assert all(p.final_value is None for p in outcome.patches.values())
    assert outcome.recovered == []


def test_a_rejected_neighbour_never_vouches_either(monkeypatch):
    rejected = Review(decision="rejected", value="100.00", at="2026-01-01T00:00:00Z", previous_value="100.00")
    doc = document(rec("subtotal", "100.00", review=rejected), rec("tax", "18.00"), rec("total", "128.00"))
    monkeypatch.setattr(rr, "recover_field", fake_reader({"total": "118.00"}, []))
    outcome = recover_document(doc, IMAGE, NullVisionProvider(), budget=RecoveryBudget(), today=date(2026, 1, 1))
    assert all(p.final_value is None for p in outcome.patches.values())


def test_a_confirmed_neighbour_is_still_a_candidate_not_a_disputed_reading(monkeypatch):
    """The person agreed with the machine reading of subtotal, so it is used like any reading not yet re-read."""
    confirmed = Review(decision="confirmed", value="100.00", at="2026-01-01T00:00:00Z", previous_value="100.00")
    doc = document(rec("subtotal", "100.00", review=confirmed), rec("tax", "18.00"), rec("total", "128.00", extra_attempts=1))
    monkeypatch.setattr(rr, "recover_field", fake_reader({"total": "118.00"}, []))
    outcome = recover_document(doc, IMAGE, NullVisionProvider(), budget=RecoveryBudget(), today=date(2026, 1, 1))
    assert outcome.patches["total"].status == FieldStatus.RECOVERED_VERIFIED
    assert "subtotal" not in outcome.patches or outcome.patches["subtotal"].review == confirmed


def test_a_field_whose_recovery_already_failed_does_not_vouch_for_others(monkeypatch):
    """Like the first pass: a failed reading is None, so tax 18.00 and the old subtotal cannot confirm a re-read total."""
    doc = document(
        rec("subtotal", "100.00", extra_attempts=2), rec("tax", "18.00"), rec("total", "128.00"),
    )
    monkeypatch.setattr(rr, "recover_field", fake_reader({"total": "118.00"}, []))
    outcome = recover_document(doc, IMAGE, NullVisionProvider(), budget=RecoveryBudget(), today=date(2026, 1, 1))
    assert all(p.final_value is None for p in outcome.patches.values())


def test_machine_verified_neighbours_still_confirm_a_re_read(monkeypatch):
    doc = document(
        rec("subtotal", "100.00", status=FieldStatus.VERIFIED, final="100.00"),
        rec("tax", "18.00", status=FieldStatus.VERIFIED, final="18.00"),
        rec("total", "128.00", extra_attempts=1),
    )
    monkeypatch.setattr(rr, "recover_field", fake_reader({"total": "118.00"}, []))
    outcome = recover_document(doc, IMAGE, NullVisionProvider(), budget=RecoveryBudget(), today=date(2026, 1, 1))
    assert outcome.patches["total"].status == FieldStatus.RECOVERED_VERIFIED
    assert outcome.patches["total"].final_value == "118.00"


def test_a_review_saved_on_any_field_during_the_run_is_a_conflict(monkeypatch):
    doc = document(
        rec("subtotal", "100.00", status=FieldStatus.VERIFIED, final="100.00"),
        rec("tax", "18.00", status=FieldStatus.VERIFIED, final="18.00"),
        rec("total", "128.00", extra_attempts=1),
    )
    monkeypatch.setattr(rr, "recover_field", fake_reader({"total": "118.00"}, []))
    outcome = recover_document(doc, IMAGE, NullVisionProvider(), budget=RecoveryBudget(), today=date(2026, 1, 1))
    current = doc.model_copy(deep=True)
    current.fields[0].review = Review(decision="rejected", value="x", at="2026-01-01T00:00:00Z")  # invoice_number
    with pytest.raises(RecoveryConflict):
        apply_run(current, outcome)


# ----------------------------------------------------------------------------- I2
def test_rule_results_agree_with_validations_after_a_manual_recovery(tmp_path):
    client, _ = make_client(tmp_path, vision=FakeVision("25,000.00"))
    doc = upload_sample(client, "blurred_total")
    assert any(not r["passed"] for r in doc["rule_results"] if r["name"] == "totals")
    result = recover(client, doc["id"]).json()["result"]
    for payload in (result, client.get(f"/api/documents/{doc['id']}").json()):
        totals = next(r for r in payload["rule_results"] if r["name"] == "totals")
        assert totals["passed"] is True
        assert all("missing input" not in r["detail"] for r in payload["rule_results"])
    exported = client.get(f"/api/documents/{doc['id']}/export?format=json").json()
    assert "missing input" not in str(exported["rule_results"])
    assert next(r for r in exported["rule_results"] if r["name"] == "totals")["passed"] is True
    assert "missing input" not in str(exported["report"]["documents"][0]["validations"])
    assert next(v for v in result["validations"] if v["rule"] == "totals")["status"] == "passed"


# ----------------------------------------------------------------------------- M3
def test_validations_use_the_recorded_validation_date_not_the_clock():
    """An invoice dated after the day it was processed fails the date check and keeps failing when read later."""
    date_field = FieldRecord(
        field="date", original_value="01/06/2021", final_value="01/06/2021", status=FieldStatus.VERIFIED,
        verification="x", source=Source(page=1, bbox=[0, 0, 5, 5]),
    )
    result = DocumentResult(id="y" * 32, filename="f.png", fields=[date_field], rule_results=[], validated_on="2020-01-01")
    out = ensure_derived(result)
    assert next(v for v in out.validations if v.rule == "date").status == "failed"
    assert out.validated_on == "2020-01-01"
    # an old row without the date is judged by the clock (today), as before
    old = ensure_derived(result.model_copy(update={"validated_on": None}), date(2026, 1, 1))
    assert next(v for v in old.validations if v.rule == "date").status == "passed"


def test_an_invalid_validation_date_is_refused():
    with pytest.raises(ValueError):
        DocumentResult(id="y" * 32, filename="f.png", fields=[], rule_results=[], validated_on="tomorrow")


def test_processing_records_the_validation_date(tmp_path):
    from app.pipeline import process_document
    from app.samples import render_sample

    path = tmp_path / "clean.png"
    path.write_bytes(render_sample("clean"))
    result = process_document(path, today=date(2026, 3, 4))
    assert result.validated_on == "2026-03-04"


def test_a_manual_recovery_stamps_the_validation_date(monkeypatch):
    doc = document(
        rec("subtotal", "100.00", status=FieldStatus.VERIFIED, final="100.00"),
        rec("tax", "18.00", status=FieldStatus.VERIFIED, final="18.00"),
        rec("total", "128.00", extra_attempts=1),
    )
    monkeypatch.setattr(rr, "recover_field", fake_reader({"total": "118.00"}, []))
    outcome = recover_document(doc, IMAGE, NullVisionProvider(), budget=RecoveryBudget(), today=date(2026, 1, 1))
    applied = apply_run(doc.model_copy(deep=True), outcome)
    assert applied.validated_on == "2026-01-01"
    totals = next(r for r in applied.rule_results if r.name == "totals")
    assert totals.passed and "missing input" not in totals.detail


# ----------------------------------------------------------------------------- M4
def two_target_document():
    """Two independent targets: the date (checkable alone) and the total (checked against verified amounts)."""
    fields = [
        blank("invoice_number"), rec("date", "32/13/2025", conf=0.3), blank("customer_name"),
        rec("subtotal", "100.00", status=FieldStatus.VERIFIED, final="100.00"),
        rec("tax", "18.00", status=FieldStatus.VERIFIED, final="18.00"),
        rec("total", "999.00", extra_attempts=1), blank("gstin"),
    ]
    return ensure_derived(DocumentResult(id="x" * 32, filename="f.png", fields=fields, rule_results=[]), date(2026, 1, 1))


def test_a_run_stops_starting_new_fields_once_its_time_limit_is_exceeded(monkeypatch):
    """The injected clock jumps 50 s per reading; the limit is 45 s, so only the first field is started."""
    seen: list[str] = []
    monkeypatch.setattr(rr, "recover_field", fake_reader({}, seen))
    outcome = recover_document(
        two_target_document(), IMAGE, NullVisionProvider(), budget=RecoveryBudget(), today=date(2026, 1, 1),
        max_seconds=45, clock=lambda: 50.0 * len(seen),
    )
    assert len(seen) == 1
    assert outcome.ran


def test_a_run_inside_its_time_limit_attempts_every_field(monkeypatch):
    seen: list[str] = []
    monkeypatch.setattr(rr, "recover_field", fake_reader({}, seen))
    recover_document(
        two_target_document(), IMAGE, NullVisionProvider(), budget=RecoveryBudget(), today=date(2026, 1, 1),
        max_seconds=45, clock=lambda: 0.0,
    )
    assert sorted(seen) == ["date", "total"]


def test_without_a_limit_every_field_is_attempted(monkeypatch):
    seen: list[str] = []
    monkeypatch.setattr(rr, "recover_field", fake_reader({}, seen))
    recover_document(two_target_document(), IMAGE, NullVisionProvider(), budget=RecoveryBudget(), today=date(2026, 1, 1))
    assert sorted(seen) == ["date", "total"]


@pytest.mark.parametrize("raw,expected", [(None, 45), ("", 45), ("10", 10), ("0", 45), ("abc", 45), ("601", 45), ("600", 600)])
def test_the_manual_recovery_seconds_setting(raw, expected):
    env = {} if raw is None else {"VERIX_MANUAL_RECOVERY_SECONDS": raw}
    assert manual_recovery_seconds_from_env(env) == expected
