"""Profit and loss by month and by year. The expected figures were worked out by hand."""

import csv
import io
from datetime import date
from decimal import Decimal as D

import pymupdf
import pytest

from app.business import build_report, judge
from app.products import Catalogue
from app.profit import build
from docfactory import make_client, store_doc, verified
from test_business import PROFILE, SET, make

TODAY = date(2026, 12, 23)


def deal(section, day, *items, number=None, kind="invoice", extra="0"):
    """items: (name, quantity, value) or (name, quantity, value, unit)."""
    deal.n += 1
    total = sum((D(i[2]) for i in items), D(0)) + D(extra)
    return make(id=f"{deal.n:032x}", number=number or f"N{deal.n}", section=section, date=day, kind=kind, tax="0", total=str(total),
                seller="S", seller_gstin=None, items=tuple((i[0], i[1], i[3] if len(i) > 3 else None, i[2]) for i in items))


deal.n = 0


def report(entries, catalogue=None, expenses=(), year=2026):
    return build(judge(entries, PROFILE), catalogue or Catalogue([]), [(str(i), e) for i, e in enumerate(expenses)], PROFILE, year, TODAY)


def line(row):
    return tuple(row[k] for k in ("sales", "purchases", "stock", "expenses", "profit"))


def month(r, iso):
    return line(next(m for m in r["months"] if m["month"] == iso))


def test_the_shirt_example_is_a_profit_not_a_loss():
    """100 shirts bought for 50,000 and 40 of them sold for 32,000: 12,000 profit, not an 18,000 loss."""
    r = report([deal("purchase", "2026-05-01", ("Shirt", "100", "50000")), deal("sale", "2026-06-10", ("Shirt", "40", "32000"))])
    assert line(r["totals"]) == ("32000.00", "50000.00", "30000.00", "0.00", "12000.00")
    assert month(r, "2026-05") == ("0.00", "50000.00", "50000.00", "0.00", "0.00")  # buying stock is not a loss
    assert month(r, "2026-06") == ("32000.00", "0.00", "-20000.00", "0.00", "12000.00")


def test_every_sale_and_purchase_is_in_it_with_or_without_an_item_list():
    """The 25 invoices of business_set have no item lists: 159,000 sold less 61,500 bought, and 14,000 less 6,000 a year before."""
    r, business = report(SET), build_report(SET, PROFILE, 2026, TODAY)
    assert line(r["totals"]) == ("159000.00", "61500.00", "0.00", "0.00", "97500.00")
    assert (r["totals"]["sales"], r["totals"]["purchases"]) == (business["totals"]["sales"]["net"], business["totals"]["purchases"]["net"])
    assert [(y["label"], y["profit"]) for y in r["years"]] == [("2026-27", "97500.00"), ("2025-26", "8000.00")]


def test_the_months_add_up_to_the_year():
    entries = [
        deal("purchase", "2026-04-05", ("Rice", "3", "100")),  # a third of 100 is rounded, and still nothing gets lost
        deal("sale", "2026-05-05", ("Rice", "1", "50")), deal("sale", "2026-06-05", ("Rice", "1", "50")), deal("sale", "2026-07-05", ("Rice", "1", "50")),
    ]
    r = report(entries, expenses=[{"date": "2026-06-30", "category": "Rent", "amount": "10.00", "note": ""}])
    for key in ("sales", "purchases", "stock", "expenses", "profit"):
        assert sum(D(m[key]) for m in r["months"]) == D(r["totals"][key]), key
    assert r["totals"]["profit"] == "40.00"  # 150 - 100 - 10


def test_a_loss_is_a_loss():
    r = report([deal("purchase", "2026-05-01", ("Rice", "10", "1000")), deal("sale", "2026-06-10", ("Rice", "10", "700"))],
               expenses=[{"date": "2026-06-30", "category": "Rent", "amount": "400.00", "note": ""}, {"date": "2026-03-31", "category": "Rent", "amount": "999.00", "note": ""}])
    assert line(r["totals"]) == ("700.00", "1000.00", "0.00", "400.00", "-700.00")
    assert r["expense_categories"] == [{"category": "Rent", "amount": "400.00"}]
    assert [(y["label"], y["profit"]) for y in r["years"]] == [("2026-27", "-700.00"), ("2025-26", "-999.00")]


