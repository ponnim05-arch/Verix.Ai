"""C1-C6: events, review, export, samples, health."""

import csv
import io
import json
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.recovery import NullVisionProvider
from make_fixtures import make_invoice

S, T = Decimal("21186"), Decimal("3814")


@pytest.fixture
def app(tmp_path):
    return create_app(data_dir=tmp_path / "data", vision=NullVisionProvider())


@pytest.fixture
def client(app):
    return TestClient(app)


@pytest.fixture(scope="module")
def clean_bytes(tmp_path_factory):
    path = tmp_path_factory.mktemp("fx") / "clean.png"
    make_invoice(path, subtotal=S, tax=T)
    return path.read_bytes()


@pytest.fixture(scope="module")
def blurred_bytes(tmp_path_factory):
    path = tmp_path_factory.mktemp("fx") / "blurred.png"
    make_invoice(path, subtotal=S, tax=T, blur_total=True)
    return path.read_bytes()


def upload(client, name, data):
    response = client.post("/api/documents", files={"file": (name, data)})
    assert response.status_code == 201, response.text
    return response.json()


def field(doc, name):
    return next(f for f in doc["fields"] if f["field"] == name)


# --- C1: events ---


def test_upload_result_has_a_server_built_timeline(client, clean_bytes):
    doc = upload(client, "invoice.png", clean_bytes)
    kinds = [e["kind"] for e in doc["events"]]
    assert kinds[0] == "upload" and kinds.count("upload") == 1
    assert kinds.count("ocr") == 7
    assert kinds.count("rule") == 4 + 1  # four rule results plus the closing summary
    assert doc["events"][-1]["message"].startswith("Verification finished:") and doc["events"][-1]["message"].endswith("0 needs review")
    assert all(e["at"].endswith("Z") for e in doc["events"])
    assert "invoice.png" not in json.dumps(doc["events"])
    assert client.get(f"/api/documents/{doc['id']}").json()["events"] == doc["events"]


def test_blurred_upload_timeline_mentions_the_recovery_steps(client, blurred_bytes):
    doc = upload(client, "blurred.png", blurred_bytes)
    assert any(e["kind"] == "recovery" and e["field"] == "total" for e in doc["events"])


# --- C2: review ---

NOTE = "checked against the paper copy, ref ZEBRA-4417"


def review_url(doc, name):
    return f"/api/documents/{doc['id']}/fields/{name}/review"


def blurred_doc(client, blurred_bytes):
    doc = upload(client, "blurred.png", blurred_bytes)
    assert field(doc, "total")["status"] == "needs_review"
    return doc


def test_correcting_a_field_records_the_review_but_never_verifies_it(client, blurred_bytes):
    doc = blurred_doc(client, blurred_bytes)
    before = client.get("/api/documents").json()[0]
    response = client.put(
        review_url(doc, "total"),
        json={"decision": "corrected", "value": " 25,000.00 ", "note": NOTE},
    )
    assert response.status_code == 200
    updated = response.json()
    total = field(updated, "total")
    assert total["status"] == "needs_review" and total["final_value"] is None
    assert total["review"]["decision"] == "corrected"
    assert total["review"]["value"] == "25,000.00"  # stripped
    assert total["review"]["note"] == NOTE
    assert total["review"]["at"].endswith("Z")
    # every other field is untouched
    for name in ("subtotal", "tax", "date"):
        assert field(updated, name) == field(doc, name)
    # the library counts do not change: nothing became verified
    after = client.get("/api/documents").json()[0]
    assert {k: after[k] for k in ("verified", "recovered", "needs_review")} == {
        k: before[k] for k in ("verified", "recovered", "needs_review")
    }
    assert client.get(f"/api/documents/{doc['id']}").json() == updated


def test_review_event_names_the_decision_field_and_values_but_never_the_note(client, blurred_bytes):
    doc = blurred_doc(client, blurred_bytes)
    updated = client.put(
        review_url(doc, "total"),
        json={"decision": "corrected", "value": "25,000.00", "note": NOTE},
    ).json()
    event = updated["events"][-1]
    assert event["kind"] == "review" and event["field"] == "total"
    assert event["message"].startswith("Review corrected for total: ")
    assert "-> 25,000.00" in event["message"]  # previous -> new summary (T3 audit trail)
    assert NOTE not in json.dumps(updated["events"])


def test_confirming_requires_the_machine_reading_exactly(client, blurred_bytes):
    doc = blurred_doc(client, blurred_bytes)
    original = field(doc, "total")["original_value"]
    if original is None:  # nothing was read: there is nothing to agree with
        assert client.put(review_url(doc, "total"), json={"decision": "confirmed", "value": "1"}).status_code == 422
        return
    other = client.put(review_url(doc, "total"), json={"decision": "confirmed", "value": original + "0"})
    assert other.status_code == 422
    ok = client.put(review_url(doc, "total"), json={"decision": "confirmed", "value": original})
    assert ok.status_code == 200
    total = field(ok.json(), "total")
    assert total["review"]["decision"] == "confirmed" and total["status"] == "needs_review"
    assert total["final_value"] is None


