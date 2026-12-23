from datetime import date

import pytest
from decimal import Decimal

from app.rules import check_date, check_gst_rate, check_gstin, check_rate_consistency, check_totals

TODAY = date(2026, 12, 13)


def test_totals_pass_when_subtotal_plus_tax_equals_total():
    result = check_totals(Decimal("21186"), None, None, Decimal("3814"), Decimal("25000"))
    assert result.passed is True
    assert result.name == "totals"
    assert result.fields == ["subtotal", "tax", "total"]


def test_totals_fail_names_expected_total():
    result = check_totals(Decimal("21186"), None, None, Decimal("3814"), Decimal("2500"))
    assert result.passed is False
    assert "25000" in result.detail


def test_totals_missing_input_fails_and_names_it():
    result = check_totals(Decimal("21186"), None, None, None, Decimal("25000"))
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


# --- Task 3: discount, shipping, inclusive prices, the printed tax rate ---

from app.rules import check_tax_rate, run_rule  # noqa: E402
from datetime import date as _date  # noqa: E402

D = Decimal


def test_totals_with_discount_and_shipping():
    # 1000 - 100 + 50 + 162 = 1112
    result = check_totals(D("1000"), D("100"), D("50"), D("162"), D("1112"), False)
    assert result.passed is True and "discount" in result.detail and "shipping" in result.detail
    assert check_totals(D("1000"), D("100"), D("50"), D("162"), D("1180"), False).passed is False


def test_totals_without_discount_or_shipping_is_the_old_sum():
    assert check_totals(D("21186"), None, None, D("3814"), D("25000"), False).passed is True
    assert check_totals(D("21186"), None, None, D("3814"), D("2500"), False).passed is False


def test_totals_inclusive_means_tax_is_already_in_the_total():
    # subtotal 1180 already holds the 180 tax: total = subtotal - discount + shipping
    assert check_totals(D("1180"), D("0"), D("0"), D("180"), D("1180"), True).passed is True
    assert check_totals(D("1180"), D("80"), D("20"), D("180"), D("1120"), True).passed is True
    assert check_totals(D("1180"), None, None, D("180"), D("1360"), True).passed is False  # tax added twice


def test_totals_missing_input_never_passes_even_when_inclusive():
    assert check_totals(None, None, None, D("180"), D("1180"), True).passed is False
    assert check_totals(D("1000"), None, None, D("180"), None, False).passed is False


def test_tax_rate_allows_the_standard_slabs_only():
    for rate in ("0", "0.25", "3", "5", "12", "18", "28"):
        assert check_tax_rate(D(rate)).passed is True, rate
    assert check_tax_rate(D("17")).passed is False
    assert check_tax_rate(D("118")).passed is False
    assert check_tax_rate(None).passed is False


def test_run_rule_passes_discount_shipping_and_inclusive_to_the_totals_check():
    texts = {"subtotal": "Rs. 1,000.00", "discount": "Rs. 100.00", "shipping": "Rs. 50.00", "tax": "Rs. 162.00", "total": "Rs. 1,112.00"}
    assert run_rule("totals", texts, _date(2026, 1, 1)).passed is True
    assert run_rule("totals", {**texts, "discount": None}, _date(2026, 1, 1)).passed is False  # unreadable discount
    assert run_rule("totals", {k: v for k, v in texts.items() if k != "discount"}, _date(2026, 1, 1)).passed is False  # absent label: sum changes
    inclusive = {"subtotal": "Rs. 1,180.00", "tax": "Rs. 180.00", "total": "Rs. 1,180.00"}
    assert run_rule("totals", inclusive, _date(2026, 1, 1), inclusive=True).passed is True
    assert run_rule("totals", inclusive, _date(2026, 1, 1)).passed is False


def test_gst_rate_hint_uses_the_discounted_base():
    texts = {"subtotal": "Rs. 1,000.00", "discount": "Rs. 100.00", "tax": "Rs. 162.00"}
    assert run_rule("gst_rate", texts, _date(2026, 1, 1)).passed is True  # 162 / 900 = 18%


# --- tolerance: paisa rounding, or whole-rupee round-off of a whole-number printed amount -------------------

def _totals(expected_total: str, printed: str):
    # subtotal + tax == expected_total exactly
    return check_totals(D(expected_total) - D("18"), None, None, D("18"), D(printed), False)


def test_totals_reject_a_dropped_cent_digit():
    assert _totals("118.77", "118.7").passed is False   # .7 read for .77 (0.07 off, not a whole number)


def test_totals_reject_a_misread_cent_digit():
    assert _totals("118.83", "118.93").passed is False  # 0.10 off


def test_totals_reject_a_units_digit_one_off_on_a_whole_total():
    assert _totals("25000", "25001").passed is False    # exactly 1.00 off: a wrong digit, not rounding
    assert _totals("25000", "24999").passed is False


def test_totals_accept_whole_rupee_round_off():
    assert _totals("25000.40", "25000").passed is True
    assert _totals("25000.50", "25001").passed is True  # 0.50 is the boundary and still rounding
    assert _totals("25000.51", "25000").passed is False


def test_totals_accept_a_paisa_difference():
    assert _totals("118.77", "118.78").passed is True
    assert _totals("118.77", "118.76").passed is True
    assert _totals("118.77", "118.79").passed is False


def test_rate_consistency_uses_the_same_tolerance():
    r = D("18")
    # tax inside a total of 1180: expected 180.00
    assert check_rate_consistency(r, tax=D("181"), total=D("1180")).passed is False     # 1.00 off, whole number
    assert check_rate_consistency(r, tax=D("180.40"), total=D("1180")).passed is False  # 0.40 off but has paise
    assert check_rate_consistency(r, tax=D("180.01"), total=D("1180")).passed is True
    # 1000.30 at 18% -> 1180.35; the whole printed total 1180 is 0.35 off, which is rounding
    assert check_rate_consistency(r, subtotal=D("1000.30"), total=D("1180")).passed is True
    assert check_rate_consistency(r, subtotal=D("1000.30"), total=D("1181")).passed is False


def test_gst_rate_accepts_tax_charged_on_the_subtotal_before_the_discount():
    # 18% of 29,280 = 5,270.4; the discount of 2,800 is taken off afterwards (the 'wave' layout)
    assert check_gst_rate(Decimal("29280"), Decimal("5270.4"), Decimal("2800")).passed is True


def test_gst_rate_still_rejects_a_misread_tax_with_a_discount():
    assert check_gst_rate(Decimal("29280"), Decimal("5000"), Decimal("2800")).passed is False


def test_tax_charged_on_goods_and_delivery_is_a_known_rate():
    texts = {"subtotal": "3,700.00", "shipping": "300.00", "tax": "720.00", "total": "4,720.00"}
    assert run_rule("gst_rate", texts, date(2026, 12, 23)).passed  # 18% of 4,000
    assert run_rule("gst_rate", {**texts, "tax": "666.00"}, date(2026, 12, 23)).passed  # 18% of the goods alone
    assert not run_rule("gst_rate", {**texts, "tax": "300.00"}, date(2026, 12, 23)).passed


def test_the_40_percent_rate_of_2025_is_known():
    assert run_rule("gst_rate", {"subtotal": "1,000.00", "tax": "400.00"}, date(2026, 12, 23)).passed
    assert check_tax_rate(Decimal("40")).passed
