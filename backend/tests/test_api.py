from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from app.main import MAX_UPLOAD_BYTES, create_app
from app.recovery import NullVisionProvider
from make_fixtures import make_invoice

S, T = Decimal("21186"), Decimal("3814")


@pytest.fixture
def client(tmp_path):
    return TestClient(create_app(data_dir=tmp_path / "data", vision=NullVisionProvider()))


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
    return client.post("/api/documents", files={"file": (name, data)})


def test_upload_clean_png_returns_201_with_seven_fields(client, clean_bytes):
    response = upload(client, "invoice.png", clean_bytes)
    assert response.status_code == 201
    body = response.json()
    assert len(body["fields"]) == 7
    assert body["filename"] == "invoice.png"
    assert body["id"]


def test_upload_txt_returns_415(client):
    assert upload(client, "notes.txt", b"hello").status_code == 415


def test_upload_corrupt_pdf_returns_422(client):
    assert upload(client, "x.pdf", b"\x00not a pdf").status_code == 422


def test_upload_over_limit_returns_413(client):
    assert upload(client, "big.png", b"0" * (MAX_UPLOAD_BYTES + 1)).status_code == 413


def test_get_unknown_id_returns_404(client):
    assert client.get("/api/documents/" + "0" * 32).status_code == 404


def test_get_returns_the_saved_result(client, clean_bytes):
    created = upload(client, "invoice.png", clean_bytes).json()
    fetched = client.get(f"/api/documents/{created['id']}")
    assert fetched.status_code == 200
    assert fetched.json() == created


def test_list_counts_statuses(client, clean_bytes, blurred_bytes):
    upload(client, "clean.png", clean_bytes)
    upload(client, "blurred.png", blurred_bytes)
    summaries = {s["filename"]: s for s in client.get("/api/documents").json()}
    clean, blurred = summaries["clean.png"], summaries["blurred.png"]
    assert clean["needs_review"] == 0 and clean["verified"] + clean["recovered"] == 7
    assert blurred["needs_review"] == 3  # total unreadable; subtotal and tax lose their only check


def test_image_endpoint_returns_png(client, clean_bytes):
    doc_id = upload(client, "invoice.png", clean_bytes).json()["id"]
    response = client.get(f"/api/documents/{doc_id}/image")
    assert response.status_code == 200
    assert response.headers["content-type"] == "image/png"
    assert response.content.startswith(b"\x89PNG")


@pytest.mark.parametrize("bad_id", ["../secret", "0" * 32, "zz"])
def test_image_endpoint_rejects_unknown_or_unsafe_ids(client, bad_id):
    assert client.get(f"/api/documents/{bad_id}/image").status_code == 404


def test_original_upload_is_not_kept(client, clean_bytes, tmp_path):
    upload(client, "invoice.png", clean_bytes)
    leftovers = [p for p in (tmp_path / "data").rglob("*") if p.is_file() and p.suffix == ".png"]
    assert len(leftovers) == 1  # only the stored page image


def test_create_app_builds_its_vision_provider_from_the_environment(monkeypatch, tmp_path, blurred_bytes):
    class Reads25000:
        def read_region(self, image, field):
            return "25,000.00"

    monkeypatch.setattr("app.main.make_provider", lambda env: Reads25000())
    client = TestClient(create_app(data_dir=tmp_path / "d"))
    fields = {f["field"]: f for f in upload(client, "b.png", blurred_bytes).json()["fields"]}
    assert fields["total"]["status"] == "recovered_verified"


def test_missing_tesseract_returns_503_and_stores_nothing(client, clean_bytes, monkeypatch):
    import pytesseract

    from app import pipeline

    def missing(image):
        raise pytesseract.TesseractNotFoundError()

    monkeypatch.setattr(pipeline, "ocr_words", missing)
    response = upload(client, "invoice.png", clean_bytes)
    assert response.status_code == 503
    assert "Tesseract" in response.json()["detail"]
    assert client.get("/api/documents").json() == []


def test_upload_decodes_the_document_only_once(client, clean_bytes, monkeypatch):
    from app import loader, main, pipeline

    calls = []

    def counting(path):
        calls.append(path)
        return loader.load_first_page(path)

    monkeypatch.setattr(main, "load_first_page", counting)
    monkeypatch.setattr(pipeline, "load_first_page", counting)
    assert upload(client, "invoice.png", clean_bytes).status_code == 201
    assert len(calls) == 1


def test_oversized_page_is_a_422_not_a_crash(client, clean_bytes, monkeypatch):
    from app import loader

    monkeypatch.setattr(loader, "MAX_PIXELS", 1_000_000)
    response = upload(client, "invoice.png", clean_bytes)
    assert response.status_code == 422
    assert "too large" in response.json()["detail"]
