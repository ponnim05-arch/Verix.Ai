"""Which invoices count, and the monthly and annual figures. The expected sums were added up by hand from
business_set.INVOICES (shown next to each), not taken from the code."""

from datetime import date
from decimal import Decimal as D

import pytest

from app.business import Entry, build_report, judge
from business_set import INVOICES, PROFILE, SHOP, SHOP_GSTIN

TODAY = date(2026, 12, 23)
KINDS = {"CREDIT NOTE": "credit_note", "PROFORMA INVOICE": "proforma"}


def entry_of(i, invoice):
    day = "-".join(reversed(invoice.date.split("-"))) if invoice.date else None
    return Entry(
        id=f"{i:032x}", filename=invoice.file, created_at=f"2026-12-20T10:{i:02}:00Z", processing="done",
        section=invoice.section, kind=KINDS.get(invoice.title, "invoice"), currency="USD" if "USD" in invoice.sign else "INR",
        content_hash=f"{i:064x}", number=invoice.number, date=day, seller=invoice.seller[0],
        seller_gstin=invoice.seller[1] or None, buyer=invoice.buyer, tax=str(invoice.tax), total=str(invoice.total),
    )


SET = [entry_of(i, inv) for i, inv in enumerate(INVOICES)]


def make(**over):
    base = dict(id="1" * 32, filename="one.png", created_at="2026-05-01T10:00:00Z", processing="done", section="sale",
                kind="invoice", currency="INR", content_hash=None, number="A-1", date="2026-05-01", seller=SHOP,
                seller_gstin=SHOP_GSTIN, buyer="Lotus Hotel", tax="18.00", total="118.00")
    return Entry(**{**base, **over})


def test_the_whole_set():
    report = build_report(SET, PROFILE, 2026, TODAY)
    months = {m["month"]: m for m in report["months"]}
    assert [m["month"] for m in report["months"]] == [
        "2026-04", "2026-05", "2026-06", "2026-07", "2026-08", "2026-09", "2026-10", "2026-11", "2026-12",
        "2027-01", "2027-02", "2027-03"]
    sales = {k: (m["sales"]["net"], m["sales"]["tax"], m["sales"]["count"]) for k, m in months.items() if m["sales"]["count"]}
    assert sales == {
        "2026-04": ("20500.00", "3690.00", 2),  # 8000 + 12500; 1440 + 2250
        "2026-05": ("22000.00", "3960.00", 1),
        "2026-06": ("15000.00", "1800.00", 1),
        "2026-07": ("18000.00", "3240.00", 1),
        "2026-08": ("12500.00", "625.00", 2),  # 9500 + 3000 (counted, with a warning); 475 + 150
        "2026-09": ("30000.00", "5400.00", 1),  # once, not twice
        "2026-10": ("26000.00", "4680.00", 1),
        "2026-11": ("15000.00", "2700.00", 2),  # 20000 - 5000 returned; 3600 - 900
    }
    purchases = {k: (m["purchases"]["net"], m["purchases"]["tax"]) for k, m in months.items() if m["purchases"]["count"]}
    assert purchases == {
        "2026-04": ("9000.00", "450.00"), "2026-05": ("14000.00", "700.00"), "2026-07": ("11000.00", "550.00"),
        "2026-09": ("16000.00", "800.00"),
        "2026-11": ("11500.00", "500.00"),  # 12000 - 2000 sent back + 1500 without tax; 600 - 100
    }
    assert report["totals"]["sales"]["net"] == "159000.00" and report["totals"]["sales"]["tax"] == "26095.00"
    assert report["totals"]["purchases"]["net"] == "61500.00" and report["totals"]["purchases"]["tax"] == "3000.00"
    assert report["totals"]["difference"] == "97500.00" and report["totals"]["tax_difference"] == "23095.00"
    assert report["previous_year"]["label"] == "2025-26"
    assert report["previous_year"]["sales"]["net"] == "14000.00" and report["previous_year"]["purchases"]["net"] == "6000.00"
    assert (report["label"], report["years"], report["currency"]) == ("2026-27", [2026, 2025], "INR")


def test_what_is_left_out_is_listed_with_its_reason():
    report = build_report(SET, PROFILE, 2026, TODAY)
    reasons = {x["filename"]: x["reason"] for x in report["left_out"]}
    assert reasons == {
        "x1.png": "The same invoice as s09.png",
        "x2.png": "A proforma invoice or quotation is not a sale or purchase yet",
        "x3.png": "The amounts are in USD and this report is in INR",
        "x4.png": "The invoice date could not be read",
    }
    assert {w["filename"]: w["warning"] for w in report["warnings"]} == {
        "w1.png": "The buyer on this invoice is you. Is it a purchase?"}


def test_every_counted_invoice_is_in_exactly_one_figure():
    ids = [i for year in (2025, 2026) for m in build_report(SET, PROFILE, year, TODAY)["months"]
           for side in ("sales", "purchases") for i in m[side]["ids"]]
    counted = [e.id for e, inv in zip(SET, INVOICES) if inv.why is None]
    assert sorted(ids) == sorted(counted)


def test_the_financial_year_turns_on_the_first_of_april():
    entries = [make(id="1" * 32, date="2026-03-31", number="A"), make(id="2" * 32, date="2026-04-01", number="B")]
    assert build_report(entries, PROFILE, 2025, TODAY)["totals"]["sales"]["count"] == 1
    assert build_report(entries, PROFILE, 2026, TODAY)["totals"]["sales"]["count"] == 1
    calendar = build_report(entries, {**PROFILE, "year_start_month": 1}, 2026, TODAY)
    assert calendar["label"] == "2026" and calendar["totals"]["sales"]["count"] == 2


