from decimal import Decimal

import numpy as np
import pytest
from PIL import Image, ImageDraw

from app.config import OPTIONAL_FIELDS
from app.heal import HealLimits
from app.pipeline import FIELDS, UNREADABLE_WARNING, process_document, run_document
from app.recovery import NullVisionProvider
from app.confidence import ACCEPT_THRESHOLD
from app.schema import FieldStatus
from make_fixtures import make_invoice

S, T = Decimal("21186.44"), Decimal("3813.56")
# A record exists for every field whose label can be missing without harm only when the label was found.
PRESENT = [f for f in FIELDS if f not in OPTIONAL_FIELDS]
# The clean sample prints no discount or shipping line, so those two optional fields have no record.
ON_CLEAN_PAGE = [f for f in FIELDS if f not in ("discount", "shipping")]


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


def heal(path, vision=None):
    return run_document(path, vision=vision, limits=HealLimits())[0]


def test_clean_invoice_is_fully_verified_and_needs_no_vision(clean_png):
    vision = FakeVision()
    result = heal(clean_png, vision)
    assert [f.field for f in result.fields] == ON_CLEAN_PAGE
    for record in result.fields:
        assert record.status == FieldStatus.VERIFIED, record  # even the GSTIN: its check character confirms it
        assert record.source is not None and record.recovery_history == []
    assert vision.calls == 0
    assert result.warnings == [] and result.recovery_events == []


def test_blurred_total_with_vision_is_recovered_verified(blurred_png):
    result = heal(blurred_png, FakeVision())
    fields = by_field(result)
    total = fields["total"]
    assert total.status == FieldStatus.HEALED
    assert total.final_value == "25,000.00"
    assert total.original_value != "25,000.00"
    assert total.recovery_history[0].method == "ocr"
    assert total.recovery_history[-1].method == "vision_model"
    assert [a.attempt for a in total.recovery_history] == list(range(1, len(total.recovery_history) + 1))
    assert total.checks_passed and total.method == "vision_model"
    assert fields["subtotal"].status == FieldStatus.VERIFIED
    assert fields["tax"].status == FieldStatus.VERIFIED


def test_blurred_total_without_vision_is_calculated_never_read(blurred_png):
    initial = by_field(process_document(blurred_png))
    assert initial["total"].status == FieldStatus.NOT_RECOVERABLE and initial["total"].reason == "Awaiting healing"
    for name in ("subtotal", "tax"):  # the printed 18% confirms them although the total is unreadable
        assert initial[name].status == FieldStatus.VERIFIED
    fields = by_field(heal(blurred_png, NullVisionProvider()))
    total = fields["total"]
    assert total.status == FieldStatus.DERIVED and total.final_value == "25,000.00"
    assert total.evidence.kind == "formula" and total.method == "derive"
    methods = [a.method for a in total.recovery_history]
    assert methods[0] == "ocr" and methods[-1] == "derive" and "vision_model" in methods


def test_the_initial_read_never_fabricates(blurred_png):
    total = by_field(process_document(blurred_png))["total"]
    assert total.status == FieldStatus.NOT_RECOVERABLE and total.final_value is None


def test_misread_total_is_recovered_and_original_is_kept(tmp_path):
    path = tmp_path / "misread.png"
    make_invoice(path, subtotal=S, tax=T, total_text="Rs. 2,500.00")
    total = by_field(heal(path, FakeVision()))["total"]
    assert total.status == FieldStatus.HEALED
    assert total.original_value == "Rs. 2,500.00"
    assert total.final_value == "25,000.00"


def test_misread_total_without_vision_keeps_the_original_reading(tmp_path):
    path = tmp_path / "misread.png"
    make_invoice(path, subtotal=S, tax=T, total_text="Rs. 2,500.00")
    fields = by_field(heal(path))
    assert fields["total"].status == FieldStatus.NOT_RECOVERABLE
    assert fields["total"].original_value == "Rs. 2,500.00"
    assert fields["total"].final_value is None
    for name in ("subtotal", "tax"):  # nothing confirms them without a verified total
        assert fields[name].status == FieldStatus.NOT_RECOVERABLE
        assert fields[name].original_value and fields[name].final_value is None


