"""The gate for fields no cross-field rule checks (invoice number, vendor and customer text).

A re-read of such a field may become `healed` only when two independent methods agree on the same value and
neither has an unread glyph, or (invoice number only: the one text field with a real format) when its OCR
confidence is >= 0.85 and the format fully validates. A lone vision reading, or two readings that disagree, never
heal it: the field ends `not_recoverable` with a reason naming the readings. Vision is asked for these fields too,
so it can supply the second, independent reading.
"""

from datetime import date
from pathlib import Path

import numpy as np
import pytest

from app import heal as heal_module
from app.derived import ensure_derived
from app.heal import HealLimits, heal_document
from app.pipeline import run_document
from app.rules import text_problem
from app.samples import make_variant
from app.schema import Attempt, DocumentResult, FieldRecord, FieldStatus, Source

TODAY = date(2026, 1, 1)
LIMITS = HealLimits(max_attempts_per_field=8, max_seconds=60.0, max_vision_calls=3)
BLANK = np.full((400, 400, 3), 255, np.uint8)


class Vision:
    def __init__(self, **replies):
        self.replies, self.fields = replies, []

    def read_region(self, image, field):
        self.fields.append(field)
        return self.replies.get(field)


def _open(field, value, conf, y=10):
    return FieldRecord(
        field=field, original_value=value, final_value=None, status=FieldStatus.NOT_RECOVERABLE,
        reason="Awaiting healing", source=Source(page=1, bbox=[10, y, 300, y + 30]),
        recovery_history=[Attempt(attempt=1, method="ocr", result=value, confidence=conf)],
    )


def _heal(record, monkeypatch, reads=None, vision=None, progress=None):
    """Heal one built field on a blank page; `reads` scripts the OCR re-read steps: {method: (text, conf)}."""
    reads = reads or {}
    real = heal_module.read_step

    def scripted(method, image, field, bbox, provider):
        if method == "vision_model":
            return real(method, image, field, bbox, provider)
        return reads.get(method, (None, None))

    monkeypatch.setattr(heal_module, "read_step", scripted)
    result = ensure_derived(DocumentResult(
        id="a" * 32, filename="x.png", fields=[record], rule_results=[], validated_on=TODAY.isoformat(),
    ), TODAY)
    healed = heal_document(result, BLANK, vision=vision, limits=LIMITS, today=TODAY, progress=progress)
    return next(f for f in healed.fields if f.field == record.field)


# ------------------------------------------------------------------------------------------- the format rule

@pytest.mark.parametrize("value,ok", [
    ("INV-2025-0042", True), ("INV/25/042", True), ("INV 2025 42", True), ("#INV_7.1", True),
    ("INV- 2025-004?", False), ("INV-2025-004?", False), ("INV- 2025-0042", False), ("INV|2025", False),
    ("NV-20; ‘7", False), ("INV  2025", False), ("AB", False), ("INVOICE", False), ("1" * 41, False),
])
def test_invoice_number_format_rejects_unread_glyphs_and_stray_characters(value, ok):
    assert (text_problem("invoice_number", value) is None) is ok


def test_a_name_may_hold_punctuation_but_no_unread_glyph():
    assert text_problem("customer_name", "Acme Traders Pvt. Ltd (Unit-2) & Co") is None
    assert text_problem("customer_name", "Acme Trad?rs") is not None
    assert text_problem("vendor_email", "billing@acme.example") is None


# ------------------------------------------------------------------------------------------------ the gate

def test_a_confident_re_read_with_an_unread_glyph_is_never_healed(monkeypatch):
    got = _heal(_open("invoice_number", "NV-20; 7", 0.49), monkeypatch,
                reads={"preprocess_contrast": ("INV- 2025-004?", 0.89)})
    assert got.status == FieldStatus.NOT_RECOVERABLE and got.final_value is None
    assert got.original_value == "NV-20; 7"


def test_a_confident_invoice_number_with_a_valid_format_heals_alone(monkeypatch):
    got = _heal(_open("invoice_number", "NV-20; 7", 0.49), monkeypatch,
                reads={"preprocess_contrast": ("INV-2025-0042", 0.9)})
    assert got.status == FieldStatus.HEALED and got.final_value == "INV-2025-0042"


def test_a_confident_name_re_read_alone_is_not_enough(monkeypatch):
    # the live case: the smudged customer name re-read as 'Acme Traders Pvt Lid' at 0.93
    got = _heal(_open("customer_name", "Acrne Track Pvt itd", 0.6), monkeypatch,
                reads={"preprocess_contrast": ("Acme Traders Pvt Lid", 0.93)})
    assert got.status == FieldStatus.NOT_RECOVERABLE and got.final_value is None