def test_changes_compare_complete_months_only():
    months = {m["month"]: m for m in build_report(SET, PROFILE, 2026, TODAY)["months"]}
    assert months["2026-11"]["sales"]["change"] == {"previous_month": "-42.3", "last_year": "50.0"}  # 26000, 10000 -> 15000
    assert months["2026-11"]["purchases"]["change"] == {"previous_month": None, "last_year": "91.7"}  # nothing in October
    assert months["2026-04"]["sales"]["change"]["previous_month"] == "412.5"  # March (the year before) had 4000
    during = {m["month"]: m for m in build_report(SET, PROFILE, 2026, date(2026, 11, 28))["months"]}
    assert during["2026-11"]["state"] == "current" and during["2026-11"]["sales"]["change"]["previous_month"] is None
    assert [during[k]["state"] for k in ("2026-10", "2026-12")] == ["past", "future"]


def test_a_month_with_only_a_return_is_negative():
    report = build_report([make(kind="credit_note")], PROFILE, 2026, TODAY)
    assert report["totals"]["sales"]["net"] == "-100.00" and report["totals"]["difference"] == "-100.00"


@pytest.mark.parametrize("over, reason", [
    ({"processing": "queued", "total": None}, "Still being read"),
    ({"processing": "failed"}, "The document could not be read"),
    ({"section": None}, "Not sorted into sales or purchases"),
    ({"kind": "debit_note"}, "A debit note can raise or lower an amount, so it is not counted"),
    ({"total": None}, "The total could not be read"),
    ({"tax": None}, "The tax could not be read, so the amount before tax is not known"),  # never a zero tax
    ({"tax": "200.00"}, "The tax read is larger than the total"),
    ({"currency": "mixed"}, "The page shows more than one currency"),
    ({"date": None}, "The invoice date could not be read"),
    ({"currency": None}, None),  # no sign on the page: taken as the business's own currency
    ({"tax": "0", "total": "1500.00"}, None),  # a bill that prints no tax
])
def test_reasons(over, reason):
    [judged] = judge([make(**over)], PROFILE)
    assert judged.reason == reason


def duplicates(*entries):
    return [j.duplicate_of for j in judge(list(entries), PROFILE)]


def test_duplicates():
    first, again = make(id="1" * 32), make(id="2" * 32, filename="again.png")
    assert duplicates(first, again) == [None, first.id]
    assert duplicates(first, make(id="2" * 32, number="a 1")) == [None, first.id]  # A-1 written another way
    assert duplicates(first, make(id="2" * 32, number="A-2")) == [None, None]
    assert duplicates(first, make(id="2" * 32, date="2026-05-02")) == [None, None]
    assert duplicates(first, make(id="2" * 32, kind="credit_note")) == [None, None]
    assert duplicates(make(number=None), make(id="2" * 32, number=None)) == [None, None]  # no number: not certain


def test_the_same_file_is_one_invoice_even_in_both_sections():
    one = make(number=None, content_hash="h" * 64)
    assert duplicates(one, make(id="2" * 32, number=None, content_hash="h" * 64, section="purchase")) == [None, one.id]


def test_two_suppliers_with_the_same_number_and_amount_are_two_invoices():
    a = make(section="purchase", seller="Salem Rice Mill", seller_gstin=None)
    assert duplicates(a, make(id="2" * 32, section="purchase", seller="Kovai Oil Depot", seller_gstin=None)) == [None, None]
    assert duplicates(a, make(id="2" * 32, section="purchase", seller="SALEM RICE MILL PVT LTD", seller_gstin=None)) == [None, a.id]


def test_a_better_scan_counts_when_the_first_one_could_not():
    poor, good = make(tax=None), make(id="2" * 32)
    assert [(j.reason is None) for j in judge([poor, good], PROFILE)] == [False, True]


def test_the_same_number_with_another_amount_is_counted_and_pointed_out():
    [_, second] = judge([make(), make(id="2" * 32, total="236.00", tax="36.00")], PROFILE)
    assert second.reason is None
    assert second.warning == "one.png has the same invoice number but a different amount"


@pytest.mark.parametrize("over, warning", [
    ({}, None),
    ({"seller": "Asha Tradrs"}, None),  # the GSTIN is yours: a misread name is no reason to warn
    ({"seller": "Kovai Oil Depot", "seller_gstin": "33AACCK7711M1ZX"}, "The seller on this invoice is Kovai Oil Depot, not you"),
    ({"seller": "Kovai Oil Depot", "seller_gstin": None, "buyer": SHOP}, "The buyer on this invoice is you. Is it a purchase?"),
    ({"seller": None, "seller_gstin": None}, None),
    ({"section": "purchase"}, "The seller on this invoice is you. Is it a sale?"),
    ({"section": "purchase", "seller": "Salem Rice Mill", "seller_gstin": None, "buyer": SHOP}, None),
])
def test_the_wrong_section_is_pointed_out_never_moved(over, warning):
    [judged] = judge([make(**over)], PROFILE)
    assert judged.warning == warning and judged.reason is None


def test_without_a_profile_it_is_rupees_from_april_and_no_section_warnings():
    report = build_report([make(section="purchase")], None, None, TODAY)
    assert (report["currency"], report["label"], report["warnings"]) == ("INR", "2026-27", [])


def test_the_year_shown_first_is_the_newest_with_invoices():
    assert build_report([make(date="2024-05-01")], PROFILE, None, TODAY)["year"] == 2024
    assert build_report([], PROFILE, None, TODAY)["year"] == 2026


def test_paise_add_up_exactly():
    entries = [make(id=f"{i:032x}", number=f"N{i}", tax="0", total="0.10") for i in range(1000)]
    assert D(build_report(entries, PROFILE, 2026, TODAY)["totals"]["sales"]["net"]) == D("100.00")