def test_arithmetic_alone_never_becomes_final(tmp_path):
    path = tmp_path / "no_total.png"
    make_invoice(path, subtotal=S, tax=T, omit_total=True)
    fields = by_field(process_document(path))
    total = fields["total"]
    assert total.status == FieldStatus.NOT_RECOVERABLE  # the initial read never calculates
    assert total.final_value is None and total.original_value is None
    assert total.recovery_history == []


def test_vision_failure_still_finishes_without_a_read_value(blurred_png):
    result = heal(blurred_png, FakeVision(RuntimeError("provider down")))
    total = by_field(result)["total"]
    assert total.status == FieldStatus.DERIVED  # no reading came back; the verified amounts still give it
    assert any(a.method == "vision_model" and a.result is None for a in total.recovery_history)


def test_blank_page_all_not_recoverable_no_crash(tmp_path):
    path = tmp_path / "blank.png"
    Image.fromarray(np.full((2339, 1654, 3), 255, dtype=np.uint8)).save(path)
    result = process_document(path)
    # optional fields have no record without a label, and a page with no GST word is not expected to carry a GSTIN
    assert [f.field for f in result.fields] == [f for f in PRESENT if f != "gstin"]
    assert all(f.status == FieldStatus.NOT_RECOVERABLE for f in result.fields)
    assert all(f.reason == "Not found on the document" for f in result.fields)
    assert all(f.final_value is None and f.original_value is None for f in result.fields)


def test_a_two_page_pdf_is_read_in_full(clean_png, tmp_path):
    pdf = tmp_path / "two.pdf"
    first = Image.open(clean_png).convert("RGB")
    first.save(pdf, "PDF", resolution=200.0, save_all=True, append_images=[first.copy()])
    result = process_document(pdf)
    assert not any("Only page" in w for w in result.warnings)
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
    assert total.status == FieldStatus.NOT_RECOVERABLE
    assert total.final_value is None
    assert total.original_value == "Rs. 25,000.00"


def test_unparseable_amounts_are_never_verified(blank_png, monkeypatch):
    _read(monkeypatch, tax="Rs. 3,8l4.00", total="Rs. 25,OOO")
    fields = by_field(process_document(blank_png))
    for name in ("tax", "total"):
        assert fields[name].status == FieldStatus.NOT_RECOVERABLE, name
        assert fields[name].final_value is None


def test_misplaced_comma_never_produces_a_green_amount(blank_png, monkeypatch):
    _read(monkeypatch, subtotal="Rs. 21,186,00", tax="Rs. 3,814.00", total="Rs. 25,000.00")
    fields = by_field(process_document(blank_png))
    assert fields["subtotal"].status == FieldStatus.NOT_RECOVERABLE
    assert fields["subtotal"].original_value == "Rs. 21,186,00"
    assert all(f.final_value is None for f in fields.values() if f.field in ("subtotal", "tax", "total"))


def test_gst_rate_alone_never_verifies_subtotal_and_tax(blank_png, monkeypatch):
    _read(monkeypatch, subtotal="Rs. 21,186.00", tax="Rs. 3,814.00")  # a plausible 18%, no total
    fields = by_field(process_document(blank_png))
    assert fields["subtotal"].status == FieldStatus.NOT_RECOVERABLE
    assert fields["tax"].status == FieldStatus.NOT_RECOVERABLE


def test_fields_without_any_rule_may_still_be_verified_by_confidence(blank_png, monkeypatch):
    _read(monkeypatch, invoice_number="INV-2025-0042", customer_name="Acme Traders")
    fields = by_field(process_document(blank_png))
    assert fields["invoice_number"].status == FieldStatus.VERIFIED
    assert fields["customer_name"].status == FieldStatus.VERIFIED


def test_ocr_crash_is_reported_not_silent(blank_png, monkeypatch):
    def boom(image):
        raise RuntimeError("tesseract exploded reading /tmp/secret-upload.png")

    monkeypatch.setattr(pipeline_module, "ocr_page", boom)
    result = process_document(blank_png)
    assert all(f.status == FieldStatus.NOT_RECOVERABLE for f in result.fields)
    # said in a fixed sentence: the API returns warnings, and an OCR error can carry a temp path or stderr
    assert result.warnings == ["Text recognition failed on page 1, so nothing could be read from it."]


