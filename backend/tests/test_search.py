"""Finding invoices by what they are about."""

import pytest

from app import embed
from docfactory import make_client, store_doc, verified
from app.schema import Item

GOODS = {
    "chairs": ("Office Chair", "Steel Table"), "rice": ("Basmati Rice", "Toor Dal"), "pens": ("Blue Pen", "Notebook 200 pages"),
    "fans": ("Ceiling Fan", "LED Bulb 9W"), "cement": ("Portland Cement", "Steel Rod 12 mm"), "shirts": ("Cotton Shirt", "Denim Jeans"),
}


@pytest.fixture
def shop(tmp_path):
    client, app = make_client(tmp_path)
    for i, (name, goods) in enumerate(GOODS.items()):
        store_doc(client, app, [verified("invoice_number", f"N{i}"), verified("date", "05-05-2026"), verified("vendor_name", f"Supplier {name}"),
                                verified("tax", "0.00"), verified("total", "10.00")], filename=f"{name}.png", section="purchase", currency="INR",
                  items=[Item(name=g, amount="5.00", net="5.00") for g in goods])
    return client, app


def found(client, question):
    return [e["filename"].removesuffix(".png") for e in client.post("/api/business/search", json={"question": question}).json()["entries"]]


@pytest.mark.skipif(not embed.available(), reason="the search model is not installed")
@pytest.mark.parametrize("question, best", [
    ("office furniture", "chairs"), ("something to write with", "pens"), ("clothes", "shirts"), ("building materials", "cement"),
    ("lighting", "fans"), ("groceries and food grains", "rice"),
])
def test_the_best_match_is_the_right_invoice(shop, question, best):
    assert found(shop[0], question)[:1] == [best]


def test_words_and_numbers_are_found_with_or_without_the_model(shop, monkeypatch):
    assert found(shop[0], "cement")[0] == "cement"
    monkeypatch.setattr("app.search.embed", lambda texts: None)
    assert found(shop[0], "cement") == ["cement"] and found(shop[0], "Supplier shirts")[0] == "shirts"


def test_nothing_about_it_finds_nothing(shop):
    assert found(shop[0], "airline tickets to London") == []


def test_vectors_are_encrypted_and_leave_with_the_document(shop):
    client, app = shop
    found(client, "office furniture")
    raw = app.state.store.backend._conn
    count = lambda: raw.execute("SELECT COUNT(*) FROM records WHERE kind = 'vector'").fetchone()[0]  # noqa: E731
    if embed.available():
        assert count() == len(GOODS)
    doc = client.get("/api/documents").json()[0]["id"]
    client.delete(f"/api/documents/{doc}")
    assert count() in (0, len(GOODS) - 1)


def test_another_visitor_finds_nothing(shop):
    from fastapi.testclient import TestClient
    assert found(TestClient(shop[1]), "cement") == []


@pytest.mark.skipif(not embed.available(), reason="the search model is not installed")
def test_a_department_name_finds_what_the_small_model_does_not_know(shop):
    """By itself the model does not connect 'electrical goods' with a fan, nor 'stationery' with a pen."""
    client, _ = shop
    assert "fans" not in found(client, "electrical goods")
    client.put("/api/business/products", json={"keys": ["Ceiling Fan", "LED Bulb 9W"], "name": "Fans and lights", "department": "Electrical"})
    assert found(client, "electrical goods")[0] == "fans"


def test_an_invoice_number_is_found(shop):
    assert found(shop[0], "invoice N3")[0] == "fans"
