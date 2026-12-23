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
        "25.000,0", "25.00,00", "25.000,000",  # not European grouping with two decimals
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


@pytest.mark.parametrize(
    "text, expected",
    [
        (": % 32,250.4", Decimal("32250.4")),  # Tesseract reads the rupee sign as % & © * = ¢ and keeps the colon
        ("&5,270.4", Decimal("5270.4")),
        ("© 29,280", Decimal("29280")),
        ("= 32,250.4", Decimal("32250.4")),
        (": 500.00", Decimal("500.00")),
    ],
)
def test_parse_amount_tolerates_a_misread_currency_glyph(text, expected):
    assert parse_amount(text) == expected


@pytest.mark.parametrize("text", ["32,250.4%", "18%", "-%32", "%", ": ", "% ab"])
def test_a_stray_glyph_never_makes_a_number_out_of_nothing(text):
    assert parse_amount(text) is None


@pytest.mark.parametrize(
    "text, expected",
    [
        ("25.000,00", Decimal("25000.00")),  # European: the dots group, the comma is the decimal point
        ("1.234.567,89", Decimal("1234567.89")),
        ("174,00", Decimal("174.00")),  # also what OCR makes of 174.00: the same number either way
        ("1234,5", None),
        ("1.234,56 €", Decimal("1234.56")),
        ("1,234", Decimal("1234")),  # three digits after a comma are still thousands
    ],
)
def test_parse_amount_reads_a_two_digit_comma_decimal(text, expected):
    assert parse_amount(text) == expected
