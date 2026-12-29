"""C1-C6: events, export, samples, health."""

import csv
import io
import json
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.recovery import NullVisionProvider
from docfactory import follow
from make_fixtures import make_invoice

S, T = Decimal("21186.44"), Decimal("3813.56")


@pytest.fixture
def app(tmp_path):
    return create_app(inline_jobs=True, data_dir=tmp_path / "data", vision=NullVisionProvider())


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
    created = client.post("/api/documents", files={"file": (name, data)})
    assert created.status_code == 202, created.text
    response = follow(client, created)
    assert response.status_code == 200, response.text
    return response.json()


def field(doc, name):
    return next(f for f in doc["fields"] if f["field"] == name)


# --- C1: events ---


def test_upload_result_has_a_server_built_timeline(client, clean_bytes):
    doc = upload(client, "invoice.png", clean_bytes)
    kinds = [e["kind"] for e in doc["events"]]
    assert kinds[0] == "upload" and kinds.count("upload") == 1
    reads = [e for e in doc["events"] if e["kind"] == "ocr"]
    assert [e["message"] for e in reads if not e.get("field")] == ["Reading the page"]
    assert len([e for e in reads if e.get("field")]) == 12  # one line per field as page 1 was read
    assert kinds.count("rule") == 4 + 5 + 1 + 1  # four rule results, the five stages of the authenticity check and its result, the closing summary
    assert sum(e["message"].startswith("Authenticity check -> ") for e in doc["events"]) == 1
    assert doc["events"][-1]["message"].startswith("Verification finished:") and doc["events"][-1]["message"].endswith("0 not recoverable")
    assert all(e["at"].endswith("Z") for e in doc["events"])
    assert "invoice.png" not in json.dumps(doc["events"])
    assert client.get(f"/api/documents/{doc['id']}").json()["events"] == doc["events"]


def test_blurred_upload_timeline_mentions_the_recovery_steps(client, blurred_bytes):
    doc = upload(client, "blurred.png", blurred_bytes)
    assert any(e["kind"] == "recovery" and e["field"] == "total" for e in doc["events"])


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
    assert len(rows) == 13  # header + twelve fields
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


def test_export_labels_unrecoverable_fields_and_has_no_human_columns(client):
    from app.samples import render_sample

    doc = upload(client, "wrong.png", render_sample("wrong_total"))
    rows = parse_csv(client.get(f"/api/documents/{doc['id']}/export?format=csv").text)
    assert not {"human_decision", "human_value"} & set(rows[0])
    row = next(r for r in rows if r[2] == "total")
    assert row[3] == "not_recoverable" and row[5] == ""  # still no final value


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
    assert set(summary) == {
        "id", "filename", "created_at", "verified", "healed", "filled", "not_recoverable", "processing"}


def test_health_is_ok_and_touches_no_storage(app, monkeypatch):
    def boom(*args, **kwargs):
        raise AssertionError("health must not touch storage")

    for name in ("list", "get", "stats", "save", "update", "delete", "delete_all", "image_bytes"):
        monkeypatch.setattr(app.state.store, name, boom)
    response = TestClient(app).get("/api/health")
    assert response.status_code == 200 and response.json() == {"status": "ok"}
