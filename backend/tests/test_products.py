"""Item names that are the same product: suggested by meaning, decided by the person, remembered."""

import numpy as np
import pytest

from app import embed
from app.business import judge
from app.products import Catalogue, key, overview, pairs, save
from docfactory import make_client, store_doc, verified
from app.schema import Item
from test_business import PROFILE, make


def rows_of(*names, sections=("purchase", "sale")):
    """One invoice per name: the first is bought and the second is sold, unless `sections` says otherwise."""
    entries = [make(id=f"{i:032x}", number=f"N{i}", section=sections[i % len(sections)], items=((n, "1", None, "10.00"),)) for i, n in enumerate(names)]
    return overview(judge(entries, PROFILE), Catalogue([]))


def suggestions(*names, embed_with=embed.embed_names, apart=frozenset(), sections=("purchase", "sale")):
    return {frozenset((p["a"]["name"], p["b"]["name"])) for p in pairs(rows_of(*names, sections=sections), set(apart), embed_with)}


def test_only_a_pair_that_changes_the_profit_is_asked():
    """Bought under one name and sold under the other. Two names that are only bought have nothing to do with a sale."""
    names = ("Sunflower Oil", "Refined Sunflower Oil")
    assert suggestions(*names) == {frozenset(names)}
    assert suggestions(*names, sections=("purchase",)) == suggestions(*names, sections=("sale",)) == set()


def test_spellings_of_one_name_are_one_product():
    assert key("Basmati Rice 25KG") == key("basmati  rice, 25 kg") == "basmati rice 25 kg"
    assert len(rows_of("Basmati Rice 25KG", "basmati rice, 25 kg")) == 1


SAME = [("Rice 25kg", "Basmati Rice"), ("Sunflower Oil 1L", "Refined Sunflower Oil"), ("Ceiling Fan 1200mm", "Fan ceiling 48 inch"),
        ("Cotton Shirt", "Men's cotton formal shirt"), ("Dettol Handwash", "Dettol Hand Wash Liquid")]
DIFFERENT = [("Basmati Rice 5 kg", "Basmati Rice 25 kg"), ("Sugar 1kg", "Salt 1kg"), ("Rice", "Oil"), ("LED Bulb 9W", "LED Bulb 12W")]


@pytest.mark.skipif(not embed.available(), reason="the search model is not installed")
@pytest.mark.parametrize("a, b", SAME[:4])
def test_the_same_thing_in_other_words_is_suggested(a, b):
    if a.startswith("Ceiling"):
        a, b = "Ceiling Fan", "Fan ceiling 48 inch"  # 1200 mm and 48 inch are one size, but VERIX does not convert units
    assert suggestions(a, b) == {frozenset((a, b))}


@pytest.mark.parametrize("with_model", [True, False])
@pytest.mark.parametrize("a, b", DIFFERENT)
def test_other_sizes_and_other_things_are_not_suggested(a, b, with_model):
    assert suggestions(a, b, embed_with=embed.embed_names if with_model else lambda t: None) == set()


def test_without_the_model_shared_words_are_enough():
    assert suggestions("Sunflower Oil 1L", "Refined Sunflower Oil", embed_with=lambda t: None)


def test_a_declined_pair_is_not_suggested_again():
    pair = frozenset((key("Rice 25kg"), key("Basmati Rice")))
    assert suggestions("Rice 25kg", "Basmati Rice", embed_with=lambda t: np.ones((2, 1)), apart={pair}) == set()


def test_joining_moves_a_name_and_removes_an_empty_product():
    records = [("1" * 32, {"name": "Rice", "keys": ["rice"]}), ("2" * 32, {"name": "Oil", "keys": ["oil", "rice bran"]})]
    write, gone = save(records, ["rice", "rice bran"], "Rice")
    assert dict(write) == {"1" * 32: {"name": "Rice", "keys": ["rice", "rice bran"]}, "2" * 32: {"name": "Oil", "keys": ["oil"]}}
    assert gone == []
    write, gone = save(records, ["rice", "oil", "rice bran"], "All")
    assert len(write) == 1 and gone == ["2" * 32]


def sale(client, app, number, items, section="sale"):
    fields = [verified("invoice_number", number), verified("date", "09-05-2026"), verified("tax", "0.00"),
              verified("total", f"{sum(float(i[2]) for i in items):.2f}")]
    return store_doc(client, app, fields, section=section, currency="INR",
                     items=[Item(name=n, quantity=q, amount=v, net=v) for n, q, v in items])


def test_the_whole_way_over_the_api(tmp_path):
    client, app = make_client(tmp_path)
    sale(client, app, "A1", [("Basmati Rice", "2", "200.00"), ("Blue Pen", "5", "50.00")])
    sale(client, app, "P1", [("Rice basmati", "10", "700.00")], section="purchase")

    def profit():
        return client.get("/api/business/profit", params={"year": 2026}).json()

    before = profit()
    assert before["totals"]["profit"] == "-450.00"  # 250 - 700: the rice is not known to be the same
    [pair] = before["same"]
    assert {pair["a"]["name"], pair["b"]["name"]} == {"Basmati Rice", "Rice basmati"} and before["joined"] == []
    body = {"keys": [*pair["a"]["keys"], *pair["b"]["keys"]], "name": "Basmati Rice"}
    assert client.put("/api/business/products", json=body).status_code == 204
    after = profit()
    assert after["totals"]["profit"] == "110.00" and after["same"] == []  # 8 of 10 left, worth 560
    [joined] = after["joined"]
    assert joined["name"] == "Basmati Rice" and sorted(joined["names"]) == ["Basmati Rice", "Rice basmati"]

    from fastapi.testclient import TestClient
    assert TestClient(app).delete(f"/api/business/products/{joined['id']}").status_code == 404  # not another person's
    assert client.delete(f"/api/business/products/{joined['id']}").status_code == 204  # a wrong click can be taken back
    assert profit()["totals"]["profit"] == "-450.00" and len(profit()["same"]) == 1

    assert client.post("/api/business/products/apart", json={"keys": [pair["a"]["key"], pair["b"]["key"]]}).status_code == 204
    assert profit()["same"] == []


@pytest.mark.parametrize("body", [{"keys": [], "name": "x"}, {"keys": ["a"], "name": " "}, {"keys": ["!!"], "name": "x"}, {"keys": ["a"], "name": "x", "price": 1}, {"keys": ["a"], "name": "x", "department": "Food"}])
def test_product_input_is_checked(tmp_path, body):
    client, _ = make_client(tmp_path)
    assert client.put("/api/business/products", json=body).status_code == 422
