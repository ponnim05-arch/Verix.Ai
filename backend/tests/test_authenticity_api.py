"""The authenticity check through the API: an upload is checked on its original bytes, the report is private to its workspace,
encrypted, deleted with the document, and a check that fails is never shown as passed."""

import io

import pymupdf
import pytest
from fastapi.testclient import TestClient

from app import jobs
from app.forensics import run as forensics
from app.forensics.model import CHECK_LABELS
from app.main import create_app
from app.recovery import NullVisionProvider
from docfactory import follow
from forensic_files import clean_pdf, overlay_pdf


def make_client(tmp_path) -> TestClient:
    return TestClient(create_app(inline_jobs=True, data_dir=tmp_path / "data", vision=NullVisionProvider()))


@pytest.fixture
def client(tmp_path):
    return make_client(tmp_path)


def upload(client, data: bytes, name: str = "invoice.pdf") -> str:
    done = follow(client, client.post("/api/documents", files={"file": (name, data)}))
    assert done.json()["processing"] == "done"
    return done.json()["id"]


def test_a_clean_invoice_is_likely_genuine(client):
    doc = upload(client, clean_pdf())
    body = client.get(f"/api/documents/{doc}/authenticity").json()
    assert body["verdict"] == "likely_genuine", body["reasons"]
    assert body["risk_points"] == 0 and body["file"]["kind"] == "digital_pdf"
    assert body["gstin"]["registry"] == "unavailable" and body["gstin"]["valid_format"] is True
    assert {c["id"] for c in body["checks"]} == set(CHECK_LABELS) and len(body["checks"]) == len(CHECK_LABELS)
    assert all(c["group"] and c["looks_at"] and c["limitation"] and c["result"] for c in body["checks"])
    assert any("Likely genuine" in e["message"] for e in client.get(f"/api/documents/{doc}").json()["events"])


def test_a_changed_total_is_potentially_forged_with_proof(client, tmp_path):
    doc = upload(client, overlay_pdf(tmp_path, clean_pdf()))
    body = client.get(f"/api/documents/{doc}/authenticity").json()
    assert body["verdict"] == "potentially_forged"
    assert {"pdf_overlay", "pdf_history", "arithmetic", "words"} <= {f["check"] for f in body["findings"]}
    first = body["findings"][0]
    assert (first["before"], first["after"], first["page"]) == ("11,800.00", "91,800.00", 1) and len(first["bbox"]) == 4
    assert [p["name"] for p in body["pictures"]] == ["earlier"]
    picture = client.get(f"/api/documents/{doc}/evidence/earlier")
    assert picture.headers["content-type"] == "image/jpeg" and picture.content[:2] == b"\xff\xd8"
    assert picture.headers["cache-control"] == "no-store"


def test_the_report_downloads_as_a_pdf(client, tmp_path):
    doc = upload(client, overlay_pdf(tmp_path, clean_pdf()))
    response = client.get(f"/api/documents/{doc}/authenticity/report")
    assert response.headers["content-type"] == "application/pdf"
    with pymupdf.open(stream=response.content, filetype="pdf") as pdf:
        text = " ".join(" ".join(p.get_text() for p in pdf).split())
    assert "(11,800.00 -> 91,800.00)" in text  # the report's font has no arrow
    assert "Edited / manipulation detected" in text and "91,800.00" in text and "not a probability" in text


def test_the_history_lists_every_verdict_and_other_people_see_nothing(client, tmp_path):
    doc = upload(client, clean_pdf())
    assert [(r["id"], r["verdict"]) for r in client.get("/api/authenticity").json()] == [(doc, "likely_genuine")]
    client.cookies.clear()
    assert client.get("/api/authenticity").json() == []
    for path in ("authenticity", "authenticity/report", "evidence/earlier"):
        assert client.get(f"/api/documents/{doc}/{path}").status_code == 404


def test_the_original_is_deleted_and_the_report_goes_with_the_document(client, tmp_path, sqlite_backend):
    doc = upload(client, overlay_pdf(tmp_path, clean_pdf()))
    assert list((tmp_path / "data" / "uploads").iterdir()) == []
    rows = sqlite_backend._conn.execute("SELECT kind, data FROM records ORDER BY kind").fetchall()
    assert sorted({k for k, _ in rows}) == ["audit", "audit_head", "authenticity", "evidence"]
    assert all(b"11,800" not in d and b"verdict" not in d for _, d in rows)  # encrypted
    assert client.delete(f"/api/documents/{doc}").status_code == 204
    left = {k for k, in sqlite_backend._conn.execute("SELECT kind FROM records").fetchall()}
    assert left == {"audit", "audit_head"}  # that something was checked and deleted stays known; what stood on it does not


def test_a_failed_check_is_never_a_pass(client, monkeypatch):
    def broken(*_args, **_kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr("app.forensics.run.pdf_forensics.fonts", broken)
    doc = upload(client, clean_pdf())
    body = client.get(f"/api/documents/{doc}/authenticity").json()
    assert next(c for c in body["checks"] if c["id"] == "pdf_fonts")["status"] == "not_run"
    assert body["verdict"] == "unverified"


def test_when_the_whole_check_fails_the_document_says_so(client, monkeypatch):
    def broken(*_args, **_kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr(forensics, "analyse", broken)
    doc = upload(client, clean_pdf())
    assert jobs.AUTHENTICITY_WARNING in client.get(f"/api/documents/{doc}").json()["warnings"]
    assert client.get(f"/api/documents/{doc}/authenticity").status_code == 404


def test_the_same_file_twice_is_noticed_but_not_called_a_forgery(client):
    upload(client, clean_pdf(), "first.pdf")
    body = client.get(f"/api/documents/{upload(client, clean_pdf(), 'second.pdf')}/authenticity").json()
    note = next(f for f in body["findings"] if f["check"] == "duplicate")
    assert note["strength"] == "info" and "first.pdf" in note["detail"]


def test_an_interrupted_job_does_not_pretend_to_have_checked_the_file(client, sqlite_backend):
    """After a restart only the stored page is left: the file checks are 'not run' and the verdict is Unverified."""
    from app.db import Store

    doc = upload(client, clean_pdf())
    store = Store(sqlite_backend)
    workspace = sqlite_backend._conn.execute("SELECT workspace FROM documents").fetchone()[0]
    stub = jobs.new_stub(doc, "invoice.pdf", content_hash="c" * 64)
    store.update(workspace, stub)
    client.app.state.jobs.resubmit_queued()
    body = client.get(f"/api/documents/{doc}/authenticity").json()
    assert body["verdict"] == "unverified"
    assert {c["status"] for c in body["checks"] if c["id"].startswith(("pdf_", "image_", "file", "provenance"))} == {"not_run"}


def test_a_file_that_is_not_what_its_name_says(client):
    from PIL import Image

    from forensic_files import scan
    out = io.BytesIO()
    Image.fromarray(scan()[0]).save(out, "PNG")
    body = client.get(f"/api/documents/{upload(client, out.getvalue(), 'photo.jpg')}/authenticity").json()
    assert body["file"]["type"] == "png" and body["checks"][0]["status"] == "flagged"
