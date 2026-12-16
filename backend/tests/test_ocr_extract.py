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
