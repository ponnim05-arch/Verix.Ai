from decimal import Decimal

import numpy as np
import pytest
from PIL import Image

from app.pipeline import FIELDS, process_document
from app.recovery import NullVisionProvider
from app.confidence import ACCEPT_THRESHOLD
from app.schema import FieldStatus
from make_fixtures import make_invoice

S, T = Decimal("21186"), Decimal("3814")


class FakeVision:
    def __init__(self, reply="25,000.00"):
        self.reply, self.calls = reply, 0

    def read_region(self, image, field):
        self.calls += 1
        if isinstance(self.reply, Exception):
            raise self.reply
        return self.reply


def by_field(result):
    return {f.field: f for f in result.fields}


@pytest.fixture(scope="module")
def clean_png(tmp_path_factory):
    path = tmp_path_factory.mktemp("fx") / "clean.png"
    make_invoice(path, subtotal=S, tax=T)
    return path


@pytest.fixture(scope="module")
def blurred_png(tmp_path_factory):
    path = tmp_path_factory.mktemp("fx") / "blurred.png"
    make_invoice(path, subtotal=S, tax=T, blur_total=True)
    return path


def test_clean_invoice_is_fully_verified_and_needs_no_vision(clean_png):
    vision = FakeVision()
    result = process_document(clean_png, vision=vision)
    assert [f.field for f in result.fields] == FIELDS
    for record in result.fields:
        assert record.status != FieldStatus.NEEDS_REVIEW, record
        assert record.source is not None
        if record.status == FieldStatus.VERIFIED:
            assert record.recovery_history == []
        else:  # a low-confidence read (e.g. a long GSTIN) is re-checked, and the log says why
            assert record.recovery_history[0].method == "ocr"
            assert record.recovery_history[0].confidence < ACCEPT_THRESHOLD
    assert vision.calls == 0
    assert result.warnings == []


def test_blurred_total_with_vision_is_recovered_verified(blurred_png):
    result = process_document(blurred_png, vision=FakeVision())
    fields = by_field(result)
    total = fields["total"]
    assert total.status == FieldStatus.RECOVERED_VERIFIED
    assert total.final_value == "25,000.00"
    assert total.original_value != "25,000.00"
    assert total.recovery_history[0].method == "ocr"
    assert total.recovery_history[-1].method == "vision_model"
    assert [a.attempt for a in total.recovery_history] == list(range(1, len(total.recovery_history) + 1))
    assert total.verification
    assert fields["subtotal"].status == FieldStatus.VERIFIED
    assert fields["tax"].status == FieldStatus.VERIFIED


def test_blurred_total_without_vision_needs_review(blurred_png):
    result = process_document(blurred_png, vision=NullVisionProvider())
    fields = by_field(result)
    total = fields["total"]
    assert total.status == FieldStatus.NEEDS_REVIEW
    assert total.final_value is None
    assert [a.method for a in total.recovery_history] == ["ocr", "enhance_reocr", "alt_ocr", "vision_model"]
    # with the total unverifiable, subtotal and tax have no confirming rule: review, value kept
    for name in ("subtotal", "tax"):
        assert fields[name].status == FieldStatus.NEEDS_REVIEW
        assert fields[name].final_value is None and fields[name].original_value


def test_default_vision_is_null_and_never_fabricates(blurred_png):
    total = by_field(process_document(blurred_png))["total"]
    assert total.status == FieldStatus.NEEDS_REVIEW and total.final_value is None


def test_misread_total_is_recovered_and_original_is_kept(tmp_path):
    path = tmp_path / "misread.png"
    make_invoice(path, subtotal=S, tax=T, total_text="Rs. 2,500.00")
    total = by_field(process_document(path, vision=FakeVision()))["total"]
    assert total.status == FieldStatus.RECOVERED_VERIFIED
    assert total.original_value == "Rs. 2,500.00"
    assert total.final_value == "25,000.00"


def test_misread_total_without_vision_keeps_original_for_the_reviewer(tmp_path):
    path = tmp_path / "misread.png"
    make_invoice(path, subtotal=S, tax=T, total_text="Rs. 2,500.00")
    fields = by_field(process_document(path, vision=NullVisionProvider()))
    assert fields["total"].status == FieldStatus.NEEDS_REVIEW
    assert fields["total"].original_value == "Rs. 2,500.00"
    assert fields["total"].final_value is None
    for name in ("subtotal", "tax"):  # nothing confirms them without a verified total
        assert fields[name].status == FieldStatus.NEEDS_REVIEW
        assert fields[name].original_value and fields[name].final_value is None


def test_arithmetic_alone_never_becomes_final(tmp_path):
    path = tmp_path / "no_total.png"
    make_invoice(path, subtotal=S, tax=T, omit_total=True)
    fields = by_field(process_document(path, vision=FakeVision()))
    total = fields["total"]
    assert total.status == FieldStatus.NEEDS_REVIEW
    assert total.final_value is None and total.original_value is None
    assert total.recovery_history == []


def test_vision_failure_still_finishes_with_needs_review(blurred_png):
    result = process_document(blurred_png, vision=FakeVision(RuntimeError("provider down")))
    assert by_field(result)["total"].status == FieldStatus.NEEDS_REVIEW