def test_unsold_stock_is_worth_its_average_cost():
    entries = [
        deal("purchase", "2026-05-01", ("Rice", "10", "1000")),  # 100 each
        deal("sale", "2026-05-05", ("Rice", "4", "600")),  # 6 left worth 600
        deal("purchase", "2026-05-10", ("Rice", "6", "1200")),  # 200 each: 12 worth 1,800 = 150 each
        deal("sale", "2026-05-20", ("Rice", "2", "500")),  # 10 left worth 1,500
    ]
    assert line(report(entries)["totals"]) == ("1100.00", "2200.00", "1500.00", "0.00", "400.00")


def test_goods_never_sold_are_a_cost_and_are_named():
    """An office chair, packing paper or goods sold under another name: VERIX cannot prove that they are still for sale."""
    r = report([deal("purchase", "2026-05-01", ("Office Chair", "2", "8000"), ("Rice", "1", "100")), deal("sale", "2026-06-01", ("Rice", "1", "150"))])
    assert line(r["totals"]) == ("150.00", "8100.00", "0.00", "0.00", "-7950.00")
    assert r["never_sold"] == [{"name": "Office Chair", "value": "8000.00"}]


def test_a_bill_dated_after_the_sale_pays_for_it():
    r = report([deal("sale", "2026-05-01", ("Rice", "1", "100")), deal("purchase", "2026-05-02", ("Rice", "3", "180"))])
    assert line(r["totals"]) == ("100.00", "180.00", "120.00", "0.00", "40.00") and r["short"] == []


def test_selling_more_than_was_bought_is_named():
    r = report([deal("purchase", "2026-05-01", ("Rice", "3", "300")), deal("sale", "2026-05-02", ("Rice", "4", "800"))])
    assert line(r["totals"]) == ("800.00", "300.00", "0.00", "0.00", "500.00") and r["short"] == ["Rice"]


def test_returns_go_back_at_cost():
    entries = [
        deal("purchase", "2026-05-01", ("Fan", "10", "10000")), deal("sale", "2026-05-02", ("Fan", "5", "7500")),
        deal("sale", "2026-05-03", ("Fan", "1", "1500"), kind="credit_note"),  # one comes back
        deal("purchase", "2026-05-04", ("Fan", "2", "2000"), kind="credit_note"),  # two go back to the supplier
        deal("sale", "2026-05-05", ("Fan", "3", "4500")),  # one is left
    ]
    assert line(report(entries)["totals"]) == ("10500.00", "8000.00", "1000.00", "0.00", "3500.00")


@pytest.mark.parametrize("bought, sold", [
    (("Rice", "10", "1000", "bags"), ("Rice", "5", "900", "kg")), (("Rice", "10", "1000"), ("Rice", None, "900")),
])
def test_stock_that_cannot_be_counted_is_not_claimed(bought, sold):
    r = report([deal("purchase", "2026-05-01", bought), deal("sale", "2026-05-02", sold)])
    assert line(r["totals"]) == ("900.00", "1000.00", "0.00", "0.00", "-100.00") and r["unclear"] == ["Rice"]


def test_goods_without_any_quantity_are_not_worth_a_note():
    r = report([deal("purchase", "2026-05-01", ("Goods as ordered", None, "1000")), deal("sale", "2026-05-02", ("Goods as ordered", None, "1500"))])
    assert r["totals"]["profit"] == "500.00" and r["unclear"] == []


def test_one_unit_written_two_ways_is_one_unit():
    r = report([deal("purchase", "2026-05-01", ("Rice", "10", "1000", "bags")), deal("sale", "2026-05-02", ("Rice", "5", "900", "bag"))])
    assert r["totals"]["profit"] == "400.00"


