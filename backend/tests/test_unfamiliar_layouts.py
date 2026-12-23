"""Invoices worded unlike the three layout families: common Indian and general wording ('Bill No', 'Dated', 'Buyer',
'Taxable Value', 'Net Payable'). SYNTHETIC pages drawn here; the labels were added for wording like this, so these
prove the rules work on it, not that any real supplier's invoice is read."""

from datetime import date

import pytest
from PIL import Image, ImageDraw

from app.pipeline import run_document
from app.rules import gstin_check_char
from app.samples import PAGE_SIZE, _font

TODAY = date(2026, 6, 30)
GSTIN = "33ABCDE1234F1Z" + gstin_check_char("33ABCDE1234F1Z")

# name: (header lines left, meta (label, value) rows right, customer block, totals (label, value) rows, truth)
LAYOUTS = {
    "tally_like": (
        ["TAX INVOICE", "Sri Lakshmi Traders", "14 Market Road, Salem 636001", f"GSTIN/UIN: {GSTIN}"],
        [("Bill No", "SLT/2024/0457"), ("Dated", "14-03-2024")],
        ["Buyer", "Anand Stores"],
        [("Taxable Value", "10,000.00"), ("IGST 18%", "1,800.00"), ("Grand Total", "11,800.00")],
        {"invoice_number": "SLT/2024/0457", "date": "14-03-2024", "gstin": GSTIN, "customer_name": "Anand Stores",
         "subtotal": "10,000.00", "tax_rate": "18%", "tax": "1,800.00", "total": "11,800.00"},
    ),
    "trader_bill": (
        ["Balaji Hardware", "7 Temple Street, Madurai 625001", f"GST No: {GSTIN}"],
        [("Bill Number", "BH-2291"), ("Bill Date", "02/05/2024")],
        ["Party Name: Kumar Constructions"],
        [("Taxable Amount", "25,400.00"), ("GST @ 18%", "4,572.00"), ("Net Payable", "29,972.00")],
        {"invoice_number": "BH-2291", "date": "02/05/2024", "gstin": GSTIN, "customer_name": "Kumar Constructions",
         "subtotal": "25,400.00", "tax_rate": "18%", "tax": "4,572.00", "total": "29,972.00"},
    ),
    "service_receipt": (
        ["Green Leaf Services", "22 Lake View, Pune 411001"],
        [("Receipt Number", "GL-0098"), ("Date of Issue", "21 Mar 2024")],
        ["Client: Meera Nair"],
        [("Amount Before Tax", "3,000.00"), ("Freight Charges", "200.00"), ("VAT 5%", "150.00"),
         ("Amount Payable", "3,350.00")],
        {"invoice_number": "GL-0098", "date": "21 Mar 2024", "customer_name": "Meera Nair", "subtotal": "3,000.00",
         "shipping": "200.00", "tax_rate": "5%", "tax": "150.00", "total": "3,350.00"},
    ),
    "traps": (  # look-alike lines that must not be taken for the field
        ["Nova Supplies", "5 Park Lane, Kochi 682001", f"GSTIN No: {GSTIN}"],
        [("E-Way Bill No", "381002938475"), ("Order Date", "01-01-2024"), ("Invoice Number", "NS-77"),
         ("Delivery Date", "09-09-2024"), ("Invoice Date", "05-04-2024")],
        ["Buyer's Order No: 5512", "Customer Name: Zenith Labs"],
        [("Total Taxable Value", "1,000.00"), ("IGST 18%", "180.00"), ("Total Amount Payable", "1,180.00")],
        {"invoice_number": "NS-77", "date": "05-04-2024", "gstin": GSTIN, "customer_name": "Zenith Labs",
         "subtotal": "1,000.00", "tax": "180.00", "total": "1,180.00"},
    ),
    "cgst_sgst": (  # the usual way an Indian invoice prints tax inside one state
        ["TAX INVOICE", "Ganesh Electricals", "3 Bazaar Street, Trichy 620001", f"GSTIN: {GSTIN}"],
        [("Invoice No", "GE-412"), ("Invoice Date", "11-06-2024")],
        ["Bill To", "Vasanth Mills"],
        [("Taxable Value", "10,000.00"), ("CGST @ 9%", "900.00"), ("SGST @ 9%", "900.00"), ("Grand Total", "11,800.00")],
        {"invoice_number": "GE-412", "date": "11-06-2024", "gstin": GSTIN, "customer_name": "Vasanth Mills",
         "subtotal": "10,000.00", "tax_rate": "18%", "tax": "1,800.00", "total": "11,800.00"},
    ),
    "comma_decimals": (
        ["Nordlicht Handel", "12 Harbour Street, Hamburg 20095"],
        [("Invoice Number", "NH-2024-31"), ("Invoice Date", "15-02-2024")],
        ["Bill To", "Fischer Logistik"],
        [("Subtotal", "1.250,00"), ("VAT 20%", "250,00"), ("Total", "1.500,00")],
        {"invoice_number": "NH-2024-31", "date": "15-02-2024", "customer_name": "Fischer Logistik",
         "subtotal": "1.250,00", "tax_rate": "20%", "tax": "250,00", "total": "1.500,00"},
    ),
}


