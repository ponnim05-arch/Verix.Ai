"""The further printed details: confirmed only with a proof, first reading kept, nothing filled in."""

import pytest

from app.details import Read, find_details
from app.ocr import Word
from app.rules import gstin_check_char
from app.schema import Detail, DocumentResult, FieldRecord, FieldStatus

SELLER = "33AAKFS4821M1Z"
BUYER = "27AAQFN6610B1Z"
SELLER += gstin_check_char(SELLER)
BUYER += gstin_check_char(BUYER)


def page(*rows: str, conf: float = 0.95, name: str = "first reading") -> Read:
    """Each row is a line; two or more spaces start another column."""
    words = []
    for r, row in enumerate(rows):
        for part in [p for p in row.split("  ") if p.strip()]:
            x = 40 + row.index(part) * 12
            for text in part.split():
                words.append(Word(text, conf, (x, 100 + 40 * r, x + 11 * len(text), 120 + 40 * r)))
                x += 11 * len(text) + 8
    return Read(name, words)


def result(**values: str) -> DocumentResult:
    return DocumentResult(id="a" * 32, filename="x.pdf", rule_results=[], fields=[
        FieldRecord(field=k, original_value=v, final_value=v, status=FieldStatus.VERIFIED, method="ocr") for k, v in values.items()])


def found(reads, document) -> dict[str, Detail]:
    return {d.field: d for d in find_details(reads, document)}


INVOICE = (
    "Sri Lakshmi Steel Traders", f"GSTIN: {SELLER}", "Bill To", "Nova Retail LLP", "14 Station Road", "Pune 411001", f"GSTIN: {BUYER}",
    "Invoice Date 11/05/2026", "Due Date 11/06/2026", "Sub Total 1,000.00", "CGST 9% 90.00", "SGST 9% 90.00", "Total 1,180.00",
    "Rupees One Thousand One Hundred Eighty Only", "Bank Name: State Bank of India", "A/c No: 30012345678", "IFSC Code: SBIN0001234",
)
ACCEPTED = dict(gstin=SELLER, customer_name="Nova Retail LLP", date="11/05/2026", tax="180.00", total="1,180.00")


def test_every_detail_of_a_clear_invoice_is_confirmed():
    details = found([page(*INVOICE)], result(**ACCEPTED))
    assert {k: d.value for k, d in details.items()} == {
        "customer_gstin": BUYER, "customer_address": "14 Station Road, Pune 411001", "due_date": "11/06/2026", "cgst": "90.00", "sgst": "90.00",
        "amount_in_words": "One Thousand One Hundred Eighty", "bank_name": "State Bank of India", "bank_account": "30012345678", "ifsc": "SBIN0001234",
    }
    assert all(d.status == "confirmed" and d.note for d in details.values())


def test_a_detail_that_is_not_printed_has_no_entry():
    assert found([page("Acme Stores", "Total 50.00")], result(total="50.00")) == {}


def test_the_sellers_own_gstin_is_never_given_as_the_buyers():
    assert "customer_gstin" not in found([page("Acme", f"GSTIN: {SELLER}", "Total 50.00")], result(gstin=SELLER, total="50.00"))


def test_a_gstin_with_a_wrong_check_character_stays_unsure():
    wrong = BUYER[:-1] + ("A" if BUYER[-1] != "A" else "B")
    detail = found([page("Acme", f"GSTIN: {SELLER}", "Bill To", "Nova", f"GSTIN: {wrong}")], result(gstin=SELLER))["customer_gstin"]
    assert (detail.status, detail.value, detail.original_value) == ("unsure", None, wrong)


def test_a_second_reading_that_fits_replaces_a_misread_and_both_are_kept():
    bad = [r.replace("SGST 9% 90.00", "SGST 9% 98.00") for r in INVOICE]
    detail = found([page(*bad), page(*INVOICE, name="PDF's own text")], result(**ACCEPTED))["sgst"]
    assert (detail.status, detail.original_value, detail.value) == ("confirmed", "98.00", "90.00")
    assert "98.00" in detail.action and "PDF's own text" in detail.action


def test_unequal_halves_are_not_confirmed():
    details = found([page("CGST 9% 90.00", "SGST 9% 98.00")], result(tax="180.00"))
    assert details["sgst"].status == "unsure" and details["cgst"].status == "unsure"


def test_igst_must_be_the_whole_tax():
    assert found([page("IGST 18% 180.00")], result(tax="180.00"))["igst"].value == "180.00"
    assert found([page("IGST 18% 160.00")], result(tax="180.00"))["igst"].value is None


def test_one_tax_line_for_each_rate_is_added_up():
    details = found([page("CGST 9% 60.00", "CGST 6% 30.00", "SGST 9% 60.00", "SGST 6% 30.00")], result(tax="180.00"))
    assert details["cgst"].value == "90.00" and "60.00 + 30.00" in details["cgst"].action


@pytest.mark.parametrize("words", ["Rupees One Thousand One Hundred Ninety Only", "Rupees Nine Hundred Only"])
def test_words_that_are_not_the_total_are_unsure(words):
    assert found([page(words)], result(total="1,180.00"))["amount_in_words"].status == "unsure"


def test_a_due_date_before_the_invoice_date_is_unsure():
    assert found([page("Due Date 01/05/2026")], result(date="11/05/2026"))["due_date"].status == "unsure"


def test_an_account_number_read_badly_is_unsure():
    assert found([page("A/c No: 30012345678", conf=0.5)], result())["bank_account"].status == "unsure"


def test_eleven_characters_without_the_ifsc_label_are_not_one():
    assert "ifsc" not in found([page("Order ABCD0123456")], result())


def test_a_label_is_not_a_bank_name():
    assert "bank_name" not in found([page("Bank  Account No. 5")], result())


def test_an_unsure_detail_cannot_carry_a_value():
    with pytest.raises(ValueError):
        Detail(field="igst", label="IGST", original_value="1", value="1", status="unsure", note="x")