def test_missing_tesseract_is_an_error_not_seven_empty_fields(blank_png, monkeypatch):
    import pytesseract

    def missing(image):
        raise pytesseract.TesseractNotFoundError()

    monkeypatch.setattr(pipeline_module, "ocr_page", missing)
    with pytest.raises(pipeline_module.OcrUnavailable):
        process_document(blank_png)


def test_a_non_ascii_gstin_from_vision_leaves_the_field_not_recoverable(tmp_path):
    from app.samples import render_sample

    path = tmp_path / "bad.png"
    path.write_bytes(render_sample("bad_gstin"))

    class Vision:
        def read_region(self, image, field):
            return "२७AAPFU0939F1ZV" if field == "gstin" else None

    result = heal(path, Vision())
    gstin = next(f for f in result.fields if f.field == "gstin")
    assert gstin.status.value == "not_recoverable"
    assert gstin.final_value is None


# ----------------------------------------------------------------------------- field confidence
from datetime import date as _date

from app.confidence import level_for, score_signals
from app.pipeline import field_confidence
from app.schema import Attempt, FieldRecord


def _sig(conf, name):
    return next((s for s in conf.signals if s.name == name), None)


def test_every_read_field_has_a_reasoned_estimated_confidence(clean_png):
    result = process_document(clean_png, today=_date(2026, 1, 1))
    for record in result.fields:
        c = record.confidence
        assert c is not None, record.field
        assert c.estimated is True and c.method
        assert c.signals and _sig(c, "ocr") is not None
        assert 0.0 <= c.score <= 1.0
        assert c.level == level_for(c.score)
        if len(record.recovery_history) <= 1:
            assert _sig(c, "agreement") is None  # one reading is not agreement
    totals = by_field(result)["total"]
    assert _sig(totals.confidence, "rules").value == 1.0


def test_a_missing_field_has_no_fabricated_confidence(tmp_path):
    path = tmp_path / "m.png"
    make_invoice(path, subtotal=S, tax=T, omit_total=True)
    result = process_document(path)
    total = by_field(result)["total"]
    assert total.status == FieldStatus.NOT_RECOVERABLE and total.original_value is None
    assert total.confidence is None
    assert by_field(result)["date"].confidence is not None


def _rec(**kw):
    base = dict(field="total", original_value="Rs. 100.00", final_value=None,
                status=FieldStatus.NOT_RECOVERABLE, reason="Awaiting healing")
    base.update(kw)
    return FieldRecord(**base)


def test_confidence_follows_the_ocr_signal_not_a_constant():
    texts = {"total": "Rs. 100.00"}
    low = field_confidence(_rec(), 0.30, texts, _date(2026, 1, 1))
    high = field_confidence(_rec(), 0.95, texts, _date(2026, 1, 1))
    assert high.score > low.score
    assert low.level == "low" and high.level != "high"  # no rule confirmed it: never "high"
    assert _sig(low, "rules").value == 0.0 and "could not be evaluated" in _sig(low, "rules").note


def test_a_field_no_rule_covers_has_no_rules_signal():
    c = field_confidence(_rec(field="customer_name", original_value="Acme"), 0.95, {}, _date(2026, 1, 1))
    assert _sig(c, "rules") is None and c.level == "high"


def test_failed_rule_lowers_confidence_and_passed_rule_raises_it():
    base = {"subtotal": "Rs. 100.00", "tax": "Rs. 18.00"}
    ok = field_confidence(_rec(), 0.9, {**base, "total": "Rs. 118.00"}, _date(2026, 1, 1))
    bad = field_confidence(_rec(), 0.9, {**base, "total": "Rs. 999.00"}, _date(2026, 1, 1))
    assert _sig(ok, "rules").value == 1.0 and _sig(bad, "rules").value == 0.0
    assert ok.score > bad.score


def test_agreement_only_with_more_than_one_reading():
    history = [
        Attempt(attempt=1, method="ocr", result="Rs. 100.00", confidence=0.4),
        Attempt(attempt=2, method="enhance_reocr", result="Rs. 100.00", confidence=0.7),
        Attempt(attempt=3, method="alt_ocr", result="Rs. 1O0.00", confidence=0.5),
    ]
    c = field_confidence(_rec(recovery_history=history), 0.4, {"total": "Rs. 100.00"}, _date(2026, 1, 1))
    assert _sig(c, "agreement").value == pytest.approx(2 / 3)
    # the OCR signal is the best-matching latest attempt for the reading, not the first read
    assert _sig(c, "ocr").value == pytest.approx(0.7)


