"""The business routes: profile, sections, the list of invoices, the report and its exports."""

import csv
import io

import pymupdf
import pytest

from app.main import create_app
from app.recovery import NullVisionProvider
from app.samples import render_sample
from business_set import SHOP, SHOP_GSTIN
from docfactory import follow, make_client, not_recoverable, store_doc, verified

PROFILE = {"name": SHOP, "gstin": SHOP_GSTIN, "currency": "INR", "year_start_month": 4}


@pytest.fixture
def made(tmp_path):
    return make_client(tmp_path)


def invoice(client, app, number="AT-1", day="09-05-2026", total="1,180.00", tax="180.00", filename="one.png", **extra):
    fields = [verified("invoice_number", number), verified("date", day), verified("vendor_name", SHOP),
              verified("customer_name", "Lotus Hotel"), verified("tax", tax), verified("total", total)]
    return store_doc(client, app, fields, filename=filename, **{"currency": "INR", **extra})


# --- profile

def test_profile_round_trip(made):
    client, _ = made
    assert client.get("/api/business/profile").json() == {"profile": None}
    saved = client.put("/api/business/profile", json={**PROFILE, "name": f"  {SHOP} ", "gstin": SHOP_GSTIN.lower()})
    assert saved.status_code == 200 and saved.json() == {"profile": PROFILE}
    assert client.get("/api/business/profile").json() == {"profile": PROFILE}


@pytest.mark.parametrize("change, status", [
    ({"name": "  "}, 422), ({"name": "x" * 121}, 422), ({"currency": "XXX"}, 422), ({"year_start_month": 13}, 422),
    ({"year_start_month": 0}, 422), ({"extra": 1}, 422), ({"gstin": "123456789321456"}, 422), ({"gstin": None}, 200),
    ({"gstin": ""}, 200),
])
def test_profile_input_is_checked(made, change, status):
    client, _ = made
    response = client.put("/api/business/profile", json={**PROFILE, **change})
    assert response.status_code == status
    if change == {"gstin": "123456789321456"}:
        assert response.json()["detail"] == "That GSTIN is not valid. Check its 15 characters."


# --- sections

def test_an_upload_carries_its_section_through_the_job(made):
    client, _ = made
    data = {"file": ("a.png", render_sample("clean"))}
    body = follow(client, client.post("/api/documents", files=data, data={"section": "purchase"})).json()
    assert body["section"] == "purchase" and body["processing"] == "done" and len(body["content_hash"]) == 64
    [entry] = client.get("/api/business/entries").json()
    assert (entry["section"], entry["total"], entry["reason"]) == ("purchase", "25000.00", None)
    again = follow(client, client.post("/api/documents", files={"file": ("b.png", render_sample("clean"))}, data={"section": "sale"})).json()
    entries = client.get("/api/business/entries").json()
    assert entries[1]["id"] == again["id"] and entries[1]["reason"] == "The same invoice as a.png"
    assert entries[1]["duplicate_of"] == entry["id"]


def test_an_unknown_section_is_refused(made):
    client, _ = made
    response = client.post("/api/documents", files={"file": ("a.png", render_sample("clean"))}, data={"section": "gift"})
    assert response.status_code == 422 and client.get("/api/documents").json() == []


def test_a_document_can_be_sorted_later(made):
    client, app = made
    doc = invoice(client, app)
    assert client.get("/api/business/entries").json()[0]["reason"] == "Not sorted into sales or purchases"
    path = f"/api/documents/{doc}/business"
    changed = client.put(path, json={"section": "sale", "kind": "credit_note", "currency": "INR"})
    assert changed.status_code == 204
    [entry] = client.get("/api/business/entries").json()
    assert (entry["section"], entry["kind"], entry["reason"], entry["net"]) == ("sale", "credit_note", None, "-1000.00")
    client.put(path, json={"section": None})  # only what is sent changes
    [entry] = client.get("/api/business/entries").json()
    assert (entry["section"], entry["kind"]) == (None, "credit_note")


@pytest.mark.parametrize("body", [{"section": "gift"}, {"kind": "bill"}, {"currency": "rupees"}, {"total": "5"}, {"kind": None}])
def test_nothing_else_about_a_document_can_be_changed(made, body):
    client, app = made
    doc = invoice(client, app)
    assert client.put(f"/api/documents/{doc}/business", json=body).status_code == 422


def test_sorting_an_unknown_or_unfinished_document(made):
    client, app = made
    assert client.put(f"/api/documents/{'0' * 32}/business", json={"section": "sale"}).status_code == 404
    busy = store_doc(client, app, [], processing="running")
    response = client.put(f"/api/documents/{busy}/business", json={"section": "sale"})
    assert response.status_code == 409 and response.json()["detail"] == "This document is still being read."


