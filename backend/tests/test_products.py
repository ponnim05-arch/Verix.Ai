"""Item names that are the same product: suggested by meaning, decided by the person, remembered."""

import numpy as np
import pytest

from app import embed
from app.business import judge
from app.products import Catalogue, key, overview, save, suggest
from docfactory import make_client, store_doc, verified
from app.schema import Item
from test_business import PROFILE, make


def rows_of(*names):
    entries = [make(id=f"{i:032x}", number=f"N{i}", items=((n, "1", None, "10.00"),)) for i, n in enumerate(names)]
    return overview(judge(entries, PROFILE), Catalogue([]))


def suggestions(*names, embed_with=embed.embed_names, apart=frozenset()):
    rows = sorted(rows_of(*names), key=lambda r: names.index(r["name"]))
    suggest(rows, set(apart), embed_with)
    return {frozenset((r["name"], r["suggestion"]["name"])) for r in rows if r["suggestion"]}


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
    records = [("1" * 32, {"name": "Rice", "department": "Grocery", "keys": ["rice"]}), ("2" * 32, {"name": "Oil", "department": None, "keys": ["oil", "rice bran"]})]
    write, gone = save(records, ["rice", "rice bran"], "Rice", "Food")
    assert dict(write) == {"1" * 32: {"name": "Rice", "department": "Food", "use": "stock", "keys": ["rice", "rice bran"]}, "2" * 32: {"name": "Oil", "department": None, "keys": ["oil"]}}
    assert gone == []
    write, gone = save(records, ["rice", "oil", "rice bran"], "All", None)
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
    body = client.get("/api/business/products").json()
    assert [(p["name"], p["sold"], p["bought"]) for p in body["products"]] == [
        ("Basmati Rice", "200.00", "0"), ("Blue Pen", "50.00", "0"), ("Rice basmati", "0", "700.00")]
    rice = body["products"][2]
    assert rice["suggestion"]["name"] == "Basmati Rice"
    answer = client.put("/api/business/products", json={"keys": [rice["key"], rice["suggestion"]["key"]], "name": "Basmati Rice", "department": "Grocery"})
    assert answer.status_code == 204
    body = client.get("/api/business/products").json()
    assert body["departments"] == ["Grocery"]
    joined = body["products"][0]
    assert (joined["name"], joined["department"], joined["sold"], joined["bought"], len(joined["names"])) == ("Basmati Rice", "Grocery", "200.00", "700.00", 2)
    assert all(p["suggestion"] is None for p in body["products"])


@pytest.mark.parametrize("body", [{"keys": [], "name": "x"}, {"keys": ["a"], "name": " "}, {"keys": ["!!"], "name": "x"}, {"keys": ["a"], "name": "x", "price": 1}])
def test_product_input_is_checked(tmp_path, body):
    client, _ = make_client(tmp_path)
    assert client.put("/api/business/products", json=body).status_code == 422
