"""Invoices imported from Excel and CSV files."""

import io
from datetime import date, datetime

import openpyxl
import pytest

from docfactory import make_client

HEAD = ["Date", "Invoice No", "Customer", "Item", "Qty", "Rate", "Amount", "GST"]
ROWS = [
    ["09-05-2026", "A-1", "Lotus Hotel", "Basmati Rice", "2", "100", "200", "10"],
    ["09-05-2026", "A-1", "Lotus Hotel", "Oil", "1", "150.50", "150.50", "7.53"],
    ["12-05-2026", "A-2", "Meena Stores", "Pen", "10", "5", "50", ""],
]


def csv_file(rows, head=HEAD, sep=","):
    return "\n".join(sep.join(r) for r in [head, *rows]).encode()


def excel(rows):
    book = openpyxl.Workbook()
    for row in rows:
        book.active.append(row)
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


@pytest.fixture
def client(tmp_path):
    made, _ = make_client(tmp_path)
    made.put("/api/business/profile", json={"name": "Asha Traders", "currency": "INR"})
    return made


def send(client, data, name="sales.csv", section="sale"):
    return client.post("/api/business/import", files={"file": (name, data)}, data={"section": section})


def test_csv_rows_of_one_invoice_become_one_document(client):
    assert send(client, csv_file(ROWS)).json() == {"added": 2, "already": 0, "skipped": [], "skipped_count": 0}
    entries = {e["number"]: e for e in client.get("/api/business/entries").json()}
    assert entries["A-1"]["net"] == "350.50" and entries["A-1"]["total"] == "368.03" and entries["A-1"]["party"] == "Lotus Hotel"
    assert entries["A-2"]["net"] == "50.00" and entries["A-1"]["reason"] is None
    doc = client.get(f"/api/documents/{entries['A-1']['id']}").json()
    assert [(i["name"], i["quantity"], i["net"]) for i in doc["items"]] == [("Basmati Rice", "2", "200"), ("Oil", "1", "150.50")]
    assert doc["outcome"] == "complete" and all(f["method"] == "spreadsheet" for f in doc["fields"])
    assert client.get(f"/api/documents/{doc['id']}/image").status_code == 404
    assert client.get(f"/api/documents/{doc['id']}/export", params={"format": "pdf"}).status_code == 200


def test_excel_dates_and_numbers(client):
    data = excel([["Sales of May"], [], HEAD, [datetime(2026, 5, 9), 1001, "Lotus Hotel", "Rice", 2, 100, 200.0, 10.0]])
    assert send(client, data, "sales.xlsx").json()["added"] == 1
    [entry] = client.get("/api/business/entries").json()
    assert (entry["number"], entry["date"], entry["total"]) == ("1001", "2026-05-09", "210.00")


def test_the_same_file_twice_adds_nothing(client):
    send(client, csv_file(ROWS))
    assert send(client, csv_file(ROWS)).json()["already"] == 2
    assert len(client.get("/api/business/entries").json()) == 2


def test_purchases_name_the_supplier(client):
    send(client, csv_file(ROWS[2:]), section="purchase")
    [entry] = client.get("/api/business/entries").json()
    assert (entry["section"], entry["party"], entry["warning"]) == ("purchase", "Meena Stores", None)


def test_rows_that_cannot_be_used_are_named(client):
    today = date.today()
    bad = [
        ["someday", "B-1", "X", "Rice", "1", "10", "10", ""],
        ["09-05-2026", "B-2", "X", "Rice", "1", "10", "ten", ""],
        ["09-05-2026", "B-3", "X", "Rice", "3", "10", "20", ""],
        ["09-05-2026", "B-4", "X", "Rice", "1", "10", "-10", ""],
        ["09-05-2026", "B-5", "X", "Rice", "1", "", "", ""],
        [f"01-01-{today.year + 2}", "B-6", "X", "Rice", "1", "10", "10", ""],
    ]
    body = send(client, csv_file([*bad, ROWS[2]])).json()
    assert body["added"] == 1
    assert {s["row"]: s["reason"] for s in body["skipped"]} == {
        2: "The date could not be read", 3: "The amount could not be read", 4: "Quantity times rate does not give the amount",
        5: "An amount is negative. Enter returns as a separate credit note", 6: "There is no amount", 7: "The date is in the future"}


def test_totals_with_tax_inside(client):
    head = ["Bill Date", "Bill No", "Party Name", "Taxable Value", "Invoice Total"]
    send(client, csv_file([["09-05-2026", "7", "X", "100", "118"]], head, sep=";"))
    [entry] = client.get("/api/business/entries").json()
    assert (entry["net"], entry["total"]) == ("100.00", "118.00")


@pytest.mark.parametrize("name, data, status", [
    ("a.csv", b"hello,world\n1,2", 422), ("a.csv", b"", 422), ("a.xlsx", b"not a zip", 422), ("a.xls", b"x", 415), ("a.png", b"x", 415),
    ("a.csv", b"Date,Item,Qty\n1,2,3", 422), ("a.csv", b"x" * (5 * 1024 * 1024 + 1), 413),
])
def test_files_that_are_refused(client, name, data, status):
    assert send(client, data, name).status_code == status
    assert client.get("/api/business/entries").json() == []


def test_a_formula_is_text_and_a_control_character_is_dropped(client):
    send(client, csv_file([["09-05-2026", "=1+1", "X\x07Y", "@Rice", "1", "10", "10", ""]]))
    text = client.get("/api/business/report/export", params={"format": "csv", "year": 2026}).text
    assert "'=1+1" in text and "\x07" not in text