def test_another_visitor_sees_and_changes_nothing(made, tmp_path):
    client, app = made
    doc = invoice(client, app, section="sale")
    client.put("/api/business/profile", json=PROFILE)
    from fastapi.testclient import TestClient
    other = TestClient(app)
    assert other.get("/api/business/entries").json() == []
    assert other.get("/api/business/profile").json() == {"profile": None}
    assert other.put(f"/api/documents/{doc}/business", json={"section": None}).status_code == 404
    assert other.get("/api/business/report").json()["totals"]["sales"]["count"] == 0


# --- report

def test_report_and_year(made):
    client, app = made
    client.put("/api/business/profile", json=PROFILE)
    invoice(client, app, section="sale")
    invoice(client, app, number="AT-2", day="09-05-2025", section="sale", filename="old.png")
    report = client.get("/api/business/report").json()
    assert (report["label"], report["business"]) == ("2026-27", SHOP)
    assert report["totals"]["sales"]["net"] == "1000.00" and report["previous_year"]["sales"]["net"] == "1000.00"
    assert client.get("/api/business/report", params={"year": 2025}).json()["label"] == "2025-26"
    for bad in ("1", "99999", "x"):
        assert client.get("/api/business/report", params={"year": bad}).status_code == 422


def test_csv_lists_every_invoice_of_the_year_and_adds_up(made):
    client, app = made
    client.put("/api/business/profile", json=PROFILE)
    invoice(client, app, section="sale", filename="=cmd.png")
    invoice(client, app, number="CN-1", section="sale", kind="credit_note", filename="credit.png")
    store_doc(client, app, [verified("total", "5.00"), not_recoverable("date")], filename="nodate.png", section="purchase")
    invoice(client, app, number="AT-9", day="09-05-2025", section="sale", filename="old.png")
    response = client.get("/api/business/report/export", params={"format": "csv", "year": 2026})
    assert response.headers["content-disposition"] == 'attachment; filename="verix-invoices-2026-27.csv"'
    # by name: documents stored in the same millisecond come in either order
    rows = sorted(csv.DictReader(io.StringIO(response.text)), key=lambda r: r["file"])
    assert [r["file"] for r in rows] == ["'=cmd.png", "credit.png", "nodate.png"]  # a formula is neutralised
    counted = [r for r in rows if r["counted"] == "yes"]
    assert [float(r["before_tax"]) for r in counted] == [1000.0, -1000.0]  # a number a spreadsheet can add up
    assert rows[2]["counted"] == "no" and rows[2]["note"] == "The invoice date could not be read"


def test_pdf_shows_the_figures_and_what_is_left_out(made):
    client, app = made
    client.put("/api/business/profile", json={**PROFILE, "name": "Asha <b>Traders</b> & Co"})
    invoice(client, app, section="sale")
    invoice(client, app, section="sale", filename="copy.png")
    response = client.get("/api/business/report/export", params={"format": "pdf"})
    assert response.headers["content-type"] == "application/pdf"
    text = "\n".join(p.get_text() for p in pymupdf.open(stream=response.content, filetype="pdf"))
    for expected in ("Asha <b>Traders</b> & Co", "2026-27", "May 2026", "1,000.00", "not a tax return", "Business Report"):
        assert expected in text, expected
    # documents stored in the same millisecond come in either order, so either one may be the copy
    assert "The same invoice as one.png" in text or "The same invoice as copy.png" in text
    assert "Verification Report" not in text


def test_an_unknown_export_format(made):
    client, _ = made
    assert client.get("/api/business/report/export", params={"format": "xlsx"}).status_code == 400


def test_business_routes_work_on_the_app_factory_defaults(tmp_path):
    from fastapi.testclient import TestClient
    client = TestClient(create_app(inline_jobs=True, data_dir=tmp_path / "x", vision=NullVisionProvider()))
    report = client.get("/api/business/report").json()
    assert report["currency"] == "INR" and len(report["months"]) == 12 and report["left_out"] == []


def test_a_deleted_invoice_leaves_every_figure(made):
    client, app = made
    client.put("/api/business/profile", json=PROFILE)
    first = invoice(client, app, section="sale", filename="first.png")
    invoice(client, app, section="sale", filename="copy.png")  # the same invoice again: not counted
    invoice(client, app, number="B-1", section="purchase", filename="bill.png")

    def figures():
        report = client.get("/api/business/report?year=2026").json()["totals"]
        profit = client.get("/api/business/profit?year=2026").json()["totals"]
        assert (report["sales"]["net"], report["purchases"]["net"]) == (profit["sales"], profit["purchases"])
        return profit["sales"], profit["purchases"], profit["profit"]

    assert figures() == ("1000.00", "1000.00", "0.00")
    assert client.delete(f"/api/documents/{first}").status_code == 204
    assert figures() == ("1000.00", "1000.00", "0.00")  # the copy takes its place
    for entry in client.get("/api/business/entries").json():
        assert client.delete(f"/api/documents/{entry['id']}").status_code == 204
    assert figures() == ("0.00", "0.00", "0.00") and client.get("/api/stats").json()["documents"] == 0