def render(name: str) -> Image.Image:
    head, meta, customer, totals, _ = LAYOUTS[name]
    image = Image.new("RGB", PAGE_SIZE, "white")
    draw = ImageDraw.Draw(image)
    y = 90
    for line in head:
        draw.text((90, y), line, font=_font(30), fill="black")
        y += 52
    y = 100
    for label, value in meta:
        draw.text((950, y), f"{label}:", font=_font(28), fill="black")
        draw.text((1300, y), value, font=_font(28), fill="black")
        y += 50
    y = 430
    for line in customer:
        draw.text((90, y), line, font=_font(28), fill="black")
        y += 46
    draw.text((90, 640), "Description", font=_font(28), fill="black")
    draw.text((1300, 640), "Amount", font=_font(28), fill="black")
    draw.line((90, 685, 1560, 685), fill="black", width=2)
    draw.text((90, 705), "Goods supplied", font=_font(28), fill="black")
    draw.text((1300, 705), totals[0][1], font=_font(28), fill="black")
    y = 900
    for label, value in totals:
        draw.text((800, y), label, font=_font(30), fill="black")
        draw.text((1300, y), value, font=_font(30), fill="black")
        y += 56
    return image


def read(name: str, folder) -> dict:
    path = folder / f"{name}.png"
    render(name).save(path)
    result, _ = run_document(path, vision=None, history=[], today=TODAY)
    return {f.field: f for f in result.fields}


@pytest.mark.parametrize("name", LAYOUTS)
def test_unfamiliar_wording_is_read_without_a_wrong_value(name, tmp_path):
    fields, truth = read(name, tmp_path), LAYOUTS[name][4]
    got = {f: fields[f].final_value if f in fields else None for f in truth}
    assert got == truth


# --- two header columns read as one line (synthetic words) -----------------------------------------------------------
from app.extract import extract_candidates  # noqa: E402
from app.ocr import Word  # noqa: E402


def _words(y, *cells):
    return [Word(text, 0.95, (x, y, x + 12 * len(text), y + 20)) for x, text in cells]


def test_a_label_after_a_column_gap_is_the_second_column():
    found = extract_candidates(_words(10, (10, "GSTIN:"), (90, "33ABCDE1234F1Z7"), (600, "Invoice"), (700, "No:"), (750, "NS-77")))
    assert (found["gstin"].text, found["invoice_number"].text) == ("33ABCDE1234F1Z7", "NS-77")


@pytest.mark.parametrize("cells", [
    ((10, "Customer"), (120, "set"), (170, "total:"), (260, "1")),          # no column gap: text inside a value
    ((10, "Customer"), (120, "Acme"), (600, "total"), (700, "1")),          # a gap but no colon: not a second label
])
def test_a_label_word_inside_a_value_is_still_not_a_label(cells):
    assert "total" not in extract_candidates(_words(10, *cells))


def test_the_vendor_name_survives_a_second_column_on_its_line():
    words = _words(10, (10, "Nova"), (70, "Supplies"), (600, "Invoice"), (700, "No:"), (750, "NS-77"))
    words += _words(40, (10, "5"), (40, "Park"), (100, "Lane,"), (180, "Kochi"), (260, "682001"))
    found = extract_candidates(words)
    assert found["vendor_name"].text == "Nova Supplies" and "Park Lane" in found["vendor_address"].text


def _page_words(*rows):
    return [w for y, (label, amount) in enumerate(rows) for w in _words(40 * y, (10, label), (400, amount))]


def test_cgst_and_sgst_are_added_and_the_parts_are_shown():
    found = extract_candidates(_page_words(("CGST", "900.00"), ("SGST", "900.00")))
    assert (found["tax"].text, found["tax"].note) == ("1,800.00", "tax is CGST 900.00 + SGST 900.00")


def test_half_of_a_split_tax_is_never_taken_as_the_tax():
    found = extract_candidates(_page_words(("CGST", "900.00"), ("SGST", "9OO.OO")))
    assert found["tax"].text == ""  # left for the re-reads or a calculation from the totals


def test_a_printed_total_tax_wins_over_the_sum():
    found = extract_candidates(_page_words(("CGST", "900.00"), ("SGST", "900.00"), ("GST", "1,800.00")))
    assert found["tax"].text == "1,800.00"


def test_cgst_without_its_partner_is_left_alone():
    assert "tax" not in extract_candidates(_page_words(("CGST", "900.00")))
