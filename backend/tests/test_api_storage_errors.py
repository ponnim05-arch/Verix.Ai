from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from memory_backend import MemoryBackend
from make_fixtures import make_invoice

from app.db import StorageUnavailable, Store
from app.main import create_app
from app.recovery import NullVisionProvider
from app.supabase_backend import StorageNotConfigured, make_store as real_make_store

DOWN = "Storage is unavailable. Try again shortly."
DOC_ID = "a" * 32
PNG = b"\x89PNG\r\n\x1a\nrest-of-image"


@pytest.fixture
def invoice_bytes(tmp_path):
    path = tmp_path / "clean.png"
    make_invoice(path, subtotal=Decimal("1000.00"), tax=Decimal("180.00"))
    return path.read_bytes()


def make_client(tmp_path, backend, **kwargs):
    app = create_app(
        data_dir=tmp_path / "data", vision=NullVisionProvider(), store=Store(backend)
    )
    return TestClient(app, **kwargs)


def test_upload_returns_503_when_storage_is_down(tmp_path, invoice_bytes):
    backend = MemoryBackend()
    backend.fail_put = StorageUnavailable("storage unavailable")
    client = make_client(tmp_path, backend)
    response = client.post("/api/documents", files={"file": ("invoice.png", invoice_bytes)})
    assert response.status_code == 503
    assert response.json()["detail"] == DOWN
    assert list((tmp_path / "data" / "uploads").iterdir()) == []


def test_get_and_list_return_503_when_storage_is_down(tmp_path):
    backend = MemoryBackend()
    backend.rows.append({"id": DOC_ID})  # makes the reads reach the failing calls
    client = make_client(tmp_path, backend)

    def broken(*args):
        raise StorageUnavailable("storage unavailable")

    backend.get_document = broken
    backend.get_image = broken
    backend.list_documents = broken
    for url in (f"/api/documents/{DOC_ID}", f"/api/documents/{DOC_ID}/image", "/api/documents"):
        response = client.get(url)
        assert response.status_code == 503, url
        assert response.json() == {"detail": DOWN}


def test_503_body_never_contains_the_service_key(tmp_path, invoice_bytes):
    backend = MemoryBackend()
    backend.fail_put = StorageUnavailable("storage unavailable")
    client = make_client(tmp_path, backend)
    response = client.post("/api/documents", files={"file": ("invoice.png", invoice_bytes)})
    assert response.status_code == 503
    assert "SECRET-KEY-123" not in response.text


def test_an_unexpected_error_with_the_key_in_its_text_is_a_500_without_the_key(tmp_path, invoice_bytes):
    backend = MemoryBackend()
    backend.fail_put = RuntimeError("SECRET-KEY-123")
    client = make_client(tmp_path, backend, raise_server_exceptions=False)
    response = client.post("/api/documents", files={"file": ("invoice.png", invoice_bytes)})
    assert response.status_code == 500
    assert "SECRET-KEY-123" not in response.text


def test_image_route_streams_bytes_without_redirect(tmp_path):
    backend = MemoryBackend()
    backend.images[DOC_ID] = PNG
    client = make_client(tmp_path, backend)
    response = client.get(f"/api/documents/{DOC_ID}/image", follow_redirects=False)
    assert response.status_code == 200
    assert response.headers["content-type"] == "image/png"
    assert "location" not in response.headers
    assert response.content == PNG


def test_image_route_is_404_when_the_image_is_missing(tmp_path):
    client = make_client(tmp_path, MemoryBackend())
    assert client.get(f"/api/documents/{DOC_ID}/image").status_code == 404


# ---- the default path builds the real store -----------------------------------------------


def test_default_store_reads_the_real_environment_and_hides_the_key(tmp_path, monkeypatch):
    # conftest patches app.main.make_store for every test; restore the real one here.
    monkeypatch.setattr("app.main.make_store", real_make_store)
    monkeypatch.delenv("SUPABASE_URL", raising=False)
    monkeypatch.setenv("SUPABASE_SERVICE_KEY", "SECRET-KEY-123")
    with pytest.raises(StorageNotConfigured, match="SUPABASE_URL") as exc:
        create_app(data_dir=tmp_path / "data", vision=NullVisionProvider())
    assert "SECRET-KEY-123" not in str(exc.value)


def test_default_store_names_both_variables_when_neither_is_set(tmp_path, monkeypatch):
    monkeypatch.setattr("app.main.make_store", real_make_store)
    monkeypatch.delenv("SUPABASE_URL", raising=False)
    monkeypatch.delenv("SUPABASE_SERVICE_KEY", raising=False)
    with pytest.raises(StorageNotConfigured) as exc:
        create_app(data_dir=tmp_path / "data", vision=NullVisionProvider())
    assert "SUPABASE_URL" in str(exc.value)
    assert "SUPABASE_SERVICE_KEY" in str(exc.value)
