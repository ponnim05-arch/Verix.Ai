"""Values chosen by layout (app/refine.py), the proofs that a total was read right (app/proof.py) and the picture clean-up."""

from decimal import Decimal

import cv2
import numpy as np
import pytest

from app.extract import extract_candidates
from app.ocr import Word, clean_for_reading
from app.proof import rounded, total_proofs


def page(*rows: str, conf: float = 0.95) -> list[Word]:
    """Rows of text; two spaces or more between words are a column gap. Every character is 10 px wide, a row 20 px high."""
    words = []
    for r, row in enumerate(rows):
        x = 0
        for part in row.split(" "):
            if part:
                words.append(Word(part, conf, (x * 10, r * 30, (x + len(part)) * 10, r * 30 + 20)))
            x += len(part) + 1
    return words


def read(*rows: str) -> dict[str, str]:
    return {k: c.text for k, c in extract_candidates(page(*rows)).items()}


TALLY = (
    "Tax Invoice",
    "Sri Lakshmi Steel Traders         Invoice No.          Dated",
    "14, Mount Road, Guindy            SLT/827/26-27        11-May-26",
    "GSTIN/UIN: 33AAKFS4821M1ZX        Delivery Note        Mode/Terms of Payment",
    "Buyer (Bill to)                   Buyer's Order No.    Dated",
    "Arul Constructions                PO-77                02-Jan-26",
    "GSTIN/UIN : 33AAWFA1193Q1ZS",
    "Total             40 nos              59,170.00",
    "INR Fifty Nine Thousand One Hundred Seventy Only",
)


def test_values_under_their_labels():
    got = read(*TALLY)
    assert got["invoice_number"] == "SLT/827/26-27" and got["date"] == "11-May-26"
    assert got["vendor_name"] == "Sri Lakshmi Steel Traders" and got["customer_name"] == "Arul Constructions"
    assert got["total"] == "59,170.00"


def test_the_buyers_gstin_is_never_the_sellers():
    assert read(*TALLY)["gstin"] == "33AAKFS4821M1ZX"
    assert "gstin" not in read(*(row for row in TALLY if "33AAKFS" not in row))


def test_a_company_number_is_not_a_gstin():
    assert "gstin" not in read("Asha Traders Ltd", "GSTIN not applicable", "CIN: U72900KA2009PTC049889")


@pytest.mark.parametrize(("line", "date"), [
    ("Date : 25/12/2018 8:13:39 PM", "25/12/2018"), ("Invoice Date: 20-10-2015   Order Date: 15-10-2015", "20-10-2015"), ("Bill Date 14.03.2025", "14.03.2025"),
])
def test_a_date_without_what_stands_beside_it(line, date):
    assert read("Asha Traders Ltd", line)["date"] == date


def test_an_unlabelled_date_only_when_it_is_the_only_one():
    assert read("Asha Stores", "12 Main Road", "25/12/2018 8:13 PM")["date"] == "25/12/2018"
    assert "date" not in read("Asha Stores", "12 Main Road", "25/12/2018   26/12/2018 ")
    assert "date" not in read("Asha Stores", "Due 25/12/2018")


@pytest.mark.parametrize("line", ["Total (Excluding GST) 60.91", "Total GST 3.65", "Total Qty 12", "Total Discount 5.00"])
def test_other_totals_are_not_the_total(line):
    assert "total" not in read("Asha Traders Ltd", line)


def test_the_strongest_total_line_wins():
    assert read("Asha Traders Ltd", "Total 100.00", "Rounding 0.02", "Total Inclusive of GST 106.00")["total"] == "106.00"


def test_the_last_of_several_subtotals_counts():
    got = read("Asha Traders Ltd", "Subtotal 112.00", "Subtotal 150.90", "Subtotal 262.90", "Tax 16.94", "Total 279.84")
    assert got["subtotal"] == "262.90"


def test_a_name_is_a_guess_until_the_page_supports_it():
    unsure = extract_candidates(page("Hotel Paradise Lane", "Welcome", "Room 12"))
    assert unsure["vendor_name"].conf < 0.6 if "vendor_name" in unsure else True
    assert extract_candidates(page("Ravi Kumar", "12 Main Road", "Total 10.00"))["vendor_name"].conf > 0.9
    assert read("Retail Invoices/Bill", "Sold By : WS Retail Services Pvt. Ltd.,")["vendor_name"] == "WS Retail Services Pvt. Ltd."