def test_vision_reading_has_no_ocr_confidence_and_is_not_scored_high():
    history = [
        Attempt(attempt=1, method="ocr", result="Rs. 1?0.00", confidence=0.4),
        Attempt(attempt=2, method="vision_model", result="Rs. 118.00", confidence=None),
    ]
    rec = _rec(original_value="Rs. 1?0.00", final_value="Rs. 118.00", recovery_history=history,
               status=FieldStatus.HEALED, method="vision_model", checks_passed=["totals ok"])
    texts = {"subtotal": "Rs. 100.00", "tax": "Rs. 18.00", "total": "Rs. 118.00"}
    c = field_confidence(rec, 0.4, texts, _date(2026, 1, 1))
    assert _sig(c, "ocr").value is None and "vision" in _sig(c, "ocr").note
    assert c.level != "high"


def test_score_signals_renormalises_over_existing_signals():
    assert score_signals(0.9, None, None) == pytest.approx(0.9)
    assert score_signals(1.0, 1.0, 1.0) == pytest.approx(1.0)
    # a missing OCR term (a vision reading) is left out like any other missing signal, not counted as 0: the old
    # 0.3 / 0.8 scored a correct, rule-confirmed vision reading LOW (live run: 0.3667). field_confidence always adds
    # an agreement term for such a reading, so it cannot reach this score alone.
    assert score_signals(None, 1.0, 0.0) == pytest.approx(0.6)
    assert score_signals(None, 1.0, 1.0) == pytest.approx(1.0)


def _vision_healed_total(*extra):
    history = [Attempt(attempt=1, method="ocr", result=None, confidence=None),
               Attempt(attempt=2, method="enhance_reocr", result="Rs. 1?8.00", confidence=0.3), *extra,
               Attempt(attempt=3 + len(extra), method="vision_model", result="Rs. 118.00", confidence=None)]
    rec = _rec(original_value=None, final_value="Rs. 118.00", recovery_history=history,
               status=FieldStatus.HEALED, method="vision_model", checks_passed=["totals: ok"])
    texts = {"subtotal": "Rs. 100.00", "tax": "Rs. 18.00", "total": "Rs. 118.00"}
    return field_confidence(rec, None, texts, _date(2026, 1, 1))


def test_a_lone_vision_reading_confirmed_by_a_rule_is_medium_not_low_and_not_high():
    c = _vision_healed_total()
    assert c.level == "medium" and c.score == pytest.approx(0.6)
    assert _sig(c, "ocr").value is None and "left out" in _sig(c, "ocr").note
    assert _sig(c, "rules").value == 1.0
    assert _sig(c, "agreement").value == 0.0 and "uncorroborated" in _sig(c, "agreement").note


def test_a_vision_reading_an_ocr_re_read_corroborates_is_high():
    c = _vision_healed_total(Attempt(attempt=3, method="alt_ocr", result="Rs. 118.00", confidence=0.9))
    assert c.level == "high"
    assert _sig(c, "ocr").value == pytest.approx(0.9)
    assert _sig(c, "agreement").value > 0 and "vision_model" in _sig(c, "agreement").note


# --- Task 3: discount, shipping, inclusive prices, tax rate, receipt ---

from app.samples import SAMPLE_TRUTH, make_receipt, render_invoice  # noqa: E402


def _png(tmp_path, name="x.png", **kwargs):
    image, truth = render_invoice(**kwargs)
    path = tmp_path / name
    image.save(path)
    return path, truth


def test_discount_and_shipping_are_extracted_and_verified_by_the_totals_check(tmp_path):
    path, truth = _png(tmp_path, subtotal=Decimal("1000"), tax=Decimal("162"), discount=Decimal("100"), shipping=Decimal("50"))
    result = process_document(path)
    got = by_field(result)
    for field in ("discount", "shipping", "subtotal", "tax", "total"):
        assert got[field].final_value == truth[field] == got[field].original_value, field
        assert got[field].status == FieldStatus.VERIFIED, field
        assert any("discount" in c for c in got[field].checks_passed), field  # the totals note names the discount
    assert truth["total"] == "Rs. 1,112.00"
    assert result.tax_inclusive is False


