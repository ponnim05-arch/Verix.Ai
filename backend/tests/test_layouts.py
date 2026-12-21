"""The US-style invoice layout family (app.layout_samples): label dictionary, column blocks, currencies, printed
rates, and the corpus run through the real pipeline with no wrong value."""

from datetime import date
from decimal import Decimal

import pytest

from app.extract import extract_candidates
from app.heal import judge
from app.money import parse_amount
from app.ocr import Word
from app.rules import check_gst_rate, run_rule


def line(y: int, *texts: tuple[str, int], conf: float = 0.95, h: int = 30) -> list[Word]:
    """Words of one printed line: (text, x) pairs, each word 20 px per character wide."""
    return [Word(t, conf, (x, y, x + 20 * len(t), y + h)) for t, x in texts]


TODAY = date(2026, 6, 30)


# --- iteration 1: amounts ------------------------------------------------------------------------------------------

@pytest.mark.parametrize("text, expected", [
    ("$154.06", "154.06"), ("€174.00", "174.00"), ("£174.00", "174.00"), ("₹171.10", "171.10"),
    ("Rs. 171.10", "171.10"), ("$15,406.25", "15406.25"), ("USD 154.06", "154.06"), ("$ 154.06", "154.06"),
])
def test_currency_symbols_parse(text, expected):
    assert parse_amount(text) == Decimal(expected)


@pytest.mark.parametrize("label", ["Sales Tax", "Tax", "VAT", "GST", "IGST"])
def test_tax_line_with_the_rate_inside_the_label(label):
    words = line(1170, *[(w, 700 + 120 * i) for i, w in enumerate(label.split())], ("6.25%", 950), ("9.06", 1400))
    found = extract_candidates(words)
    assert found["tax_rate"].text == "6.25%"
    assert found["tax"].text == "9.06"


@pytest.mark.parametrize("label", ["TOTAL", "Total Due", "Amount Due", "Balance Due", "Grand Total"])
def test_total_labels(label):
    words = line(1100, ("Subtotal", 700), ("145.00", 1400)) + line(
        1240, *[(w, 700 + 140 * i) for i, w in enumerate(label.split())], ("$154.06", 1400))
    found = extract_candidates(words)
    assert found["total"].text == "$154.06"
    assert found["subtotal"].text == "145.00"


def test_due_date_is_not_a_total():
    words = line(500, ("DUE", 1000), ("DATE", 1080), ("26/02/2019", 1400))
    assert "total" not in extract_candidates(words)


def test_printed_non_gst_rate_is_not_blocked_by_the_gst_hint():
    texts = {"subtotal": "145.00", "tax": "9.06", "total": "$154.06", "tax_rate": "6.25%"}
    assert run_rule("gst_rate", texts, TODAY).passed is True
    assert run_rule("totals", texts, TODAY).passed is True
    for field in ("subtotal", "tax", "total"):
        assert judge(field, texts[field], texts, TODAY, rate=None)[0] == "passed", field


def test_gst_hint_still_fails_a_rate_that_is_neither_a_slab_nor_printed():
    assert check_gst_rate(Decimal("145.00"), Decimal("9.06")).passed is False
    assert run_rule("gst_rate", {"subtotal": "145.00", "tax": "9.06", "tax_rate": "18%"}, TODAY).passed is False


def test_non_slab_rate_verifies_only_when_the_amounts_confirm_it():
    texts = {"subtotal": "145.00", "tax": "9.06", "total": "$154.06"}
    assert judge("tax_rate", "6.25%", texts, TODAY)[0] == "passed"
    assert judge("tax_rate", "6.26%", texts, TODAY)[0] != "passed"  # a misread rate: the amounts say otherwise
    assert judge("tax_rate", "6.25%", {}, TODAY)[0] != "passed"  # nothing to confirm it
    assert judge("tax_rate", "18%", {}, TODAY)[0] == "passed"  # a GST slab passes on its format, as before


def test_tax_id_and_tax_invoice_lines_are_not_the_tax():
    words = line(100, ("Tax", 100), ("Invoice", 200), ("No", 400), ("INV-7", 500)) + line(
        200, ("VAT", 100), ("No", 200), ("GB123456", 400))
    found = extract_candidates(words)
    assert "tax" not in found
    assert found["invoice_number"].text == "INV-7"


# --- iteration 2: labels in column blocks ----------------------------------------------------------------------------

US_HEADER = (
    line(484, ("BILL", 122), ("TO", 195), ("SHIP", 580), ("TO", 660), ("INVOICE", 1019), ("#", 1154), ("US-001", 1438))
    + line(537, ("John", 119), ("Smith", 189), ("John", 577), ("Smith", 647), ("INVOICE", 1019), ("DATE", 1154),
           ("11/02/2019", 1381))
    + line(578, ("2", 122), ("Court", 147), ("Square", 231), ("3787", 580), ("Pineview", 658), ("Drive", 786))
)


