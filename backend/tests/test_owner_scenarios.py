"""The owner's seven scenarios, end to end on generated invoices (Tesseract for OCR; the vision model is a test
double that answers what it is told, or None for UNKNOWN). Confidence is reported next to the status, never instead
of it, and a model's answer alone never makes a value verified."""

from datetime import date

import pytest

from app import pipeline as pipeline_module
from app.extract import Candidate
from app.heal import HealLimits
from app.pipeline import run_document
from app.samples import make_variant, render_sample
from app.schema import FieldStatus
from app.vision import _usable

TODAY = date(2026, 1, 1)
LIMITS = HealLimits(max_attempts_per_field=8, max_seconds=60.0, max_vision_calls=3)


class Vision:
    def __init__(self, **replies):
        self.replies, self.fields = replies, []

    def read_region(self, image, field):
        self.fields.append(field)
        return self.replies.get(field)


def _run(tmp_path, png, vision=None):
    path = tmp_path / "in.png"
    path.write_bytes(png)
    result, _ = run_document(path, vision=vision, limits=LIMITS, today=TODAY)
    return result, {f.field: f for f in result.fields}


def _signals(record):
    return {s.name: s for s in record.confidence.signals}


def test_1_clean_invoice_is_verified_with_high_confidence_and_no_healing(tmp_path):
    result, got = _run(tmp_path, render_sample("clean"))
    assert all(f.status == FieldStatus.VERIFIED for f in got.values())
    assert result.recovery_events == [] and result.outcome == "complete"
    assert got["total"].confidence.level == "high" and _signals(got["total"])["rules"].value == 1.0


def test_2_blurry_total_read_by_vision_is_healed_with_medium_confidence(tmp_path):
    result, got = _run(tmp_path, render_sample("blurred_total"), Vision(total="Rs. 25,000.00"))
    total = got["total"]
    assert total.status == FieldStatus.HEALED and total.final_value == "Rs. 25,000.00"
    assert total.method == "vision_model" and any(c.startswith("totals") for c in total.checks_passed)
    # the totals rule confirmed it, but no second method read it: medium, not low (old bug) and not high
    assert total.confidence.level == "medium"
    assert _signals(total)["ocr"].value is None and _signals(total)["agreement"].value == 0.0


def test_3_ocr_misreading_a_number_is_corrected_from_the_region_or_calculated(tmp_path, monkeypatch):
    real = pipeline_module.extract_candidates

    def misread(words):
        found = real(words)
        found["total"] = Candidate("total", "Rs. 2,500.00", 0.45, found["total"].bbox)
        return found

    monkeypatch.setattr(pipeline_module, "extract_candidates", misread)
    _, got = _run(tmp_path, render_sample("clean"))
    total = got["total"]
    assert total.original_value == "Rs. 2,500.00"
    assert (total.status, total.final_value) in {(FieldStatus.HEALED, "Rs. 25,000.00"), (FieldStatus.DERIVED, "25,000.00")}


def test_4_missing_field_is_calculated_and_labelled(tmp_path):
    _, got = _run(tmp_path, render_sample("missing_total"))
    total = got["total"]
    assert total.status == FieldStatus.DERIVED and total.final_value == "25,000.00"
    assert total.evidence.kind == "formula" and total.confidence is None  # no reading of the page stands behind it


def test_5_conflicting_ocr_and_vision_end_not_recoverable_with_the_readings_named(tmp_path):
    # the smudged customer name: OCR re-reads say 'Acme Traders Pvt Lid' at 0.93, the vision model 'Ltd'
    png, truth = make_variant("clean", smudge=("customer_name",), smudge_radius=4)
    _, got = _run(tmp_path, png, Vision(customer_name=truth["customer_name"]))
    name = got["customer_name"]
    assert name.status == FieldStatus.NOT_RECOVERABLE and name.final_value is None
    assert "Readings disagree" in name.reason and "vision model 'Acme Traders Pvt Ltd'" in name.reason


def test_6_an_incorrect_printed_total_is_reported_and_never_silently_changed(tmp_path):
    result, got = _run(tmp_path, render_sample("wrong_total"), Vision())
    total = got["total"]
    assert total.original_value == "Rs. 26,000.00"  # the printed value is kept as printed
    assert total.status == FieldStatus.NOT_RECOVERABLE and total.final_value is None  # not replaced by 25,000
    totals = next(v for v in result.validations if v.rule == "totals")
    assert totals.status == "failed" and "26000.00" in totals.reason and "25000.00" in totals.reason
    assert result.outcome == "partial"


def test_7_vision_unknown_is_no_reading_so_the_total_is_calculated(tmp_path):
    assert _usable("UNKNOWN") is None  # the real provider maps UNKNOWN to no reading
    vision = Vision(total=None)
    _, got = _run(tmp_path, render_sample("blurred_total"), vision)
    total = got["total"]
    assert "total" in vision.fields
    assert total.status == FieldStatus.DERIVED and total.final_value == "25,000.00"
    assert any(a.method == "vision_model" and a.result is None for a in total.recovery_history)


@pytest.mark.parametrize("field", ["invoice_number", "customer_name"])
def test_a_wrong_vision_answer_never_becomes_a_healed_value(tmp_path, field):
    png, truth = make_variant("clean", smudge=(field,), smudge_radius=5)
    _, got = _run(tmp_path, png, Vision(**{field: truth[field][:-1] + "9"}))
    assert got[field].final_value in (None, truth[field])