def test_a_wrong_total_with_a_discount_is_not_accepted(tmp_path):
    path, _ = _png(tmp_path, subtotal=Decimal("1000"), tax=Decimal("162"), discount=Decimal("100"), total_text="Rs. 1,180.00")
    got = by_field(process_document(path))
    assert got["total"].status == FieldStatus.NOT_RECOVERABLE and got["total"].final_value is None
    assert got["discount"].status == FieldStatus.NOT_RECOVERABLE


def test_a_page_without_discount_or_shipping_has_no_record_for_them(clean_png):
    got = by_field(process_document(clean_png))
    assert "discount" not in got and "shipping" not in got and "vendor_email" in got


def test_inclusive_prices_are_detected_and_the_tax_is_not_added_twice(tmp_path):
    path, truth = _png(tmp_path, subtotal=Decimal("1180"), tax=Decimal("180"), inclusive=True)
    result = process_document(path)
    got = by_field(result)
    assert result.tax_inclusive is True and truth["total"] == "Rs. 1,180.00"
    assert got["subtotal"].status == got["total"].status == FieldStatus.VERIFIED
    assert next(r for r in result.rule_results if r.name == "totals").passed is True
    # the totals check does not read the tax here; the printed 18% inside the total confirms it instead
    assert got["tax"].status == FieldStatus.VERIFIED and got["tax"].original_value == truth["tax"]
    assert any(c.startswith("rate_consistency") for c in got["tax"].checks_passed)


def test_tax_rate_is_verified_by_its_format_check(clean_png):
    rate = by_field(process_document(clean_png))["tax_rate"]
    assert rate.status == FieldStatus.VERIFIED and rate.final_value == "18%"
    assert rate.checks_passed == ["tax_rate: 18% is a standard GST slab"]


def test_an_odd_tax_rate_is_not_verified(tmp_path):
    path = tmp_path / "odd.png"
    image, _ = render_invoice(subtotal=S, tax=T)
    from PIL import ImageDraw
    from app.samples import LABEL_X, VALUE_X, _font

    draw = ImageDraw.Draw(image)
    draw.rectangle((VALUE_X - 10, 1290, 1560, 1370), fill="white")
    draw.text((VALUE_X, 1300), "17%", fill="black", font=_font(44))
    image.save(path)
    rate = by_field(process_document(path))["tax_rate"]
    assert rate.status == FieldStatus.NOT_RECOVERABLE and rate.original_value == "17%" and rate.final_value is None


def test_receipt_reads_vendor_rate_and_total_without_inventing_the_rest(tmp_path):
    path = tmp_path / "receipt.png"
    path.write_bytes(make_receipt())
    got = by_field(process_document(path))
    truth = SAMPLE_TRUTH["receipt"]
    for field in ("vendor_name", "vendor_address", "vendor_phone", "date", "tax_rate", "tax", "total"):
        assert got[field].status == FieldStatus.VERIFIED and got[field].final_value == truth[field], field
    assert got["total"].original_value == truth["total"] and got["tax"].original_value == truth["tax"]
    for field in ("invoice_number", "gstin", "customer_name", "subtotal"):
        assert got[field].status == FieldStatus.NOT_RECOVERABLE and got[field].original_value is None, field
    # no subtotal on a receipt, so the totals check cannot run: the printed rate links tax and total instead
    assert got["total"].status == got["tax"].status == FieldStatus.VERIFIED


# --- a page VERIX cannot read says why, instead of showing only empty fields ------------------------------------------
def test_a_page_with_no_invoice_details_explains_what_verix_can_read(tmp_path):
    path = tmp_path / "scribble.png"
    image = Image.new("RGB", (900, 900), "white")
    draw = ImageDraw.Draw(image)
    for i in range(12):  # scrawl: no printed text at all
        draw.line([(60 + 7 * i, 80 + 60 * i), (400, 40 + 70 * i), (820 - 9 * i, 110 + 55 * i)], fill="black", width=4)
    image.save(path)
    assert UNREADABLE_WARNING in process_document(path).warnings


def test_a_readable_invoice_carries_no_such_warning(clean_png):
    assert UNREADABLE_WARNING not in process_document(clean_png).warnings
