"""Cost of goods sold, gross and net profit, departments. The expected figures were worked out by hand."""

from datetime import date
from decimal import Decimal as D

import pytest

from app.business import judge
from app.products import Catalogue
from app.profit import build
from docfactory import make_client
from test_business import PROFILE, make

TODAY = date(2026, 12, 23)


def deal(section, day, *items, number=None, kind="invoice", extra="0"):
    """items: (name, quantity, value) or (name, quantity, value, unit)."""
    deal.n += 1
    total = sum((D(i[2]) for i in items), D(0)) + D(extra)
    return make(id=f"{deal.n:032x}", number=number or f"N{deal.n}", section=section, date=day, kind=kind, tax="0", total=str(total),
                seller="S", seller_gstin=None, items=tuple((i[0], i[1], i[3] if len(i) > 3 else None, i[2]) for i in items))


deal.n = 0


def products(**departments):
    return Catalogue([(f"{i:032x}", {"name": n.replace("_", " "), "department": d[0], "use": d[1] if len(d) > 1 else "stock", "keys": [n.replace("_", " ").lower()]})
                      for i, (n, d) in enumerate(departments.items())])


def report(entries, catalogue=None, expenses=(), year=2026):
    return build(judge(entries, PROFILE), catalogue or Catalogue([]), [(str(i), e) for i, e in enumerate(expenses)], PROFILE, year, TODAY)


def test_the_shirt_example_is_a_profit_not_a_loss():
    """100 shirts bought for 50,000 and 40 of them sold for 32,000: 12,000 profit, not an 18,000 loss."""
    r = report([deal("purchase", "2026-05-01", ("Shirt", "100", "50000")), deal("sale", "2026-06-10", ("Shirt", "40", "32000"))])
    assert (r["sales"], r["cost"], r["gross_profit"], r["net_profit"]) == ("32000.00", "20000.00", "12000.00", "12000.00")
    assert r["unknown"] == []


def test_the_cost_is_the_average_of_the_stock_in_hand_on_that_day():
    entries = [
        deal("purchase", "2026-05-01", ("Rice", "10", "1000")),  # 100 each
        deal("sale", "2026-05-05", ("Rice", "4", "600")),  # cost 400; 6 left worth 600
        deal("purchase", "2026-05-10", ("Rice", "6", "1200")),  # 200 each: 12 worth 1,800 = 150 each
        deal("sale", "2026-05-20", ("Rice", "2", "500")),  # cost 300
    ]
    assert report(entries)["gross_profit"] == "400.00"  # 1,100 - 700


def test_goods_bought_later_never_set_the_cost_of_an_earlier_sale():
    r = report([deal("sale", "2026-05-01", ("Rice", "1", "100")), deal("purchase", "2026-05-02", ("Rice", "1", "60"))])
    assert r["gross_profit"] is None and r["net_profit"] is None
    assert r["unknown"] == [{"name": "Rice", "reason": "No purchase of it was found before the sale", "sales": "100.00"}]


def test_selling_more_than_was_bought_counts_only_the_part_that_was():
    r = report([deal("purchase", "2026-05-01", ("Rice", "3", "300")), deal("sale", "2026-05-02", ("Rice", "4", "800"))])
    assert (r["known_sales"], r["cost"], r["gross_profit"], r["net_profit"]) == ("600.00", "300.00", "300.00", None)
    assert r["unknown"] == [{"name": "Rice", "reason": "More was sold than was bought", "sales": "200.00"}]


def test_returns_go_back_at_cost():
    entries = [
        deal("purchase", "2026-05-01", ("Fan", "10", "10000")), deal("sale", "2026-05-02", ("Fan", "5", "7500")),
        deal("sale", "2026-05-03", ("Fan", "1", "1500"), kind="credit_note"),  # one comes back
        deal("purchase", "2026-05-04", ("Fan", "2", "2000"), kind="credit_note"),  # two go back to the supplier
        deal("sale", "2026-05-05", ("Fan", "4", "6000")),  # exactly the 4 that are left
    ]
    r = report(entries)
    assert (r["sales"], r["cost"], r["gross_profit"], r["unknown"]) == ("12000.00", "8000.00", "4000.00", [])


@pytest.mark.parametrize("bought, sold, reason", [
    (("Rice", "10", "1000", "bags"), ("Rice", "5", "900", "kg"), "It is bought in bags and sold in kg"),
    (("Rice", "10", "1000"), ("Rice", None, "900"), "The quantity sold is not known"),
])
def test_a_cost_that_is_not_certain_is_named(bought, sold, reason):
    r = report([deal("purchase", "2026-05-01", bought), deal("sale", "2026-05-02", sold)])
    assert r["unknown"][0]["reason"] == reason and r["gross_profit"] is None