def test_confirming_an_unread_field_is_422(client):
    doc = unread_total_doc(client)
    assert field(doc, "total")["original_value"] is None
    response = client.put(review_url(doc, "total"), json={"decision": "confirmed", "value": "25,000.00"})
    assert response.status_code == 422


@pytest.mark.parametrize(
    "body",
    [
        {"decision": "corrected", "value": ""},
        {"decision": "corrected", "value": "   "},
        {"decision": "corrected", "value": "x" * 201},
        {"decision": "corrected", "value": "12\x00"},
        {"decision": "corrected", "value": "12‮34"},
        {"decision": "corrected", "value": "12", "note": "n" * 501},
        {"decision": "corrected", "value": "12", "note": "bad\x07note"},
        {"decision": "verified", "value": "12"},
        {"decision": "corrected"},
        {"value": "12"},
        {"decision": "corrected", "value": 12},
        {"decision": "corrected", "value": "12", "extra": 1},
    ],
)
def test_invalid_review_bodies_are_422_with_a_fixed_message(client, blurred_bytes, body):
    doc = blurred_doc(client, blurred_bytes)
    response = client.put(review_url(doc, "total"), json=body)
    assert response.status_code == 422
    assert isinstance(response.json()["detail"], str)
    assert field(client.get(f"/api/documents/{doc['id']}").json(), "total")["review"] is None


def test_a_machine_verified_field_cannot_be_overridden(client, clean_bytes):
    doc = upload(client, "clean.png", clean_bytes)
    target = next(f for f in doc["fields"] if f["status"] != "needs_review")
    response = client.put(
        review_url(doc, target["field"]), json={"decision": "corrected", "value": "999"}
    )
    assert response.status_code == 409
    assert client.get(f"/api/documents/{doc['id']}").json() == doc


def test_unknown_document_or_field_is_404(client, blurred_bytes):
    doc = blurred_doc(client, blurred_bytes)
    body = {"decision": "corrected", "value": "1"}
    assert client.put(review_url({"id": "0" * 32}, "total"), json=body).status_code == 404
    assert client.put(review_url({"id": "not-an-id"}, "total"), json=body).status_code == 404
    assert client.put(review_url(doc, "nonsense"), json=body).status_code == 404
    assert client.delete(review_url(doc, "nonsense")).status_code == 404


def test_another_workspace_gets_404(app, client, blurred_bytes):
    doc = blurred_doc(client, blurred_bytes)
    stranger = TestClient(app)
    body = {"decision": "corrected", "value": "1"}
    assert stranger.put(review_url(doc, "total"), json=body).status_code == 404
    assert stranger.delete(review_url(doc, "total")).status_code == 404
    assert field(client.get(f"/api/documents/{doc['id']}").json(), "total")["review"] is None


def test_review_can_be_replaced_and_removed(client, blurred_bytes):
    doc = blurred_doc(client, blurred_bytes)
    client.put(review_url(doc, "total"), json={"decision": "corrected", "value": "1"})
    again = client.put(review_url(doc, "total"), json={"decision": "corrected", "value": "2"}).json()
    assert field(again, "total")["review"]["value"] == "2"
    removed = client.delete(review_url(doc, "total"))
    assert removed.status_code == 200
    body = removed.json()
    assert field(body, "total")["review"] is None and field(body, "total")["status"] == "needs_review"
    last = body["events"][-1]
    assert (last["kind"], last["field"], last["message"]) == ("review", "total", "Review removed for total (was corrected)")
    assert client.delete(review_url(doc, "total")).status_code == 404  # nothing left to remove


def test_review_text_is_encrypted_at_rest_and_round_trips(client, blurred_bytes, tmp_path):
    doc = blurred_doc(client, blurred_bytes)
    client.put(review_url(doc, "total"), json={"decision": "corrected", "value": "77,777.77", "note": NOTE})
    stored = client.get(f"/api/documents/{doc['id']}").json()
    assert field(stored, "total")["review"]["note"] == NOTE
    for path in tmp_path.glob("test-store.sqlite3*"):
        raw = path.read_bytes()
        assert NOTE.encode() not in raw and b"77,777.77" not in raw


def test_error_bodies_never_echo_what_the_person_typed(client, blurred_bytes):
    doc = blurred_doc(client, blurred_bytes)
    response = client.put(
        review_url(doc, "total"), json={"decision": "corrected", "value": "x" * 201, "note": NOTE}
    )
    assert response.status_code == 422 and NOTE not in response.text and "xxxx" not in response.text


def unread_total_doc(client):
    """A page whose Total line is missing: the total has no machine reading at all."""
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "missing.png"
        make_invoice(path, subtotal=S, tax=T, omit_total=True)
        return upload(client, "missing.png", path.read_bytes())


# --- C3: export ---


def parse_csv(text):
    return list(csv.reader(io.StringIO(text)))


