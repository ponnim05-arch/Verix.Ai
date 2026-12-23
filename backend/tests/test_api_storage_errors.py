import os
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from make_fixtures import make_invoice

from app.crypto import KeyConfigError, Vault
from app.db import StorageUnavailable, Store
from app.main import create_app
from app.recovery import NullVisionProvider
from app.sqlite_backend import SqliteBackend
from app.storage import make_store as real_make_store

DOWN = "Storage is unavailable. Try again shortly."
DOC_ID = "a" * 32


@pytest.fixture
def invoice_bytes(tmp_path):
    path = tmp_path / "clean.png"
    make_invoice(path, subtotal=Decimal("1000.00"), tax=Decimal("180.00"))
    return path.read_bytes()


@pytest.fixture
def backend(tmp_path):
    return SqliteBackend(tmp_path / "e.sqlite3", Vault(os.urandom(32)))


def make_client(tmp_path, backend, **kwargs):
    app = create_app(inline_jobs=True, data_dir=tmp_path / "data", vision=NullVisionProvider(), store=Store(backend))
    return TestClient(app, **kwargs)


def test_upload_returns_503_when_storage_is_down(tmp_path, backend, invoice_bytes):
    client = make_client(tmp_path, backend)
    backend.close()
    response = client.post("/api/documents", files={"file": ("invoice.png", invoice_bytes)})
    assert response.status_code == 503
    assert response.json() == {"detail": DOWN}
    assert list((tmp_path / "data" / "uploads").iterdir()) == []


def test_reads_deletes_and_stats_return_503_when_storage_is_down(tmp_path, backend):
    client = make_client(tmp_path, backend)
    backend.close()
    for method, url in (
        ("get", f"/api/documents/{DOC_ID}"),
        ("get", f"/api/documents/{DOC_ID}/image"),
        ("get", "/api/documents"),
        ("get", "/api/stats"),
        ("delete", f"/api/documents/{DOC_ID}"),
        ("delete", "/api/documents"),
    ):
        response = getattr(client, method)(url)
        assert response.status_code == 503, url
        assert response.json() == {"detail": DOWN}


def test_503_body_never_contains_paths_or_keys(tmp_path, backend, invoice_bytes):
    client = make_client(tmp_path, backend)
    backend.close()
    response = client.post("/api/documents", files={"file": ("invoice.png", invoice_bytes)})
    assert str(tmp_path) not in response.text and ".sqlite3" not in response.text


def test_an_unexpected_error_with_a_secret_in_its_text_is_a_500_without_it(tmp_path, backend, invoice_bytes):
    def broken(workspace, row):
        raise RuntimeError("SECRET-KEY-123")

    backend.insert_documents = broken
    client = make_client(tmp_path, backend, raise_server_exceptions=False)
    response = client.post("/api/documents", files={"file": ("invoice.png", invoice_bytes)})
    assert response.status_code == 500
    assert "SECRET-KEY-123" not in response.text


def test_a_swapped_ciphertext_row_is_a_503_not_a_leak(tmp_path, backend):
    from app.schema import DocumentResult

    store = Store(backend)
    ws = "c" * 64
    store.save(ws, DocumentResult(id="1" * 32, filename="a.png", fields=[], rule_results=[]), b"png")
    backend._conn.execute("UPDATE documents SET result = image")
    backend._conn.commit()
    with pytest.raises(StorageUnavailable):
        store.get(ws, "1" * 32)


def test_image_route_streams_bytes_without_redirect(tmp_path, backend, invoice_bytes):
    client = make_client(tmp_path, backend)
    doc_id = client.post("/api/documents", files={"file": ("invoice.png", invoice_bytes)}).json()["id"]
    response = client.get(f"/api/documents/{doc_id}/image", follow_redirects=False)
    assert response.status_code == 200
    assert response.headers["content-type"] == "image/png"
    assert "location" not in response.headers
    assert response.content.startswith(b"\x89PNG")


def test_image_route_is_404_when_the_image_is_missing(tmp_path, backend):
    assert make_client(tmp_path, backend).get(f"/api/documents/{DOC_ID}/image").status_code == 404


# ---- the default path builds the real store -----------------------------------------------


def test_default_store_builds_an_encrypted_sqlite_in_the_data_dir(tmp_path, monkeypatch):
    monkeypatch.setattr("app.main.make_store", real_make_store)
    monkeypatch.delenv("VERIX_ENCRYPTION_KEY", raising=False)
    monkeypatch.delenv("VERIX_REQUIRE_KEY", raising=False)
    monkeypatch.delenv("VERIX_DB_PATH", raising=False)
    create_app(inline_jobs=True, data_dir=tmp_path / "data", vision=NullVisionProvider())
    assert (tmp_path / "data" / "verix.sqlite3").exists()
    assert (tmp_path / "data" / "verix.key").exists()


def test_default_store_honours_the_db_path(tmp_path, monkeypatch):
    monkeypatch.setattr("app.main.make_store", real_make_store)
    monkeypatch.setenv("VERIX_DB_PATH", str(tmp_path / "elsewhere" / "x.db"))
    create_app(inline_jobs=True, data_dir=tmp_path / "data", vision=NullVisionProvider())
    assert (tmp_path / "elsewhere" / "x.db").exists()


def test_an_invalid_key_never_echoes_its_value(tmp_path, monkeypatch):
    monkeypatch.setattr("app.main.make_store", real_make_store)
    monkeypatch.setenv("VERIX_ENCRYPTION_KEY", "SECRET-KEY-123")
    with pytest.raises(KeyConfigError, match="VERIX_ENCRYPTION_KEY") as exc:
        create_app(inline_jobs=True, data_dir=tmp_path / "data", vision=NullVisionProvider())
    assert "SECRET-KEY-123" not in str(exc.value)


def test_a_missing_key_with_require_key_fails_to_start(tmp_path, monkeypatch):
    monkeypatch.setattr("app.main.make_store", real_make_store)
    monkeypatch.delenv("VERIX_ENCRYPTION_KEY", raising=False)
    monkeypatch.setenv("VERIX_REQUIRE_KEY", "1")
    with pytest.raises(KeyConfigError, match="VERIX_ENCRYPTION_KEY"):
        create_app(inline_jobs=True, data_dir=tmp_path / "data", vision=NullVisionProvider())
