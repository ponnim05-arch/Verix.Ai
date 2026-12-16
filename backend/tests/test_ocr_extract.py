from decimal import Decimal

import numpy as np
import pytest

from app.extract import extract_candidates
from app.loader import load_first_page
from app.ocr import Word, ocr_region, ocr_words
from make_fixtures import LAYOUT, make_invoice


@pytest.fixture(scope="module")
def clean(tmp_path_factory):
    path = tmp_path_factory.mktemp("fx") / "clean.png"
    truth = make_invoice(path, subtotal=Decimal("21186"), tax=Decimal("3814"))
    image = load_first_page(path).image
    return image, truth, extract_candidates(ocr_words(image))


def test_clean_invoice_extracts_all_fields(clean):
    _, truth, candidates = clean
    assert set(candidates) == set(truth)
    for field, expected in truth.items():
        assert candidates[field].text == expected, field


def test_total_not_confused_with_subtotal(clean):
    _, _, candidates = clean
    assert candidates["total"].text != candidates["subtotal"].text


def test_blank_page_extracts_nothing():
    blank = np.full((2339, 1654, 3), 255, dtype=np.uint8)
    assert extract_candidates(ocr_words(blank)) == {}


def test_label_without_value_gets_estimated_region():
    words = [Word("Total", 0.9, (150, 1200, 260, 1250))]
    candidate = extract_candidates(words)["total"]
    assert candidate.text == ""
    assert candidate.conf == 0.0
    assert candidate.bbox[0] > 260


def test_ocr_region_reads_the_value(clean):
    image, truth, _ = clean
    word = ocr_region(image, LAYOUT["total"])
    assert word is not None
    assert word.text == truth["total"]
    assert 0.0 <= word.conf <= 1.0


def _line(y, *pairs):
    """Words on one line: (text, x0) pairs, each 100 wide and 40 tall."""
    return [Word(text, 0.95, (x, y, x + 100, y + 40)) for text, x in pairs]


def test_due_date_line_does_not_satisfy_date_even_when_first():
    words = (
        _line(100, ("Due", 100), ("Date", 220), ("30/04/2025", 500))
        + _line(200, ("Invoice", 100), ("Date", 220), ("14/03/2025", 500))
    )
    assert extract_candidates(words)["date"].text == "14/03/2025"


def test_only_a_due_date_means_no_date_candidate():
    words = _line(100, ("Due", 100), ("Date", 220), ("30/04/2025", 500))
    assert "date" not in extract_candidates(words)


def test_invoice_date_first_is_kept_as_before():
    words = (
        _line(100, ("Invoice", 100), ("Date", 220), ("14/03/2025", 500))
        + _line(200, ("Due", 100), ("Date", 220), ("30/04/2025", 500))
    )
    assert extract_candidates(words)["date"].text == "14/03/2025"


def test_sub_total_does_not_satisfy_total_and_total_does_not_satisfy_subtotal():
    words = (
        _line(100, ("Sub", 100), ("Total", 220), ("Rs.", 500), ("1,000.00", 620))
        + _line(200, ("Total", 100), ("Rs.", 500), ("1,180.00", 620))
    )
    found = extract_candidates(words)
    assert found["total"].text == "Rs. 1,180.00"
    assert found["subtotal"].text == "Rs. 1,000.00"


def test_one_word_subtotal_does_not_satisfy_total():
    words = _line(100, ("Subtotal", 100), ("Rs.", 500), ("1,000.00", 620))
    found = extract_candidates(words)
    assert "total" not in found
    assert found["subtotal"].text == "Rs. 1,000.00"


def test_only_a_sub_total_line_means_no_total_candidate():
    words = _line(100, ("Sub", 100), ("Total", 220), ("Rs.", 500), ("1,000.00", 620))
    assert "total" not in extract_candidates(words)


# --- Task 3: vendor header, rate, discount, shipping, inclusive prices ---

from app.extract import detect_tax_inclusive, parse_rate  # noqa: E402
from app.samples import SAMPLE_TRUTH, render_sample  # noqa: E402


def _sample_candidates(name):
    import cv2

    data = np.frombuffer(render_sample(name), dtype=np.uint8)
    image = cv2.imdecode(data, cv2.IMREAD_COLOR)
    return extract_candidates(ocr_words(image))


@pytest.fixture(scope="module")
def clean_sample():
    return _sample_candidates("clean")


NEW_FIELDS = ["vendor_name", "vendor_address", "vendor_phone", "vendor_email", "tax_rate"]


@pytest.mark.parametrize("field", NEW_FIELDS)
def test_clean_sample_new_fields_read_exactly(clean_sample, field):
    assert clean_sample[field].text == SAMPLE_TRUTH["clean"][field]


def test_clean_sample_reads_every_printed_field_exactly(clean_sample):
    assert {f: c.text for f, c in clean_sample.items()} == SAMPLE_TRUTH["clean"]


def test_vendor_name_is_the_first_prominent_line_not_the_title_or_customer(clean_sample):
    assert clean_sample["vendor_name"].text == "Bharat Office Supplies Pvt Ltd"
    assert clean_sample["customer_name"].text == "Acme Traders Pvt Ltd"


