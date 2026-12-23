"""The 'wave' layout family: a small (791x1024) GST invoice with white-on-blue bars and a rupee sign Tesseract misreads."""

import io

import cv2
import numpy as np
import pytest
from PIL import Image

from app.layout_wave import SIZE, TRUTH, render_wave_invoice
from app.ocr import ocr_page


def _page(scale: int = 1) -> np.ndarray:
    png, _ = render_wave_invoice(scale)
    return cv2.cvtColor(np.array(Image.open(io.BytesIO(png)).convert("RGB")), cv2.COLOR_RGB2BGR)


def test_replica_matches_the_measured_size():
    assert _page().shape[1::-1] == SIZE


def test_ocr_page_maps_words_back_to_page_space():
    image = _page()
    words = ocr_page(image)
    height, width = image.shape[:2]
    assert words
    assert all(0 <= w.bbox[0] < w.bbox[2] <= width + 2 and 0 <= w.bbox[1] < w.bbox[3] <= height + 2 for w in words)


@pytest.mark.parametrize("needle", ["INV-000125", "12-May-2021", "Zetran", "Rakesh"])
def test_small_page_reads_the_header_and_names(needle):
    text = " ".join(w.text for w in ocr_page(_page()))
    assert needle in text


def test_small_page_reads_the_amounts():
    text = " ".join(w.text for w in ocr_page(_page()))
    for amount in ("32,250.4", "500.00", "5,270.4"):
        assert amount in text, amount


# --- label rules (synthetic words, so these do not depend on Tesseract) -----------------------------------------------
from app.extract import extract_candidates  # noqa: E402
from app.loader import LoadedPage  # noqa: E402
from app.ocr import Word  # noqa: E402


def _line(y: int, *cells: str, x: int = 10, h: int = 12) -> list[Word]:
    out, cursor = [], x
    for text in cells:
        out.append(Word(text, 0.9, (cursor, y, cursor + 8 * len(text), y + h)))
        cursor += 8 * len(text) + 8
    return out


def _words(*lines: list[Word]) -> list[Word]:
    return [w for line in lines for w in line]


def test_a_colon_on_its_own_is_not_part_of_the_value():
    found = extract_candidates(_words(_line(10, "Date", ":", "12-May-2021")))
    assert found["date"].text == "12-May-2021"


def test_a_misread_rupee_sign_does_not_stop_the_total():
    found = extract_candidates(_words(_line(10, "Total", "Amount", ":", "%", "32,250.4")))
    assert found["total"].text.replace("%", "").strip(" :") == "32,250.4"


def test_the_table_totals_row_is_not_the_total():
    rows = _words(
        _line(10, "Total", "2", "29,280", "2,800", "5,270.4", "31,750.4"),
        _line(60, "Total", "Amount", ":", "32,250.4"),
    )
    assert extract_candidates(rows)["total"].text == "32,250.4"


def test_a_block_title_is_not_the_shipping_amount():
    rows = _words(_line(10, "Shipping", "to", "Additional", "Details"), _line(60, "Shipping", "Details", ":", "500.00"))
    assert extract_candidates(rows)["shipping"].text == "500.00"


def test_gstin_is_the_first_one_not_every_one_on_the_line():
    found = extract_candidates(_words(_line(10, "GSTIN:", "29ABCDE1234F1Z5", "GSTIN:", "29ABCDE1234F1Z5")))
    assert found["gstin"].text == "29ABCDE1234F1Z5"


def test_an_unlabelled_invoice_number_in_the_header_is_read():
    rows = _words(_line(10, "INV-000125"), _line(40, "Date", ":", "12-May-2021"), _line(70, "Zetran", "Corporation"))
    found = extract_candidates(rows)
    assert found["invoice_number"].text == "INV-000125"
    assert found["vendor_name"].text == "Zetran Corporation"


def test_a_logo_word_and_a_gstin_line_are_not_an_address():
    rows = _words(_line(10, "Zetran", "Corporation"), _line(30, "zetran"), _line(50, "GSTIN:", "123456789321456"))
    assert "vendor_address" not in extract_candidates(rows)


def test_a_street_address_is_still_an_address():
    rows = _words(_line(10, "Acme", "Traders"), _line(30, "12", "Main", "Road,", "Pune"), _line(50, "GSTIN:", "29ABCDE1234F1Z5"))
    assert extract_candidates(rows)["vendor_address"].text == "12 Main Road, Pune"


