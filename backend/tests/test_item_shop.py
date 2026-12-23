"""From pictures of invoices to the profit: the whole road, on the hand-added shop of item_shop.py."""

import pytest

import item_shop as shop
from docfactory import make_client


@pytest.fixture(scope="module")
def client(tmp_path_factory):
    client, _ = make_client(tmp_path_factory.mktemp("shop"))
    client.put("/api/business/profile", json=__import__("business_set").PROFILE)
    for bill in shop.BILLS:
        sent = client.post("/api/documents", files={"file": (bill.file, bill.render())}, data={"section": bill.section})
        assert sent.status_code in (200, 201, 202), sent.text
    return client


def rows(client):
    return {p["name"]: p for p in client.get("/api/business/products").json()["products"]}


def test_every_line_is_read(client):
    docs = {d["filename"]: d["id"] for d in client.get("/api/documents").json()}
    for bill in shop.BILLS:
        doc = client.get(f"/api/documents/{docs[bill.file]}").json()
        assert [(i["name"], i["quantity"], i["net"]) for i in doc["items"]] == [(n, str(q), f"{q * r}.00") for n, q, r in bill.items], bill.file


def test_the_agreed_example_and_the_whole_profit(client):
    found = rows(client)
    before = client.get("/api/business/profit?year=2026").json()
    assert before["net_profit"] is None  # the shirts were bought under another name: not known, never guessed
    assert [u["name"] for u in before["unknown"]] == ["Mens Cotton Shirt"]

    pair = next(p for p in found.values() if p["suggestion"])
    assert {pair["name"], pair["suggestion"]["name"]} == {"Cotton Shirt", "Mens Cotton Shirt"}
    client.put("/api/business/products", json={"keys": [pair["key"], pair["suggestion"]["key"]], "name": "Cotton Shirt", "department": "Clothing"})
    for name, department in shop.DEPARTMENTS.items():
        if name != "Cotton Shirt":
            client.put("/api/business/products", json={"keys": [found[name]["key"]], "name": name, "department": department})
    for day, category, amount in shop.EXPENSES:
        client.post("/api/business/expenses", json={"date": day, "category": category, "amount": amount, "note": ""})

    profit = client.get("/api/business/profit?year=2026").json()
    assert (profit["sales"], profit["cost"], profit["gross_profit"], profit["net_profit"]) == (shop.SALES, shop.COST, shop.GROSS, shop.NET)
    assert {d["name"]: (d["sales"], d["profit"]) for d in profit["departments"]} == shop.BY_DEPARTMENT
    assert profit["unknown"] == []
    # the same sales as the business report: two pages of one application never disagree
    assert client.get("/api/business/report?year=2026").json()["totals"]["sales"]["net"] == shop.SALES


def test_the_explanation_names_the_cause(client):
    said = " ".join(s["text"] for s in client.get("/api/business/insights?year=2026").json()["sentences"])
    assert "Sales in November 2026 were ₹26,300, down 63.5% on the month before (₹72,000 in October 2026)." in said
    assert "Clothing: from ₹32,000 to ₹0" in said