# --- proofs

def test_proofs_of_a_total():
    assert Decimal("59170.00") in total_proofs([page(*TALLY)])
    assert Decimal("9.00") in total_proofs([page("Total 9.00", "Cash 50.00", "Change 41.00")])
    assert Decimal("8.60") in total_proofs([page("Total 8.60", "Nett Total 8.60")])
    assert total_proofs([page("Total 9.00")]) == {}


def test_a_line_read_twice_is_not_a_second_print():
    assert total_proofs([page("Total 9.00"), page("Total 9.00")]) == {}


def test_two_prints_do_not_outvote_a_different_one():
    assert total_proofs([page("Total 73.30"), page("Total 13.30", "Nett Total 13.30")]) == {}


def test_faint_prints_prove_nothing():
    assert total_proofs([page("Total 9.00", "Nett Total 9.00", conf=0.7)]) == {}


def test_a_round_off_line_is_noticed():
    assert rounded(page("Round Off -0.34")) and not rounded(page("Total 9.00"))


# --- the picture

def sheet(shade: float, grain: float) -> np.ndarray:
    image = np.full((1200, 900, 3), 235, np.uint8)
    for y in range(100, 1100, 60):
        cv2.putText(image, "Sri Lakshmi 1234.56", (60, y), cv2.FONT_HERSHEY_SIMPLEX, 0.9, (20, 20, 20), 2)
    image = image * np.linspace(shade, 1, 900)[None, :, None]
    image += np.random.RandomState(1).normal(0, grain, image.shape) if grain else 0
    return image.clip(0, 255).astype(np.uint8)


def test_a_clean_page_is_read_as_it_is():
    image = sheet(1.0, 0)
    assert clean_for_reading(image) is image


def test_shading_and_grain_are_taken_out():
    paper = clean_for_reading(sheet(0.75, 6))[20:80].astype(int)
    assert paper[:, :100].mean() > 250 and paper[:, -100:].mean() > 250


# --- the gate: what a PDF's own text may confirm

def healed(record_field: str, seen: str, layer: str, first: tuple[str | None, float], proofs=None):
    """One field of a PDF: `first` is what OCR took for it, `seen` what OCR reads at the place, `layer` the PDF's own words there."""
    from datetime import date

    from app.derived import ensure_derived
    from app.heal import HealLimits, heal_document
    from app.schema import Attempt, DocumentResult, FieldRecord, FieldStatus

    text, conf = first
    record = FieldRecord(
        field=record_field, original_value=text, final_value=None, status=FieldStatus.NOT_RECOVERABLE, reason="Awaiting healing",
        recovery_history=[Attempt(attempt=1, method="ocr", result=text, confidence=conf)] if text else [],
    )
    today = date(2026, 1, 1)
    doc = ensure_derived(DocumentResult(id="x", filename="a.pdf", fields=[record], rule_results=[], validated_on="2026-01-01"), today)
    done = heal_document(doc, np.full((400, 900, 3), 255, np.uint8), words=page(seen), text_words=page(layer), vision=None,
                         limits=HealLimits(), today=today, proofs=proofs)
    return next(f for f in done.fields if f.field == record_field)


def test_the_text_layer_counts_when_the_page_shows_the_same():
    assert healed("total", "Total 4.11", "Total 4.11", (None, 0)).final_value == "4.11"


def test_a_covered_total_is_never_the_value():
    """The forged page shows 91,800.00 over a hidden 11,800.00, and even the amount in words still fits the hidden one."""
    got = healed("total", "Total 91,800.00", "Total 11,800.00", (None, 0), {Decimal("11800.00"): "agreement: the amount in words says 11800"})
    assert got.final_value is None


def test_a_faint_date_needs_a_second_reading():
    assert healed("date", "Date 20/03/2014", "Nothing here", ("20/03/2014", 0.2)).final_value is None
    assert healed("date", "Date 20/03/2014", "Date 20/03/2014", ("20/03/2014", 0.2)).final_value == "20/03/2014"