def test_last_years_stock_is_this_years_cost():
    entries = [deal("purchase", "2026-03-20", ("Rice", "10", "1000")), deal("sale", "2026-04-02", ("Rice", "5", "700"))]
    r = report(entries)
    assert line(r["totals"]) == ("700.00", "0.00", "-500.00", "0.00", "200.00")
    assert [(y["label"], y["profit"]) for y in r["years"]] == [("2026-27", "200.00"), ("2025-26", "0.00")]


def test_sales_of_a_product_by_month():
    r = report([deal("sale", "2026-10-05", ("Rice", "1", "1000"), ("Fan", "1", "500")), deal("sale", "2026-11-05", ("Rice", "1", "600"), extra="50")])
    assert [(p["name"], p["sales"]) for p in r["products"]] == [("Rice", "1600.00"), ("Fan", "500.00")]
    assert r["products"][0]["months"][6:8] == ["1000.00", "600.00"] and r["latest_month"] == "2026-11"


def test_an_empty_year():
    r = report([])
    assert line(r["totals"]) == ("0.00",) * 5 and r["products"] == [] and [y["label"] for y in r["years"]] == ["2026-27"]


def test_the_report_downloads(tmp_path):
    client, app = make_client(tmp_path)
    client.put("/api/business/profile", json={**PROFILE, "name": "Asha <b>Traders</b> & Co"})
    for section, value in (("sale", "900.00"), ("purchase", "1000.00")):
        store_doc(client, app, [verified("invoice_number", section), verified("date", "09-05-2026"), verified("tax", "0.00"), verified("total", value)], section=section, currency="INR")
    answer = client.get("/api/business/profit/export", params={"format": "csv", "year": 2026})
    assert answer.headers["content-disposition"] == 'attachment; filename="verix-profit-and-loss-2026-27.csv"'
    rows = {r["period"]: r for r in csv.DictReader(io.StringIO(answer.text))}
    assert rows["May 2026"]["profit_or_loss"] == rows["Year 2026-27"]["profit_or_loss"] == "-100.00"
    pdf = client.get("/api/business/profit/export", params={"format": "pdf", "year": 2026})
    assert pdf.headers["content-type"] == "application/pdf"
    text = "".join(page.get_text() for page in pymupdf.open(stream=pdf.content))
    assert "Asha <b>Traders</b> & Co" in text and "Loss" in text and "May 2026" in text
    assert client.get("/api/business/profit/export", params={"format": "exe"}).status_code == 400
    store_doc(client, app, [verified("total", "5.00")], section="sale", currency="INR")  # no date: in no figure
    assert client.get("/api/business/profit", params={"year": 2026}).json()["left_out"] == 1


def test_expenses_over_the_api(tmp_path):
    client, app = make_client(tmp_path)
    ok = {"date": "2026-05-31", "category": " Rent ", "amount": "12000.5", "note": "May"}
    made = client.post("/api/business/expenses", json=ok)
    assert made.status_code == 201 and made.json()["amount"] == "12000.50" and made.json()["category"] == "Rent"
    for bad in ({"amount": "0"}, {"amount": "-5"}, {"amount": "1.234"}, {"date": "31-05-2026"}, {"category": ""}, {"amount": "NaN"}, {"x": 1}):
        assert client.post("/api/business/expenses", json={**ok, **bad}).status_code == 422, bad
    assert [e["note"] for e in client.get("/api/business/expenses").json()] == ["May"]
    assert client.get("/api/business/profit", params={"year": 2026}).json()["totals"]["expenses"] == "12000.50"
    from fastapi.testclient import TestClient
    assert TestClient(app).delete(f"/api/business/expenses/{made.json()['id']}").status_code == 404
    assert client.delete(f"/api/business/expenses/{made.json()['id']}").status_code == 204
    assert client.get("/api/business/expenses").json() == []