def test_the_totals_row_fills_the_columns_that_have_no_label():
    def at(text: str, x: int, y: int) -> Word:
        return Word(text, 0.9, (x, y, x + 8 * len(text), y + 12))

    rows = [
        at("Item", 10, 10), at("Description", 50, 10), at("Rate", 300, 10), at("Discount", 400, 10), at("Tax", 520, 10),
        at("Amount", 600, 10),
        at("Total", 10, 60), at("2", 200, 60), at("29,280", 295, 60), at("2,800", 410, 60), at("5,270.4", 515, 60),
        at("31,750.4", 600, 60),
    ]
    found = extract_candidates(rows)
    assert [found[k].text for k in ("subtotal", "discount", "tax")] == ["29,280", "2,800", "5,270.4"]


# --- the whole pipeline on the replica (no vision, no history) ---------------------------------------------------------
import datetime  # noqa: E402

from app.heal import HealLimits  # noqa: E402
from app.pipeline import run_document  # noqa: E402


@pytest.fixture(scope="module", params=[1, 2], ids=["native", "2x"])
def wave_result(request, tmp_path_factory):
    png, _ = render_wave_invoice(request.param)
    path = tmp_path_factory.mktemp("wave") / "wave.png"
    path.write_bytes(png)
    result, _ = run_document(path, vision=None, history=[], limits=HealLimits(), today=datetime.date(2026, 6, 30))
    return {r.field: r for r in result.fields}


def _num(text: str) -> str:
    return "".join(c for c in text if c.isdigit() or c == ".").rstrip(".")


@pytest.mark.parametrize("field", ["invoice_number", "date", "vendor_name", "subtotal", "discount", "shipping", "tax", "total"])
def test_wave_fields_are_read_and_verified(wave_result, field):
    record = wave_result[field]
    assert record.status.value == "verified", (field, record.reason)
    truth = TRUTH[field]
    assert (_num(record.final_value) == _num(truth)) if field in ("subtotal", "discount", "shipping", "tax", "total") \
        else record.final_value == truth


@pytest.mark.parametrize("field", ["subtotal", "discount", "shipping", "tax", "total"])
def test_a_correct_wave_amount_is_never_shown_as_low_confidence(wave_result, field):
    assert wave_result[field].confidence.level in ("medium", "high")


def test_the_wave_page_prints_no_vendor_address_so_none_is_invented(wave_result):
    assert "vendor_address" not in wave_result


def test_an_all_digit_gstin_is_never_accepted_as_valid(wave_result):
    record = wave_result["gstin"]
    assert record.status.value == "not_recoverable" and record.final_value is None


# --- a soft (blurred / re-compressed) copy of the page: fields the first read misses are found by enhanced passes ----------
from app.layout_wave import WAVE_CORPUS  # noqa: E402


@pytest.fixture(scope="module", params=["wave_blur", "wave_soft"])
def soft_result(request, tmp_path_factory):
    name, scale, degrade = next(c for c in WAVE_CORPUS if c[0] == request.param)
    png, _ = render_wave_invoice(scale, degrade)
    path = tmp_path_factory.mktemp("soft") / f"{name}.png"
    path.write_bytes(png)
    result, _ = run_document(path, vision=None, history=[], limits=HealLimits(), today=datetime.date(2026, 6, 30))
    return {r.field: r for r in result.fields}


@pytest.mark.parametrize("field", ["invoice_number", "date"])
def test_a_soft_page_still_gives_the_invoice_number_and_date_exactly(soft_result, field):
    record = soft_result[field]
    assert record.status.value == "verified" and record.final_value == TRUTH[field], (field, record.reason)


@pytest.mark.parametrize("field", ["subtotal", "total"])
def test_a_soft_page_still_reads_the_amounts_exactly_even_when_nothing_can_confirm_them(soft_result, field):
    # the decimal point of the tax and shipping cells is lost in the blur, so the sum cannot confirm these two: the
    # field stays unverified (never stored), but its reading is right and is shown with its region
    record = soft_result[field]
    assert record.original_value is not None and _num(record.original_value) == _num(TRUTH[field])
    assert record.source is not None