def test_customer_is_the_line_under_bill_to_in_its_own_column():
    found = extract_candidates(US_HEADER)
    assert found["customer_name"].text == "John Smith"
    assert found["customer_name"].bbox[0] < 300  # the BILL TO column, not the SHIP TO one


def test_customer_on_the_same_line_as_bill_to():
    found = extract_candidates(line(300, ("Bill", 100), ("To:", 190), ("Acme", 300), ("Traders", 400)))
    assert found["customer_name"].text == "Acme Traders"


def test_invoice_hash_label():
    assert extract_candidates(US_HEADER)["invoice_number"].text == "US-001"
    assert extract_candidates(US_HEADER)["date"].text == "11/02/2019"


@pytest.mark.parametrize("label", ["Invoice No", "Invoice #", "Inv. No.", "Invoice Number", "INVOICE#", "Inv #"])
def test_invoice_number_labels(label):
    words = line(400, *[(w, 1000 + 160 * i) for i, w in enumerate(label.split())], ("US-001", 1400))
    assert extract_candidates(words)["invoice_number"].text == "US-001"


def test_po_number_is_not_the_invoice_number():
    words = line(400, ("P.O.#", 1000), ("2312/2019", 1400))
    assert "invoice_number" not in extract_candidates(words)


# --- iteration 3: a photographed (slightly rotated) page ------------------------------------------------------------

def _rotated(words: list[Word], slope: float) -> list[Word]:
    """The words of a page turned so that the right side rises by `slope` px per px (2 degrees is about 0.035)."""
    out = []
    for w in words:
        dy = int(slope * w.bbox[0])
        out.append(Word(w.text, w.conf, (w.bbox[0], w.bbox[1] - dy, w.bbox[2], w.bbox[3] - dy)))
    return out


@pytest.mark.parametrize("slope", [0.035, -0.035])
def test_rows_of_a_rotated_page_stay_apart(slope):
    found = extract_candidates(_rotated(US_HEADER, slope))
    assert found["invoice_number"].text == "US-001"
    assert found["date"].text == "11/02/2019"
    assert found["customer_name"].text == "John Smith"


# --- iteration 4: dates ---------------------------------------------------------------------------------------------

from app.rules import check_date, parse_date  # noqa: E402


@pytest.mark.parametrize("text, expected", [
    ("11/02/2019", date(2019, 2, 11)),  # dd/mm first, as before
    ("02/26/2019", date(2019, 2, 26)),  # mm/dd only when dd/mm is impossible
    ("12 Mar 2019", date(2019, 3, 12)), ("12 March 2019", date(2019, 3, 12)), ("Mar 12, 2019", date(2019, 3, 12)),
    ("12-Mar-2019", date(2019, 3, 12)),
])
def test_date_formats(text, expected):
    assert parse_date(text) == expected
    assert check_date(text, TODAY).passed is True


def test_an_ambiguous_day_month_order_says_so():
    assert "ambiguous" in check_date("11/02/2019", TODAY).detail
    assert "ambiguous" not in check_date("26/02/2019", TODAY).detail


@pytest.mark.parametrize("text", ["1102/2019", "13/13/2019", "12 Foo 2019", "2312/2019"])
def test_a_date_without_its_separators_is_not_a_date(text):
    assert parse_date(text) is None and check_date(text, TODAY).passed is False


def test_the_enlarged_re_read_of_a_small_date_keeps_its_slashes():
    import cv2
    import numpy as np
    from PIL import Image

    from app.layout_samples import BASE, _page
    from app.ocr import ocr_words
    from app.recovery import read_step

    page = _page(BASE)
    small = page.resize((560, round(page.height * 560 / page.width)), Image.Resampling.LANCZOS)
    image = cv2.cvtColor(np.array(small), cv2.COLOR_RGB2BGR)
    found = extract_candidates(ocr_words(image))["date"]
    assert found.text != "11/02/2019"  # the first read loses the slashes at this size
    assert read_step("alt_ocr", image, "date", found.bbox, None)[0] == "11/02/2019"


# --- iteration 5: the vendor name under a big title and a round logo -------------------------------------------------

VENDOR_BLOCK = (
    line(300, ("East", 122), ("Repair", 200), ("Inc.", 312), conf=0.95, h=26)
    + line(351, ("1912", 123), ("Harvest", 200), ("Lane", 314), h=20)
    + line(391, ("New", 123), ("York,", 187), ("NY", 264), ("12210", 309), h=20)
)


def test_a_logo_mark_on_the_vendor_line_is_not_part_of_the_name():
    # the owner's page at 2x: OCR read the bottom of the round logo as '(c)' at the far right of the vendor line
    found = extract_candidates(VENDOR_BLOCK + line(298, ("©", 1430), h=28, conf=0.6))
    assert found["vendor_name"].text == "East Repair Inc."
    assert found["vendor_address"].text == "1912 Harvest Lane, New York, NY 12210"


