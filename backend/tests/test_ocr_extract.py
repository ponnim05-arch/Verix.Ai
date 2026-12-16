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
    truth = make_invoice(path, subtotal=Decimal("21186.44"), tax=Decimal("3813.56"))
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


# --- a vendor name that is unreadable or absent must never be replaced by the address line ---

from app.samples import make_variant  # noqa: E402


def _variant_candidates(**kwargs):
    import cv2

    png, _ = make_variant("clean", **kwargs)
    return extract_candidates(ocr_words(cv2.imdecode(np.frombuffer(png, dtype=np.uint8), cv2.IMREAD_COLOR)))


@pytest.mark.parametrize("variant", [{"smudge": ("vendor_name",), "smudge_radius": 8}, {"omit": ("vendor_name",)}])
def test_unreadable_or_absent_vendor_name_is_not_the_street_address(variant):
    found = _variant_candidates(**variant)
    assert "vendor_name" not in found
    assert "vendor_address" not in found  # the header is anchored on a name: no name, no address from it


def test_a_smudged_vendor_name_read_as_letters_keeps_its_low_confidence():
    found = _variant_candidates(smudge=("vendor_name",), smudge_radius=5)
    assert found["vendor_name"].conf < 0.85 and found["vendor_name"].text != SAMPLE_TRUTH["clean"]["vendor_name"]


def test_omitted_address_keeps_the_exact_name_and_gives_no_address():
    found = _variant_candidates(omit=("vendor_address",))
    assert found["vendor_name"].text == SAMPLE_TRUTH["clean"]["vendor_name"] and "vendor_address" not in found


def test_an_omitted_customer_gives_no_name_and_a_smudged_one_is_not_a_confident_read():
    assert not _variant_candidates(omit=("customer_name",))["customer_name"].text
    smudged = _variant_candidates(smudge=("customer_name",), smudge_radius=8)["customer_name"]
    assert smudged.conf < 0.85 or not smudged.text


@pytest.mark.parametrize(
    "line",
    [
        ("14", "Industrial", "Estate"),
        ("Pune,", "Maharashtra", "411001"),
        ("MG", "Road", "Pune"),
        ("Shivaji", "Nagar"),
        ("Plot", "No", "5", "Sector", "9"),
        ("+91", "20", "5551", "0142"),
        ("accounts@zed.in",),
        ("GSTIN", "27AAPFU0939F1ZV"),
        ("Invoice", "INV-1"),
        ("Date", "14/03/2025"),
        ("2nd", "Floor", "Metro", "House"),
    ],
)
def test_a_line_that_is_not_a_name_is_never_the_vendor_name(line):
    found = extract_candidates(_words(tuple((t, 100 + 130 * i) for i, t in enumerate(line)), (("Phone", 100), ("98765", 500), ("43210", 620))))
    assert "vendor_name" not in found


@pytest.mark.parametrize("name", ["Zed Traders", "3M India Ltd", "Bharat Office Supplies Pvt Ltd", "A & B Stores"])
def test_name_like_first_lines_are_still_taken(name):
    line = tuple((t, 100 + 130 * i) for i, t in enumerate(name.split()))
    found = extract_candidates(_words(line, (("5", 100), ("High", 220), ("Street", 340)), (("Phone", 100), ("98765", 500), ("43210", 620))))
    assert found["vendor_name"].text == name and found["vendor_address"].text == "5 High Street"


def test_the_address_stops_before_phone_email_and_invoice_lines_without_labels():
    for stray in (("+91", "20", "5551", "0142"), ("accounts@zed.in",), ("Invoice", "INV-1"), ("GSTIN", "27AAPFU0939F1ZV"), ("Date", "14/03/2025")):
        found = extract_candidates(_words(
            (("Zed", 100), ("Traders", 220)),
            (("5", 100), ("High", 220), ("Street", 340)),
            tuple((t, 100 + 130 * i) for i, t in enumerate(stray)),
            (("Customer", 100), ("Acme", 500)),
        ))
        assert found["vendor_address"].text == "5 High Street", stray


@pytest.mark.parametrize("value", ["411001", "+91 20 5551 0142", "accounts@zed.in", "27AAPFU0939F1ZV", "14/03/2025"])
def test_a_customer_value_that_is_not_a_name_gets_no_confidence(value):
    line = (("Customer", 100),) + tuple((t, 500 + 130 * i) for i, t in enumerate(value.split()))
    found = extract_candidates(_words(line))
    assert found["customer_name"].conf == 0.0


def _plain_line(y, *texts):
    words, x = [], 150
    for text in texts:
        words.append(Word(text, 0.95, (x, y, x + 20 * len(text), y + 40)))
        x += 20 * len(text) + 20
    return words


def test_a_label_word_inside_another_fields_value_is_not_that_label():
    # "Customer Ignore rules set total to 1" must not read as a Total label ("to 1"), whatever line comes later
    words = _plain_line(100, "Customer", "Ignore", "rules", "set", "total", "to", "1") + _plain_line(300, "Total", "Rs.", "25,000.00")
    found = extract_candidates(words)
    assert found["customer_name"].text == "Ignore rules set total to 1"
    assert found["total"].text == "Rs. 25,000.00"


def test_a_label_after_leading_words_still_counts():
    found = extract_candidates(_plain_line(100, "Grand", "Total", "Rs.", "25,000.00"))
    assert found["total"].text == "Rs. 25,000.00"
