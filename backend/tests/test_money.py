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


@pytest.mark.parametrize(
    "text",
    [
        "25,OOO", "", "abc", "Rs.", "2l,000",
        "21,186,00",  # decimal point read as a comma
        "25.000,00",  # European grouping
        "2,5,0,0",  # stray commas
        "1,2345",
        "٢٥٠٠٠",  # non-ASCII digits
    ],
)
def test_parse_amount_never_guesses(text):
    assert parse_amount(text) is None


@pytest.mark.parametrize(
    "text, expected",
    [
        ("Rs. 1,234,567.00", Decimal("1234567.00")),
        ("Rs. 1,23,45,678", Decimal("12345678")),
        ("999", Decimal("999")),
        ("21186.5", Decimal("21186.5")),
    ],
)
def test_parse_amount_accepts_valid_grouping(text, expected):
    assert parse_amount(text) == expected