def test_vendor_address_joins_the_lines_up_to_the_first_labelled_line(clean_sample):
    assert clean_sample["vendor_address"].text == "14 Industrial Estate, Phase 2, Pune, Maharashtra 411001"


def _words(*lines):
    """Lines of (text, x0) pairs, each 100 wide and 40 tall, 60 px apart."""
    out = []
    for i, line in enumerate(lines):
        out += _line(100 + 60 * i, *line)
    return out


def test_vendor_header_after_a_title_line():
    words = _words(
        (("TAX", 100), ("INVOICE", 220)),
        (("Zed", 100), ("Traders", 220)),
        (("5", 100), ("High", 220), ("Street", 340)),
        (("Phone", 100), ("+91", 500), ("22", 620), ("5550", 740)),
        (("Invoice", 100), ("No", 220), ("A-1", 500)),
    )
    found = extract_candidates(words)
    assert found["vendor_name"].text == "Zed Traders"
    assert found["vendor_address"].text == "5 High Street"
    assert found["vendor_phone"].text == "+91 22 5550"


@pytest.mark.parametrize("label", ["Phone", "Tel", "Mobile", "Ph"])
def test_phone_labels(label):
    found = extract_candidates(_words(((label, 100), ("98765", 500), ("43210", 620))))
    assert found["vendor_phone"].text == "98765 43210"


def test_email_is_found_by_pattern_anywhere():
    found = extract_candidates(_words((("Contact", 100), ("sales@zed.example.in", 500))))
    assert found["vendor_email"].text == "sales@zed.example.in"


def test_no_vendor_header_when_the_page_starts_with_a_label():
    found = extract_candidates(_words((("Invoice", 100), ("No", 220), ("A-1", 500))))
    assert "vendor_name" not in found and "vendor_address" not in found


@pytest.mark.parametrize(
    "label,rest,expected",
    [
        ("GST", ("18%",), "18%"),
        ("IGST", ("12", "%"), None),  # a split sign is not a rate: nothing is invented
        ("IGST", ("12%",), "12%"),
        ("GST", ("(5%)",), "5%"),
        ("GST", ("@", "18%"), "18%"),
    ],
)
def test_tax_rate_lines(label, rest, expected):
    line = [(label, 100)] + [(w, 500 + 100 * i) for i, w in enumerate(rest)]
    found = extract_candidates(_words(tuple(line)))
    if expected is None:
        assert "tax_rate" not in found
    else:
        assert found["tax_rate"].text == expected
        assert "tax" not in found  # a rate line is not the tax amount


def test_cgst_plus_sgst_sums_to_the_rate():
    words = _words((("CGST", 100), ("9%", 220), ("SGST", 340), ("9%", 460)))
    assert extract_candidates(words)["tax_rate"].text == "18%"


def test_rate_and_amount_on_one_line_gives_both():
    found = extract_candidates(_words((("GST", 100), ("18%", 220), ("Rs.", 500), ("180.00", 620))))
    assert found["tax_rate"].text == "18%" and found["tax"].text == "Rs. 180.00"


@pytest.mark.parametrize(
    "label,field",
    [("Discount", "discount"), ("Shipping", "shipping"), ("Freight", "shipping"), ("Delivery", "shipping")],
)
def test_discount_and_shipping_labels(label, field):
    found = extract_candidates(_words(((label, 100), ("Rs.", 500), ("50.00", 620))))
    assert found[field].text == "Rs. 50.00"


def test_discount_with_a_percentage_keeps_the_amount():
    found = extract_candidates(_words((("Discount", 100), ("(10%)", 300), ("Rs.", 500), ("100.00", 620))))
    assert found["discount"].text == "Rs. 100.00"


def test_parse_rate():
    assert parse_rate("18%") == 18
    assert parse_rate("9% 9%") == 18
    assert parse_rate("0.25%") == 0.25
    assert parse_rate("18") is None
    assert parse_rate("") is None


@pytest.mark.parametrize(
    "text,expected",
    [
        ("All prices are inclusive of GST", True),
        ("Amount incl. GST", True),
        ("Total incl GST", True),
        ("Inclusive of all taxes", True),
        ("Total Rs. 1,180.00", False),
        ("exclusive of GST", False),
    ],
)
def test_tax_inclusive_detection(text, expected):
    words = [Word(w, 0.95, (100 + 110 * i, 100, 200 + 110 * i, 140)) for i, w in enumerate(text.split())]
    assert detect_tax_inclusive(words) is expected


def test_a_phone_mixed_with_other_text_gets_no_confidence_so_it_cannot_be_accepted():
    # a skewed scan merged the Phone and Email lines: the words interleave
    words = _words((("Phone", 100), ("+91", 500), ("accounts@zed.in", 620), ("20", 900), ("5551", 1000), ("0142", 1100)))
    found = extract_candidates(words)
    assert found["vendor_phone"].text == "+91 accounts@zed.in 20 5551 0142"  # what was read, never edited
    assert found["vendor_phone"].conf == 0.0


def test_a_clean_phone_keeps_its_confidence():
    found = extract_candidates(_words((("Tel", 100), ("+91", 500), ("20", 620), ("5551", 740), ("0142", 860))))
    assert found["vendor_phone"].text == "+91 20 5551 0142" and found["vendor_phone"].conf == 0.95
