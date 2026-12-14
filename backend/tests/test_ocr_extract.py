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