def test_two_independent_methods_that_agree_heal_a_name(monkeypatch):
    vision = Vision(customer_name="Acme Traders Pvt Ltd")
    got = _heal(_open("customer_name", "Acrne Track Pvt itd", 0.6), monkeypatch,
                reads={"preprocess_contrast": ("Acme Traders Pvt Ltd", 0.7)}, vision=vision)
    assert "customer_name" in vision.fields  # vision is asked for a field no rule checks
    assert got.status == FieldStatus.HEALED and got.final_value == "Acme Traders Pvt Ltd"
    assert any(c.startswith("agreement") for c in got.checks_passed)
    signals = {s.name: s for s in got.confidence.signals}
    assert signals["agreement"].value > 0 and signals["ocr"].value == pytest.approx(0.7)


def test_conflicting_ocr_and_vision_end_not_recoverable_naming_both(monkeypatch):
    got = _heal(_open("customer_name", "Acrne Track Pvt itd", 0.6), monkeypatch,
                reads={"preprocess_contrast": ("Acme Traders Pvt Lid", 0.93)},
                vision=Vision(customer_name="Acme Traders Pvt Ltd"))
    assert got.status == FieldStatus.NOT_RECOVERABLE and got.final_value is None
    assert "Readings disagree" in got.reason
    assert "Acme Traders Pvt Lid" in got.reason and "Acme Traders Pvt Ltd" in got.reason


def test_a_lone_vision_reading_never_heals_a_field_no_rule_checks(monkeypatch):
    got = _heal(_open("invoice_number", "NV-20; 7", 0.49), monkeypatch, vision=Vision(invoice_number="INV-2025-0042"))
    assert got.status == FieldStatus.NOT_RECOVERABLE and got.final_value is None
    assert "not corroborated" in got.reason


def test_the_final_event_line_states_every_reading_and_the_outcome(monkeypatch):
    events = []
    _heal(_open("customer_name", "Acrne Track Pvt itd", 0.6), monkeypatch,
          reads={"preprocess_contrast": ("Acme Traders Pvt Lid", 0.93)},
          vision=Vision(customer_name="Acme Traders Pvt Ltd"), progress=events.append)
    last = [e.message for e in events if e.field == "customer_name"][-1]
    assert last.startswith("Customer name: initial 'Acrne Track Pvt itd'")
    assert "Acme Traders Pvt Lid" in last and "vision model 'Acme Traders Pvt Ltd'" in last
    assert "validation" in last and "final value none" in last and "not_recoverable" in last


# ----------------------------------------------------------------------- the live cases, offline (stub vision)

@pytest.mark.parametrize("field,truth", [("invoice_number", "INV-2025-0042"), ("customer_name", "Acme Traders Pvt Ltd")])
@pytest.mark.parametrize("reply", ["right", "wrong", None])
def test_a_smudged_text_field_is_healed_correctly_or_not_at_all(tmp_path, field, truth, reply):
    png, printed = make_variant("clean", smudge=(field,), smudge_radius=4)
    assert printed[field] == truth
    path = Path(tmp_path) / "in.png"
    path.write_bytes(png)
    answer = {"right": truth, "wrong": truth[:-1] + "7", None: None}[reply]
    result, _ = run_document(path, vision=Vision(**{field: answer}), limits=LIMITS, today=TODAY)
    record = next(f for f in result.fields if f.field == field)
    assert (record.status, record.final_value) in {(FieldStatus.HEALED, truth), (FieldStatus.VERIFIED, truth),
                                                   (FieldStatus.NOT_RECOVERABLE, None)}, record


def test_the_first_read_needs_a_well_formed_value_too(tmp_path, monkeypatch):
    from app import pipeline as pipeline_module
    from app.extract import Candidate
    from app.pipeline import process_document
    from app.samples import render_sample

    real = pipeline_module.extract_candidates

    def fake(words):
        found = real(words)
        found["invoice_number"] = Candidate("invoice_number", "INV-2025-004?", 0.95, found["invoice_number"].bbox)
        return found

    monkeypatch.setattr(pipeline_module, "extract_candidates", fake)
    path = Path(tmp_path) / "clean.png"
    path.write_bytes(render_sample("clean"))
    record = next(f for f in process_document(path, today=TODAY).fields if f.field == "invoice_number")
    assert record.status == FieldStatus.NOT_RECOVERABLE and record.final_value is None