def test_one_unit_written_two_ways_is_one_unit():
    r = report([deal("purchase", "2026-05-01", ("Rice", "10", "1000", "bags")), deal("sale", "2026-05-02", ("Rice", "5", "900", "bag"))])
    assert r["gross_profit"] == "400.00"


def test_expenses_services_and_own_use():
    catalogue = products(Repair=("Services", "service"), Paper=(None, "own_use"))
    entries = [deal("sale", "2026-05-02", ("Repair", None, "1000")), deal("purchase", "2026-05-03", ("Paper", "2", "150"))]
    spent = [{"date": "2026-05-31", "category": "Rent", "amount": "400.00", "note": ""}, {"date": "2026-03-31", "category": "Rent", "amount": "999.00", "note": ""}]
    r = report(entries, catalogue, spent)
    assert (r["gross_profit"], r["expenses"], r["net_profit"]) == ("1000.00", "550.00", "450.00")
    assert r["expense_categories"] == [{"category": "Rent", "amount": "400.00"}, {"category": "Bought for own use", "amount": "150.00"}]


def test_departments_add_up_to_the_sales_and_show_what_rises_and_falls():
    catalogue = products(Rice=("Grocery",), Oil=("Grocery",), Fan=("Electrical",))
    entries = [
        deal("sale", "2026-10-05", ("Rice", "1", "1000"), ("Fan", "1", "500")),
        deal("sale", "2026-11-05", ("Rice", "1", "600"), ("Oil", "1", "200"), ("Fan", "1", "700"), extra="50"),  # 50 delivery
        deal("sale", "2026-11-06", ("Soap", "1", "80")), deal("sale", "2026-12-06", ("Rice", "1", "9")),  # December is not over
        make(id="f" * 32, number="Z", date="2026-11-07", tax="0", total="300"),  # no item list
    ]
    r = report(entries, catalogue)
    table = {d["name"]: d for d in r["departments"]}
    assert [d["name"] for d in r["departments"]] == ["Grocery", "Electrical", "No department", "Delivery and other charges", "Invoices without an item list"]
    assert table["Grocery"]["sales"] == "1809.00" and table["Grocery"]["change"]["previous_month"] == "-20.0"  # 1000 -> 800
    assert table["Electrical"]["change"]["previous_month"] == "40.0" and r["latest_month"] == "2026-11"
    assert sum(D(d["sales"]) for d in r["departments"]) == D(r["sales"]) == D("3439")
    assert table["Grocery"]["months"][6:9] == ["1000.00", "800.00", "9.00"]
    assert [p["name"] for p in r["products"]][:2] == ["Rice", "Fan"]


def test_last_years_stock_has_its_cost_this_year():
    r = report([deal("purchase", "2026-03-20", ("Rice", "10", "1000")), deal("sale", "2026-04-02", ("Rice", "5", "700"))])
    assert r["gross_profit"] == "200.00"


def test_an_empty_year():
    r = report([])
    assert (r["sales"], r["gross_profit"], r["net_profit"], r["departments"]) == ("0.00", None, None, [])


def test_expenses_over_the_api(tmp_path):
    client, app = make_client(tmp_path)
    ok = {"date": "2026-05-31", "category": " Rent ", "amount": "12000.5", "note": "May"}
    made = client.post("/api/business/expenses", json=ok)
    assert made.status_code == 201 and made.json()["amount"] == "12000.50" and made.json()["category"] == "Rent"
    for bad in ({"amount": "0"}, {"amount": "-5"}, {"amount": "1.234"}, {"date": "31-05-2026"}, {"category": ""}, {"amount": "NaN"}, {"x": 1}):
        assert client.post("/api/business/expenses", json={**ok, **bad}).status_code == 422, bad
    assert [e["note"] for e in client.get("/api/business/expenses").json()] == ["May"]
    assert client.get("/api/business/profit", params={"year": 2026}).json()["expenses"] == "12000.50"
    from fastapi.testclient import TestClient
    assert TestClient(app).delete(f"/api/business/expenses/{made.json()['id']}").status_code == 404
    assert client.delete(f"/api/business/expenses/{made.json()['id']}").status_code == 204
    assert client.get("/api/business/expenses").json() == []
