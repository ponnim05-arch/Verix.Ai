from decimal import Decimal

import pytest

from app.derive import Derived, derive
from app.money import parse_amount

ZERO = {"discount": "0.00", "shipping": "0.00"}


def test_total_from_subtotal_and_tax():
    d = derive("total", {"subtotal": "1,000.00", "tax": "180.00", **ZERO})
    assert isinstance(d, Derived)
    assert d.value == "1,180.00"
    assert d.formula == "total = subtotal - discount + shipping + tax"
    assert d.inputs == {"subtotal": "1,000.00", "discount": "0.00", "shipping": "0.00", "tax": "180.00"}


def test_total_with_discount_and_shipping():
    d = derive("total", {"subtotal": "Rs. 1,000.00", "discount": "100.00", "shipping": "50.00", "tax": "162.00"})
    assert d.value == "1,112.00"
    assert d.inputs["discount"] == "100.00" and d.inputs["shipping"] == "50.00"


def test_discount_and_shipping_absent_from_values_means_unknown_not_zero():
    # the caller says "no such line on the page" by passing "0.00"; a missing key is an unknown input
    assert derive("total", {"subtotal": "1,000.00", "tax": "180.00"}) is None
    assert derive("total", {"subtotal": "1,000.00", "tax": "180.00", "discount": "0.00"}) is None
    assert derive("total", {"subtotal": "1,000.00", "tax": "180.00", "discount": None, "shipping": "0.00"}) is None


def test_inputs_hold_only_the_inputs_used():
    d = derive("tax", {"subtotal": "1,000.00", "discount": "0.00", "tax_rate": "18%", "total": "9.99", "shipping": "0.00"})
    assert set(d.inputs) == {"subtotal", "discount", "tax_rate"}


def test_tax_from_printed_rate():
    d = derive("tax", {"subtotal": "1,000.00", "discount": "0.00", "tax_rate": "18%"})
    assert d.value == "180.00"
    assert d.formula == "tax = (subtotal - discount) * tax_rate / 100"
    assert d.inputs == {"subtotal": "1,000.00", "discount": "0.00", "tax_rate": "18%"}


def test_tax_rate_may_be_a_plain_number_or_composite():
    assert derive("tax", {"subtotal": "1000", "discount": "0.00", "tax_rate": "18"}).value == "180.00"
    assert derive("tax", {"subtotal": "1000", "discount": "0.00", "tax_rate": "9% 9%"}).value == "180.00"


def test_tax_on_discounted_base():
    assert derive("tax", {"subtotal": "1,000.00", "discount": "200.00", "tax_rate": "18%"}).value == "144.00"


def test_inclusive_tax_is_inside_the_total():
    d = derive("tax", {"total": "1,180.00", "tax_rate": "18%"}, inclusive=True)
    assert d.value == "180.00"
    assert d.formula == "tax = total * tax_rate / (100 + tax_rate)"
    assert d.inputs == {"total": "1,180.00", "tax_rate": "18%"}


def test_inclusive_total_does_not_add_tax():
    d = derive("total", {"subtotal": "1,180.00", "discount": "0.00", "shipping": "20.00"}, inclusive=True)
    assert d.value == "1,200.00"
    assert "tax" not in d.inputs


def test_subtotal_from_total_and_tax():
    d = derive("subtotal", {"total": "1,180.00", "tax": "180.00", "discount": "0.00", "shipping": "0.00"})
    assert d.value == "1,000.00"
    assert d.formula == "subtotal = total - tax + discount - shipping"
    assert derive("subtotal", {"total": "1,130.00", "tax": "180.00", "discount": "100.00", "shipping": "50.00"}).value == "1,000.00"


def test_missing_input_returns_none():
    assert derive("total", {"subtotal": "1,000.00", **ZERO}) is None
    assert derive("tax", {"subtotal": "1,000.00", "discount": "0.00"}) is None
    assert derive("tax", {"total": "1,180.00"}, inclusive=True) is None
    assert derive("subtotal", {"total": "1,180.00", **ZERO}) is None
    assert derive("total", {}) is None


def test_unreadable_input_returns_none():
    assert derive("total", {"subtotal": "1,0O0.00", "tax": "180.00", **ZERO}) is None
    assert derive("tax", {"subtotal": "1,000.00", "discount": "0.00", "tax_rate": "high"}) is None