def test_blank_page_all_needs_review_no_crash(tmp_path):
    path = tmp_path / "blank.png"
    Image.fromarray(np.full((2339, 1654, 3), 255, dtype=np.uint8)).save(path)
    result = process_document(path, vision=FakeVision())
    assert [f.field for f in result.fields] == FIELDS
    assert all(f.status == FieldStatus.NEEDS_REVIEW for f in result.fields)
    assert all(f.final_value is None and f.original_value is None for f in result.fields)


def test_multipage_pdf_warns(clean_png, tmp_path):
    pdf = tmp_path / "two.pdf"
    first = Image.open(clean_png).convert("RGB")
    first.save(pdf, "PDF", resolution=200.0, save_all=True, append_images=[first.copy()])
    result = process_document(pdf, vision=NullVisionProvider())
    assert any("Only page 1 of 2" in w for w in result.warnings)
    assert by_field(result)["total"].status == FieldStatus.VERIFIED


def test_rule_results_reflect_final_values(clean_png):
    result = process_document(clean_png)
    assert {r.name for r in result.rule_results} == {"totals", "gst_rate", "date", "gstin"}
    assert all(r.passed for r in result.rule_results)


# --- final review fixes: nothing with a cross-check rule may turn green without that check ---

from app import pipeline as pipeline_module  # noqa: E402
from app.extract import Candidate  # noqa: E402


@pytest.fixture
def blank_png(tmp_path):
    path = tmp_path / "blank.png"
    Image.fromarray(np.full((2339, 1654, 3), 255, dtype=np.uint8)).save(path)
    return path


def _read(monkeypatch, **fields):
    """Pretend OCR read exactly these fields at high confidence from a blank page."""
    candidates = {
        name: Candidate(name, text, 0.97, [100, 100 + 120 * i, 600, 160 + 120 * i])
        for i, (name, text) in enumerate(fields.items())
    }
    monkeypatch.setattr(pipeline_module, "extract_candidates", lambda words: candidates)


def test_only_a_total_is_never_verified_without_a_check(blank_png, monkeypatch):
    _read(monkeypatch, total="Rs. 25,000.00")
    total = by_field(process_document(blank_png))["total"]
    assert total.status == FieldStatus.NEEDS_REVIEW
    assert total.final_value is None
    assert total.original_value == "Rs. 25,000.00"


def test_unparseable_amounts_are_never_verified(blank_png, monkeypatch):
    _read(monkeypatch, tax="Rs. 3,8l4.00", total="Rs. 25,OOO")
    fields = by_field(process_document(blank_png))
    for name in ("tax", "total"):
        assert fields[name].status == FieldStatus.NEEDS_REVIEW, name
        assert fields[name].final_value is None


def test_misplaced_comma_never_produces_a_green_amount(blank_png, monkeypatch):
    _read(monkeypatch, subtotal="Rs. 21,186,00", tax="Rs. 3,814.00", total="Rs. 25,000.00")
    fields = by_field(process_document(blank_png))
    assert fields["subtotal"].status == FieldStatus.NEEDS_REVIEW
    assert fields["subtotal"].original_value == "Rs. 21,186,00"
    assert all(f.final_value is None for f in fields.values() if f.field in ("subtotal", "tax", "total"))


def test_gst_rate_alone_never_verifies_subtotal_and_tax(blank_png, monkeypatch):
    _read(monkeypatch, subtotal="Rs. 21,186.00", tax="Rs. 3,814.00")  # a plausible 18%, no total
    fields = by_field(process_document(blank_png))
    assert fields["subtotal"].status == FieldStatus.NEEDS_REVIEW
    assert fields["tax"].status == FieldStatus.NEEDS_REVIEW


def test_fields_without_any_rule_may_still_be_verified_by_confidence(blank_png, monkeypatch):
    _read(monkeypatch, invoice_number="INV-2025-0042", customer_name="Acme Traders")
    fields = by_field(process_document(blank_png))
    assert fields["invoice_number"].status == FieldStatus.VERIFIED
    assert fields["customer_name"].status == FieldStatus.VERIFIED


def test_ocr_crash_is_reported_not_silent(blank_png, monkeypatch):
    def boom(image):
        raise RuntimeError("tesseract exploded")

    monkeypatch.setattr(pipeline_module, "ocr_words", boom)
    result = process_document(blank_png)
    assert all(f.status == FieldStatus.NEEDS_REVIEW for f in result.fields)
    assert any("OCR failed" in w and "tesseract exploded" in w for w in result.warnings)


def test_missing_tesseract_is_an_error_not_seven_empty_fields(blank_png, monkeypatch):
    import pytesseract

    def missing(image):
        raise pytesseract.TesseractNotFoundError()

    monkeypatch.setattr(pipeline_module, "ocr_words", missing)
    with pytest.raises(pipeline_module.OcrUnavailable):
        process_document(blank_png)


def test_a_non_ascii_gstin_from_vision_leaves_the_field_needs_review(tmp_path):
    from app.samples import render_sample

    path = tmp_path / "bad.png"
    path.write_bytes(render_sample("bad_gstin"))

    class Vision:
        def read_region(self, image, field):
            return "२७AAPFU0939F1ZV" if field == "gstin" else None

    result = process_document(path, vision=Vision())
    gstin = next(f for f in result.fields if f.field == "gstin")
    assert gstin.status.value == "needs_review"
    assert gstin.final_value is None
