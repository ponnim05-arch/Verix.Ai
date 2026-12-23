"""Which currency a page is in, and the rupee sign Tesseract cannot read (it comes back as a euro, % or (c) sign)."""

import tempfile
from datetime import date
from pathlib import Path

import pytest

from app.currency import page_currency, with_rupee_sign
from app.layout_wave import render_wave_invoice
from app.money import parse_amount
from app.ocr import Word
from app.pdf_report import clean
from app.pipeline import run_document


def words(text):
    return [Word(t, 0.9, (i * 50, 0, i * 50 + 40, 20)) for i, t in enumerate(text.split())]


@pytest.mark.parametrize("text, expected", [
    ("GSTIN 27AAPFU0939F1ZV Total €29,280", "INR"),  # the rupee sign misread
    ("CGST 9% SGST 9% Total 1,180.00", "INR"),
    ("Total ₹1,180.00", "INR"),
    ("Total Rs. 1,180.00", "INR"),
    ("Total Rs.1,180.00", "INR"),
    ("Total INR 1,180.00", "INR"),
    ("Total $154.06", "USD"),
    ("Total USD 154.06", "USD"),
    ("Total €174.00", "EUR"),
    ("Total 174.00 €", "EUR"),
    ("Total £174.00", "GBP"),
    ("GSTIN 27AAPFU0939F1ZV Export invoice Total USD 900.00", "USD"),  # an Indian exporter's invoice in dollars
    ("GSTIN 27AAPFU0939F1ZV Total US$ 900.00", "USD"),
    ("GST 10% Total $110.00", "USD"),  # Australia and Singapore have a GST too: only Indian words mean rupees
    ("Total 1,180.00", None),  # nothing says which
    ("Total $154.06 or €174.00", "mixed"),  # two signs: not certain
    ("Offers €5", "EUR"),
])
def test_page_currency(text, expected):
    assert page_currency(words(text)) == expected


@pytest.mark.parametrize("text, expected", [
    ("€29,280", "₹29,280"), ("©5,270.4", "₹5,270.4"), ("% 29,280", "₹29,280"), ("$ 500.00", "₹500.00"),
    ("₹29,280", "₹29,280"), ("Rs. 25,000.00", "Rs. 25,000.00"), ("INR 500", "INR 500"),
    ("29,280", "29,280"),  # no sign printed or read: nothing is added
])
def test_with_rupee_sign_changes_only_the_sign(text, expected):
    assert with_rupee_sign(text) == expected
    assert parse_amount(expected) == parse_amount(text)


def test_the_pdf_prints_the_rupee_sign_as_rs():
    assert clean("₹29,280") == "Rs. 29,280"


def test_a_rupee_page_never_shows_a_foreign_sign():
    path = Path(tempfile.mkdtemp()) / "wave.png"
    path.write_bytes(render_wave_invoice(1, None)[0])
    result, _ = run_document(path, today=date(2026, 12, 23))
    assert result.currency == "INR"
    values = {f.field: f.final_value for f in result.fields}
    assert values["tax"] == "₹5,270.4"  # OCR reads '(c)5,270.4'
    assert next(f.original_value for f in result.fields if f.field == "tax") == "©5,270.4"  # the reading is kept