def test_a_soft_page_never_gives_a_wrong_value(soft_result):
    for field, record in soft_result.items():
        if record.final_value is not None and field in TRUTH:
            same = _num(record.final_value) == _num(TRUTH[field]) if field in ("subtotal", "discount", "shipping", "tax", "total") \
                else record.final_value == TRUTH[field]
            assert same, (field, record.final_value)


def _date_words(conf: float) -> list[Word]:
    return [Word("Date", 0.9, (10, 10, 50, 22)), Word(":", 0.9, (54, 10, 58, 22)), Word("12-May-2022", conf, (64, 10, 150, 22))]


@pytest.mark.parametrize("conf, added", [(0.16, False), (0.9, True)])
def test_an_enhanced_pass_adds_a_date_only_when_ocr_is_sure_of_it(monkeypatch, conf, added):
    from app import pipeline

    monkeypatch.setattr(pipeline, "ocr_page_enhanced", lambda image, index: _date_words(conf))
    candidates: dict = {}
    pipeline._fill_missing(LoadedPage(np.zeros((50, 50, 3), np.uint8), 1), [Word("x", 0.9, (0, 0, 5, 5))], candidates)
    assert ("date" in candidates) is added


def test_an_enhanced_pass_never_replaces_a_reading_the_first_read_found(monkeypatch):
    from app import pipeline

    monkeypatch.setattr(pipeline, "ocr_page_enhanced", lambda image, index: _date_words(0.99))
    first = extract_candidates(_words(_line(10, "Date", ":", "12-May-2021")))
    candidates = dict(first)
    pipeline._fill_missing(LoadedPage(np.zeros((50, 50, 3), np.uint8), 1), [Word("x", 0.9, (0, 0, 5, 5))], candidates)
    assert candidates["date"] == first["date"]


class _ScriptedVision:
    """A vision model that reads the total correctly (it sees the rupee sign Tesseract cannot)."""

    def read_region(self, image, field):
        return {"total": "₹ 32,250.4"}.get(field)


def _run_soft(tmp_path, vision):
    name, scale, degrade = next(c for c in WAVE_CORPUS if c[0] == "wave_blur")
    path = tmp_path / "blur.png"
    path.write_bytes(render_wave_invoice(scale, degrade)[0])
    result, _ = run_document(path, vision=vision, history=[], limits=HealLimits(), today=datetime.date(2026, 6, 30))
    return {r.field: r for r in result.fields}


def test_on_a_soft_page_the_total_heals_when_the_vision_model_agrees_with_ocr(tmp_path):
    total = _run_soft(tmp_path, _ScriptedVision())["total"]
    assert total.status.value == "healed" and _num(total.final_value) == "32250.4"


def test_without_a_vision_model_the_same_total_stays_unverified(tmp_path):
    total = _run_soft(tmp_path, None)["total"]
    assert total.status.value == "not_recoverable" and total.final_value is None


# --- the replica's GSTIN is a placeholder that no check can accept; a real one on the same layout must get through ----
def test_a_valid_gstin_on_this_layout_is_verified(monkeypatch, tmp_path):
    from datetime import date

    from app import layout_wave
    from app.pipeline import run_document
    from app.rules import gstin_check_char

    real = "27ABCDE1234F1Z" + gstin_check_char("27ABCDE1234F1Z")
    monkeypatch.setitem(layout_wave.TRUTH, "gstin", real)
    path = tmp_path / "page.png"
    render_wave_invoice.cache_clear()
    path.write_bytes(render_wave_invoice()[0])
    render_wave_invoice.cache_clear()  # or the substituted number stays cached for the other tests
    result, _ = run_document(path, vision=None, history=[], today=date(2026, 6, 30))
    record = next(f for f in result.fields if f.field == "gstin")
    assert (record.status.value, record.final_value) == ("verified", real)


def test_the_unreadable_rate_is_calculated_and_labelled_as_calculated(tmp_path):
    from datetime import date

    from app.pipeline import run_document

    path = tmp_path / "page.png"
    path.write_bytes(render_wave_invoice()[0])
    result, _ = run_document(path, vision=None, history=[], today=date(2026, 6, 30))
    record = next(f for f in result.fields if f.field == "tax_rate")
    assert (record.status.value, record.final_value) == ("derived", "18%")
    assert record.evidence.formula == "tax_rate = tax / subtotal * 100"
