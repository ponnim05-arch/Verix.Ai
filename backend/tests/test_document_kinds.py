"""Credit notes, debit notes and proforma invoices told apart by their title; plain bills that print no tax."""

import tempfile
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from app.derived import ensure_derived
from app.extract import document_kind, extract_candidates
from app.money import parse_amount
from app.ocr import Word
from app.pipeline import run_document
from app.schema import FieldStatus
from business_set import INVOICES, render

TODAY = date(2026, 12, 23)


def page(*lines):
    """Words of a page, one string per line; '|' starts a second column far to the right."""
    out = []
    for row, line in enumerate(lines):
        x = 40
        for part in line.split("|"):
            for text in part.split():
                out.append(Word(text, 0.95, (x, 40 + 50 * row, x + 12 * len(text), 64 + 50 * row)))
                x += 12 * len(text) + 10
            x += 400
    return out


@pytest.mark.parametrize("lines, kind", [
    (("TAX INVOICE", "Asha Traders"), "invoice"),
    (("CREDIT NOTE", "Asha Traders"), "credit_note"),
    (("Asha Traders", "GST CREDIT NOTE"), "credit_note"),
    (("Credit Note | Original for Recipient", "Asha Traders"), "credit_note"),
    (("SALES RETURN", "Asha Traders"), "credit_note"),
    (("DEBIT NOTE", "Asha Traders"), "debit_note"),
    (("PROFORMA INVOICE", "Asha Traders"), "proforma"),
    (("Pro-forma Invoice", "Asha Traders"), "proforma"),
    (("QUOTATION", "Asha Traders"), "proforma"),
    (("Asha Traders", "Credit Note No: CN-7 | Date: 01-02-2026"), "credit_note"),
    # words in a sentence are not a title
    (("TAX INVOICE", "Asha Traders", "Returns are settled by credit note"), "invoice"),
    (("TAX INVOICE", "Asha Traders", "Against Credit Note No: CN-7"), "invoice"),
    (("TAX INVOICE",) + ("line",) * 12 + ("CREDIT NOTE",), "invoice"),  # far down the page
    ((), "invoice"),
])
def test_document_kind_comes_from_the_title(lines, kind):
    assert document_kind(page(*lines)) == kind


def test_a_credit_note_title_is_never_the_seller_and_its_number_is_read():
    found = extract_candidates(page(
        "CREDIT NOTE", "Asha Traders | Credit Note No: ACN-7", "12 Bazaar Street, Trichy 620001 | Date: 24-11-2026",
        "Against Original Invoice No: AT-111",
    ))
    assert found["vendor_name"].text == "Asha Traders"
    assert found["invoice_number"].text == "ACN-7"


def read(file):
    invoice = next(i for i in INVOICES if i.file == file)
    path = Path(tempfile.mkdtemp()) / file
    path.write_bytes(render(invoice))
    return invoice, run_document(path, today=TODAY)[0]


def test_a_credit_note_page_is_read_whole():
    invoice, result = read("s12.png")
    values = {f.field: f.final_value for f in result.fields}
    assert result.kind == "credit_note"
    assert (values["vendor_name"], values["invoice_number"]) == ("Asha Traders", "ACN-7")
    assert parse_amount(values["total"]) == invoice.total


def test_a_bill_with_no_tax_is_complete_and_has_no_tax_field():
    invoice, result = read("p08.png")
    fields = {f.field: f for f in result.fields}
    assert "tax" not in fields and "gstin" not in fields
    assert fields["total"].status == fields["subtotal"].status == FieldStatus.VERIFIED
    assert parse_amount(fields["total"].final_value) == Decimal("1500")
    assert result.outcome == "complete"
    checks = {v.rule: v.status for v in ensure_derived(result, TODAY).validations}
    assert checks["totals"] == "passed" and checks["gst_rate"] == "not_applicable"


def test_an_unread_tax_line_is_never_taken_for_no_tax():
    """The amounts do not add up without the tax, so the tax stays a field that could not be read."""
    from app.pipeline import _no_tax_printed
    unread = extract_candidates(page("Subtotal 1,000.00", "G5T 180.00", "Total 1,180.00"))
    assert "tax" not in unread
    assert not _no_tax_printed(unread, page("Subtotal 1,000.00", "G5T 180.00", "Total 1,180.00"))
    named = page("GSTIN 33AABCS1429B1Z1", "Subtotal 1,000.00", "Total 1,000.00")  # a GST page: do not conclude
    assert not _no_tax_printed(extract_candidates(named), named)
