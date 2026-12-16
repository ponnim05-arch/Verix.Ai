from datetime import date

import pytest
from decimal import Decimal

from app.rules import check_date, check_gst_rate, check_gstin, check_totals

TODAY = date(2026, 12, 13)


def test_totals_pass_when_subtotal_plus_tax_equals_total():
    result = check_totals(Decimal("21186"), Decimal("3814"), Decimal("25000"))
    assert result.passed is True
    assert result.name == "totals"
    assert result.fields == ["subtotal", "tax", "total"]


def test_totals_fail_names_expected_total():
    result = check_totals(Decimal("21186"), Decimal("3814"), Decimal("2500"))
    assert result.passed is False
    assert "25000" in result.detail


def test_totals_missing_input_fails_and_names_it():
    result = check_totals(Decimal("21186"), None, Decimal("25000"))
    assert result.passed is False
    assert "tax" in result.detail


def test_gst_rate_accepts_18_percent():
    assert check_gst_rate(Decimal("21186"), Decimal("3814")).passed is True


def test_gst_rate_rejects_unusual_rate():
    assert check_gst_rate(Decimal("21186"), Decimal("2000")).passed is False


def test_gst_rate_does_not_treat_a_tiny_tax_as_the_zero_slab():
    assert check_gst_rate(Decimal("21186"), Decimal("50")).passed is False  # 0.24%
    assert check_gst_rate(Decimal("2118600"), Decimal("3814")).passed is False  # 0.18%


def test_gst_rate_accepts_exactly_zero_tax():
    assert check_gst_rate(Decimal("21186"), Decimal("0")).passed is True


def test_date_rejects_impossible_day():
    assert check_date("31/02/2025", TODAY).passed is False


def test_date_rejects_future_date():
    assert check_date("14/03/2030", TODAY).passed is False


def test_date_accepts_valid_past_date_in_all_formats():
    for text in ("14/03/2025", "14-03-2025", "2025-03-14"):
        assert check_date(text, TODAY).passed is True


def test_date_missing_fails():
    assert check_date(None, TODAY).passed is False


def test_gstin_accepts_valid_format():
    assert check_gstin("27AAPFU0939F1ZV").passed is True


def test_gstin_rejects_short_value_and_missing():
    assert check_gstin("27AAPFU0939F1Z").passed is False
    assert check_gstin(None).passed is False


def test_gstin_checksum_rejects_a_one_character_change():
    # same pattern as the valid 27AAPFU0939F1ZV but the digit before Z is wrong: format fine, checksum not
    result = check_gstin("27AAPFU0939F1ZW")
    assert result.passed is False
    assert "check" in result.detail.lower()


def test_gstin_checksum_rejects_a_changed_body_character():
    assert check_gstin("27AAPFU0938F1ZV").passed is False


def test_gstin_checksum_accepts_valid_and_strips_whitespace():
    assert check_gstin(" 27AAPFU0939F1ZV ").passed is True


# --- I3: non-ASCII digits must never crash a rule or pass one ---

NON_ASCII_GSTINS = [
    "२७AAPFU0939F1ZV",  # Devanagari
    "٢7AAPFU0939F1ZV",  # Arabic-Indic
    "２7AAPFU0939F1ZV",  # full-width
    "27AAPFU۰939F1ZV",
]


@pytest.mark.parametrize("text", NON_ASCII_GSTINS)
def test_non_ascii_digits_in_a_gstin_fail_cleanly(text):
    result = check_gstin(text)
    assert result.passed is False
    assert "not a valid GSTIN format" in result.detail


def test_a_gstin_with_a_trailing_newline_is_not_valid():
    assert check_gstin("27AAPFU0939F1ZV\n x").passed is False


@pytest.mark.parametrize("text", ["२७/01/2024", "27/०१/2024", "２７/01/2024", "27-01-٢٠٢٤"])
def test_non_ascii_digits_in_a_date_are_not_a_valid_date(text):
    result = check_date(text, date(2026, 1, 1))
    assert result.passed is False
    assert "not a valid date" in result.detail
