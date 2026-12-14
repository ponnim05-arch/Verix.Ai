from decimal import Decimal

import pytest

from app.money import parse_amount


@pytest.mark.parametrize(
    "text, expected",
    [
        ("Rs. 1,25,000.50", Decimal("125000.50")),
        ("₹25,000", Decimal("25000")),
        ("25000/-", Decimal("25000")),
        ("Rs. 25000/-", Decimal("25000")),
        ("INR 21,186.00", Decimal("21186.00")),
    ],
)
def test_parse_amount_handles_indian_formats(text, expected):
    assert parse_amount(text) == expected


@pytest.mark.parametrize("text", ["25,OOO", "", "abc", "Rs.", "2l,000"])
def test_parse_amount_never_guesses(text):
    assert parse_amount(text) is None