def test_rounds_half_up_to_two_places():
    # 5% of 10.10 = 0.505 -> 0.51: half up, not banker rounding
    assert derive("tax", {"subtotal": "10.10", "discount": "0.00", "tax_rate": "5%"}).value == "0.51"
    assert derive("tax", {"subtotal": "0.50", "discount": "0.00", "tax_rate": "5%"}).value == "0.03"  # 0.025
    assert derive("tax", {"total": "1.05", "tax_rate": "5%"}, inclusive=True).value == "0.05"


def test_value_parses_back_to_the_same_amount():
    d = derive("total", {"subtotal": "12,34,567.00", "tax": "2,22,222.06", **ZERO})
    assert d.value == "1,456,789.06"
    assert parse_amount(d.value) == Decimal("1456789.06")


def test_never_derives_date_text_or_gstin():
    everything = {"subtotal": "1,000.00", "tax": "180.00", "total": "1,180.00", "tax_rate": "18%", **ZERO,
                  "date": "2025-01-01", "invoice_number": "INV-1", "gstin": "27AAPFU0939F1ZV", "vendor_name": "Acme"}
    for field in ("date", "invoice_number", "gstin", "vendor_name", "vendor_address", "vendor_phone",
                  "vendor_email", "customer_name", "discount", "shipping"):
        assert derive(field, everything) is None


def test_negative_result_is_not_derived():
    assert derive("subtotal", {"total": "100.00", "tax": "180.00", "discount": "0.00", "shipping": "0.00"}) is None


def test_inclusive_subtotal_keeps_the_tax_inside():
    d = derive("subtotal", {"total": "1,200.00", "discount": "0.00", "shipping": "20.00"}, inclusive=True)
    assert d.value == "1,180.00" and "tax" not in d.inputs


def test_tax_from_the_printed_amounts_is_exact_and_preferred():
    d = derive("tax", {"total": "25,000.00", "subtotal": "21,186.00", "discount": "0.00", "shipping": "0.00", "tax_rate": "18%"})
    assert d.value == "3,814.00" and d.formula == "tax = total - subtotal + discount - shipping"


def test_tax_formulas_that_disagree_give_no_answer():
    assert derive("tax", {"total": "1,300.00", "subtotal": "1,000.00", "discount": "0.00", "shipping": "0.00", "tax_rate": "18%"}) is None


# --- the rate itself, when the printed "18%" cannot be read ----------------------------------------------------------
def test_rate_from_tax_and_subtotal():
    d = derive("tax_rate", {"tax": "180.00", "subtotal": "1,000.00", "discount": "0.00"})
    assert d.value == "18%"
    assert d.formula == "tax_rate = tax / subtotal * 100"
    assert d.inputs == {"tax": "180.00", "subtotal": "1,000.00"}


def test_rate_uses_the_discounted_base_when_only_that_one_is_a_slab():
    d = derive("tax_rate", {"tax": "144.00", "subtotal": "1,000.00", "discount": "200.00"})
    assert d.value == "18%"
    assert d.formula == "tax_rate = tax / (subtotal - discount) * 100"


def test_rate_on_the_full_subtotal_when_tax_was_worked_out_before_the_discount():
    assert derive("tax_rate", {"tax": "5,270.4", "subtotal": "29,280", "discount": "2,800"}).value == "18%"


def test_rate_of_an_inclusive_price():
    d = derive("tax_rate", {"tax": "180.00", "subtotal": "1,180.00", "discount": "0.00"}, inclusive=True)
    assert d.value == "18%"


@pytest.mark.parametrize("values", [
    {"tax": "170.00", "subtotal": "1,000.00", "discount": "0.00"},    # 17%: not a slab, nothing is rounded to one
    {"tax": "90.00", "subtotal": "1,000.00", "discount": "0.00"},     # CGST alone (9%): half the tax is not the rate
    {"tax": "144.00", "subtotal": "1,200.00", "discount": "400.00"},  # 12% of 1,200 and 18% of 800: two answers
    {"tax": "1", "subtotal": "6", "discount": "0.00"},                # whole rupees: 12% and 18% both round to 1
    {"tax": "180.00", "subtotal": "1,000.00"},                        # discount unknown
    {"tax": "180.00", "subtotal": "0.00", "discount": "0.00"},
    {"subtotal": "1,000.00", "discount": "0.00"},
])
def test_rate_is_not_calculated_when_it_is_not_certain(values):
    assert derive("tax_rate", values) is None


def test_the_rate_gives_no_tax_when_delivery_is_billed():
    """Delivery is often taxed with the goods: 18% of 3,700 is not the 720 the page charges."""
    assert derive("tax", {"subtotal": "3,700.00", "discount": "0.00", "shipping": "300.00", "tax_rate": "18%"}) is None
