"""Diagnosis (error category, detected error, plain-language text) and per-category strategy ladders."""

from datetime import date

import pytest

from app.diagnose import STRATEGIES, diagnose, strategy_for

TODAY = date(2026, 6, 1)
VALID_GSTIN = "27AAPFU0939F1ZV"


def texts(**kw):
    base = {
        "invoice_number": "INV-1", "date": "14/03/2025", "customer_name": "Acme",
        "subtotal": "Rs. 21,186.00", "tax": "Rs. 3,814.00", "total": "Rs. 25,000.00", "gstin": VALID_GSTIN,
    }
    base.update(kw)
    return base


def test_no_reading_but_a_region_is_an_unreadable_region():
    d = diagnose("total", None, None, texts(total=None), TODAY, has_region=True)
    assert d.category == "unreadable_region"
    assert "total" in d.detected_error.lower() and d.diagnosis


def test_no_reading_and_no_region_is_a_missing_value():
    d = diagnose("total", None, None, texts(total=None), TODAY, has_region=False)
    assert d.category == "missing_value"


def test_very_low_ocr_confidence_is_an_unreadable_region():
    d = diagnose("total", "Rs. 2~00", 0.12, texts(total="Rs. 2~00"), TODAY)
    assert d.category == "unreadable_region"
    assert "0.12" in d.detected_error


def test_an_amount_that_does_not_parse_is_an_ocr_misread():
    d = diagnose("tax", "Rs. 3,8l4.00", 0.9, texts(tax="Rs. 3,8l4.00"), TODAY)
    assert d.category == "ocr_misread"
    assert "3,8l4.00" in d.detected_error


def test_amounts_that_do_not_add_up_are_an_arithmetic_mismatch():
    d = diagnose("total", "Rs. 26,000.00", 0.96, texts(total="Rs. 26,000.00"), TODAY)
    assert d.category == "arithmetic_mismatch"
    assert "25000" in d.detected_error and "26000" in d.detected_error
    assert "subtotal" in d.diagnosis.lower()


def test_an_amount_that_cannot_be_cross_checked_is_low_confidence_not_a_mismatch():
    d = diagnose("subtotal", "Rs. 21,186.00", 0.9, texts(total=None), TODAY)
    assert d.category == "low_confidence"
    assert "total" in d.diagnosis.lower()


def test_an_unparseable_date_is_an_invalid_format():
    d = diagnose("date", "14.03.2025", 0.9, texts(date="14.03.2025"), TODAY)
    assert d.category == "invalid_format"


def test_a_future_date_is_an_ocr_misread():
    d = diagnose("date", "14/03/2031", 0.95, texts(date="14/03/2031"), TODAY)
    assert d.category == "ocr_misread"
    assert "future" in d.detected_error.lower()


def test_a_gstin_with_the_wrong_layout_is_an_invalid_format():
    d = diagnose("gstin", "27AAPFUO939F1ZV", 0.9, texts(gstin="27AAPFUO939F1ZV"), TODAY)
    assert d.category == "invalid_format"


def test_a_gstin_failing_only_the_check_character_is_an_ocr_misread():
    d = diagnose("gstin", "27AAPFU0939F1ZW", 0.9, texts(gstin="27AAPFU0939F1ZW"), TODAY)
    assert d.category == "ocr_misread"
    assert "check" in d.detected_error.lower()


def test_a_field_without_a_rule_and_low_ocr_confidence_is_low_confidence():
    d = diagnose("invoice_number", "INV-2O25", 0.62, texts(invoice_number="INV-2O25"), TODAY)
    assert d.category == "low_confidence"
    assert "0.62" in d.detected_error


def test_diagnosis_is_deterministic():
    args = ("total", "Rs. 26,000.00", 0.96, texts(total="Rs. 26,000.00"), TODAY)
    assert diagnose(*args) == diagnose(*args)


def test_every_category_has_a_strategy_ending_in_derive_then_history():
    assert set(STRATEGIES) == {
        "ocr_misread", "arithmetic_mismatch", "invalid_format", "missing_value", "low_confidence", "unreadable_region",
    }
    for category, ladder in STRATEGIES.items():
        assert len(set(ladder)) == len(ladder)
        assert ladder[-2:] == ("derive", "history"), category


CLEANUP = {"enhance_reocr", "alt_ocr", "preprocess_contrast", "preprocess_binarize", "preprocess_deskew"}


@pytest.mark.parametrize(
    "category, first",
    [
        ("unreadable_region", "enhance_reocr"),
        ("ocr_misread", "alt_ocr"),
        ("arithmetic_mismatch", "alt_ocr"),
        ("invalid_format", "preprocess_binarize"),
        ("low_confidence", "preprocess_contrast"),
    ],
)
def test_strategy_order_depends_on_the_diagnosis(category, first):
    ladder = list(strategy_for(category))
    assert ladder[0] == first
    assert set(ladder[:5]) == CLEANUP  # every clean-up step, then the other readings
    assert ladder.index("text_layer") < ladder.index("vision_model")


def test_an_unreadable_region_tries_a_model_before_the_visible_characters():
    ladder = strategy_for("unreadable_region")
    assert ladder.index("vision_model") < ladder.index("constrained")
    misread = strategy_for("arithmetic_mismatch")  # most characters are visible: check them first
    assert misread.index("constrained") < misread.index("vision_model")


def test_a_missing_value_has_nothing_to_re_read_and_tries_calculation_and_history_first():
    assert strategy_for("missing_value") == ("text_layer", "derive", "history")