def test_single_document_json_export(client, clean_bytes):
    doc = upload(client, "invoice.png", clean_bytes)
    response = client.get(f"/api/documents/{doc['id']}/export?format=json")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/json")
    assert response.headers["content-disposition"] == 'attachment; filename="verix-export.json"'
    body = response.json()
    assert body["id"] == doc["id"] and body["fields"] == doc["fields"]
    assert body["events"] == doc["events"]  # exporting records nothing


def test_single_document_csv_export_is_injection_safe_and_named_by_us(client, clean_bytes):
    doc = upload(client, "=HYPERLINK(x).png", clean_bytes)
    assert doc["filename"] == "=HYPERLINK(x).png"
    response = client.get(f"/api/documents/{doc['id']}/export?format=csv")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/csv")
    assert response.headers["content-disposition"] == 'attachment; filename="verix-export.csv"'
    assert "HYPERLINK" not in response.headers["content-disposition"]
    rows = parse_csv(response.text)
    assert len(rows) == 8  # header + seven fields
    assert {r[1] for r in rows[1:]} == {"'=HYPERLINK(x).png"}
    assert all(not c.startswith(("=", "+", "-", "@", "\t", "\r")) for r in rows for c in r)


def test_single_export_is_read_only(client, app, clean_bytes):
    doc = upload(client, "invoice.png", clean_bytes)
    before = client.get(f"/api/documents/{doc['id']}").json()
    calls = []
    app.state.store.backend.update_result = lambda *a, **k: calls.append(a)
    app.state.store.backend.mutate_result = lambda *a, **k: calls.append(a)
    assert client.get(f"/api/documents/{doc['id']}/export?format=csv").status_code == 200
    assert client.get(f"/api/documents/{doc['id']}/export?format=json").status_code == 200
    assert calls == []  # a GET never writes
    assert client.get(f"/api/documents/{doc['id']}").json() == before
    assert "export" not in [e["kind"] for e in before["events"]]


def test_export_shows_the_human_review_columns(client, blurred_bytes):
    doc = upload(client, "blurred.png", blurred_bytes)
    client.put(review_url(doc, "total"), json={"decision": "corrected", "value": "25,000.00", "note": NOTE})
    text = client.get(f"/api/documents/{doc['id']}/export?format=csv").text
    row = next(r for r in parse_csv(text) if r[2] == "total")
    assert row[3] == "needs_review" and row[5] == ""  # still no final value
    assert row[6:8] == ["corrected", "25,000.00"]
    assert NOTE not in text


def test_library_export_covers_only_this_workspace(app, client, clean_bytes, blurred_bytes):
    a = upload(client, "a.png", clean_bytes)
    b = upload(client, "b.png", blurred_bytes)
    stranger = TestClient(app)
    upload(stranger, "theirs.png", clean_bytes)
    as_json = client.get("/api/export?format=json")
    assert as_json.status_code == 200
    assert as_json.headers["content-disposition"] == 'attachment; filename="verix-export.json"'
    assert {d["id"] for d in as_json.json()} == {a["id"], b["id"]}
    rows = parse_csv(client.get("/api/export?format=csv").text)
    assert {r[0] for r in rows[1:]} == {a["id"], b["id"]}
    assert "theirs.png" not in client.get("/api/export?format=csv").text
    # a library export does not add events to the documents
    assert "export" not in [e["kind"] for e in client.get(f"/api/documents/{a['id']}").json()["events"]]


def test_empty_library_exports_cleanly(client):
    assert client.get("/api/export?format=json").json() == []
    assert len(parse_csv(client.get("/api/export?format=csv").text)) == 1


def test_unknown_format_is_400_and_unknown_document_404(client, clean_bytes):
    doc = upload(client, "invoice.png", clean_bytes)
    assert client.get(f"/api/documents/{doc['id']}/export?format=xml").status_code == 400
    assert client.get("/api/export?format=xml").status_code == 400
    assert client.get("/api/export?format=").status_code == 400
    assert client.get(f"/api/documents/{'0' * 32}/export?format=json").status_code == 404
    assert client.get(f"/api/documents/{doc['id']}/export").status_code == 200  # json by default


def test_another_workspace_cannot_export_a_document(app, client, clean_bytes):
    doc = upload(client, "invoice.png", clean_bytes)
    assert TestClient(app).get(f"/api/documents/{doc['id']}/export?format=json").status_code == 404


# --- C4 / C6: summaries and health ---


def test_summaries_carry_created_at(client, clean_bytes):
    upload(client, "invoice.png", clean_bytes)
    summary = client.get("/api/documents").json()[0]
    assert summary["created_at"].endswith("Z") and summary["created_at"].startswith("20")
    assert set(summary) == {"id", "filename", "created_at", "verified", "recovered", "needs_review"}


def test_health_is_ok_and_touches_no_storage(app, monkeypatch):
    def boom(*args, **kwargs):
        raise AssertionError("health must not touch storage")

    for name in ("list", "get", "stats", "save", "update", "delete", "delete_all", "image_bytes"):
        monkeypatch.setattr(app.state.store, name, boom)
    response = TestClient(app).get("/api/health")
    assert response.status_code == 200 and response.json() == {"status": "ok"}