@pytest.mark.parametrize("noise", ["S", ":", "©", "|"])
def test_a_misread_title_or_logo_line_above_the_vendor_is_skipped(noise):
    # the owner's run: the condensed 'INVOICE' title / the logo read as one glyph ('S') became the vendor name
    found = extract_candidates(line(120, (noise, 130), h=120, conf=0.5) + VENDOR_BLOCK)
    assert found["vendor_name"].text == "East Repair Inc."


def test_bill_to_and_ship_to_are_never_the_vendor():
    found = extract_candidates(US_HEADER)
    assert "vendor_name" not in found


def test_an_unreadable_vendor_line_still_never_promotes_the_address():
    found = extract_candidates(line(300, ("S", 122), h=26, conf=0.4) + VENDOR_BLOCK[3:])
    assert "vendor_name" not in found and "vendor_address" not in found


# --- iteration 6: a field the layout does not print ----------------------------------------------------------------

def test_a_page_without_gst_has_no_gstin_record_and_can_be_complete(tmp_path):
    from app.layout_samples import BASE, png_of
    from app.pipeline import run_document

    path = tmp_path / "us.png"
    path.write_bytes(png_of(BASE))
    result, _ = run_document(path, today=TODAY)
    assert "gstin" not in {f.field for f in result.fields}
    gstin = next(v for v in result.validations if v.rule == "gstin")
    assert gstin.status == "not_applicable"
    assert result.outcome == "complete"


def test_a_gst_page_without_a_readable_gstin_still_records_it(tmp_path):
    from app.pipeline import process_document
    from app.samples import make_variant

    png, _ = make_variant("clean", omit=("gstin",))
    path = tmp_path / "in.png"
    path.write_bytes(png)
    gstin = next(f for f in process_document(path, today=TODAY).fields if f.field == "gstin")
    assert gstin.status == "not_recoverable"


def test_a_bill_to_line_read_as_one_word_ends_the_vendor_address():
    # the owner's page at 2x: 'BILL TO' read as 'BILLTO', with the INVOICE # block far to its right
    found = extract_candidates(VENDOR_BLOCK + line(440, ("BILLTO", 122), ("INVOICE", 1019), ("#", 1154), ("US-001", 1438))
                               + line(490, ("John", 119), ("Smith", 189)))
    assert found["vendor_address"].text == "1912 Harvest Lane, New York, NY 12210"
    assert found["customer_name"].text == "John Smith"


# --- the corpus through the real pipeline (no vision, no network): run once per module ------------------------------

import importlib.util  # noqa: E402
import sys  # noqa: E402
from pathlib import Path  # noqa: E402

from app.layout_samples import CORPUS  # noqa: E402

_SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "evaluate_layouts.py"
_spec = importlib.util.spec_from_file_location("verix_evaluate_layouts", _SCRIPT)
evl = importlib.util.module_from_spec(_spec)
sys.modules["verix_evaluate_layouts"] = evl
_spec.loader.exec_module(evl)


@pytest.fixture(scope="module")
def corpus_run():
    runs = evl.run({v.name for v in CORPUS}, None)  # the US-style corpus only; the wave pages have their own tests
    return {name: (result, truth) for name, result, truth in runs}, evl.report(runs)[1]


@pytest.mark.parametrize("name", [v.name for v in CORPUS])
def test_no_wrong_value_on_the_corpus(corpus_run, name):
    result, truth = corpus_run[0][name]
    for record in result.fields:
        if record.final_value is None:
            continue
        assert record.field in truth, f"{record.field}: a value for a field the page does not print"
        assert evl.same_value(record.field, record.final_value, truth[record.field]), (
            record.field, record.status.value, record.final_value, truth[record.field])
    assert "gstin" not in {r.field for r in result.fields} or "GST" in name.upper()


def test_corpus_targets(corpus_run):
    overall = corpus_run[1]["overall"]
    assert overall["wrong"] == 0 and overall["wrong_verified"] == 0 and overall["wrong_fill"] == 0
    assert overall["correct"] / overall["present"] >= 0.95
    assert overall["correct_high"] / overall["correct_with_conf"] >= 0.90


def test_the_owner_invoice_is_complete_and_correct(corpus_run):
    result, truth = corpus_run[0]["us_invoice"]
    assert result.outcome == "complete"
    assert {r.field: r.final_value for r in result.fields} == {**truth, "total": "$154.06"}
    assert all(r.confidence.level == "high" for r in result.fields)


def test_a_total_tax_line_is_the_tax_not_the_total():
    words = line(1100, ("Subtotal", 700), ("145.00", 1400)) + line(1170, ("Total", 700), ("Tax", 860), ("9.06", 1400)) \
        + line(1240, ("Total", 700), ("$154.06", 1400))
    found = extract_candidates(words)
    assert found["tax"].text == "9.06" and found["total"].text == "$154.06"
