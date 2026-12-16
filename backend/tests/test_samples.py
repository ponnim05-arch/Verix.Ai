import io

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app.main import create_app
from app.recovery import NullVisionProvider
from app.rules import check_gstin
from app.samples import SAMPLES, VALID_GSTIN, bad_gstin, render_sample


@pytest.fixture
def client(tmp_path):
    return TestClient(create_app(data_dir=tmp_path / "data", vision=NullVisionProvider()))


def status_of(doc, name):
    return next(f for f in doc["fields"] if f["field"] == name)


def create(client, name):
    response = client.post(f"/api/samples/{name}")
    assert response.status_code == 201, response.text
    return response.json()


def test_the_catalogue_has_the_five_samples_with_titles_and_descriptions():
    assert [s.name for s in SAMPLES] == ["clean", "blurred_total", "wrong_total", "missing_total", "bad_gstin"]
    assert all(s.title and s.description for s in SAMPLES)


def test_the_bad_gstin_has_the_right_format_but_a_wrong_check_character():
    assert check_gstin(VALID_GSTIN).passed is True
    bad = bad_gstin()
    assert bad != VALID_GSTIN and bad[:14] == VALID_GSTIN[:14]
    result = check_gstin(bad)
    assert result.passed is False and "check character" in result.detail


@pytest.mark.parametrize("sample", SAMPLES, ids=lambda s: s.name)
def test_every_sample_renders_a_png_in_memory(sample):
    png = render_sample(sample.name)
    assert Image.open(io.BytesIO(png)).format == "PNG"


def test_unknown_sample_names_are_404(client):
    assert client.post("/api/samples/nope").status_code == 404
    assert client.post("/api/samples/..%2Fetc%2Fpasswd").status_code == 404
    assert client.post("/api/samples/CLEAN").status_code == 404


def test_the_list_endpoint(client):
    body = client.get("/api/samples").json()
    assert [s["name"] for s in body] == [s.name for s in SAMPLES]
    assert all(set(s) == {"name", "title", "description"} for s in body)


def test_clean_sample_has_nothing_to_review(client):
    doc = create(client, "clean")
    assert doc["filename"] == "sample-clean.png"
    assert [f["field"] for f in doc["fields"] if f["status"] == "not_recoverable"] == ["vendor_name"]  # no vendor header read yet (Task 3)
    assert doc["events"][0]["kind"] == "upload"
    assert client.get(f"/api/documents/{doc['id']}").json() == doc


def test_blurred_total_is_unreadable_and_nothing_is_invented(client):
    doc = create(client, "blurred_total")
    total = status_of(doc, "total")
    assert total["status"] == "not_recoverable" and total["final_value"] is None
    assert status_of(doc, "subtotal")["status"] == "not_recoverable"
    assert status_of(doc, "tax")["status"] == "not_recoverable"


def test_wrong_total_is_never_accepted(client):
    doc = create(client, "wrong_total")
    total = status_of(doc, "total")
    assert total["status"] == "not_recoverable" and total["final_value"] is None
    assert total["original_value"] is not None  # it was read, and it disagrees
    totals_rule = next(r for r in doc["rule_results"] if r["name"] == "totals")
    assert totals_rule["passed"] is False


def test_missing_total_has_no_reading_and_no_value(client):
    doc = create(client, "missing_total")
    total = status_of(doc, "total")
    assert total["status"] == "not_recoverable"
    assert total["original_value"] is None and total["final_value"] is None


def test_bad_gstin_fails_its_check_and_is_not_verified(client):
    doc = create(client, "bad_gstin")
    gstin = status_of(doc, "gstin")
    assert gstin["status"] == "not_recoverable" and gstin["final_value"] is None
    rule = next(r for r in doc["rule_results"] if r["name"] == "gstin")
    assert rule["passed"] is False


def test_a_sample_counts_as_an_upload_for_the_rate_limit(tmp_path, monkeypatch):
    monkeypatch.setenv("VERIX_UPLOADS_PER_10MIN", "1")
    client = TestClient(create_app(data_dir=tmp_path / "data", vision=NullVisionProvider()))
    assert client.post("/api/samples/clean").status_code == 201
    limited = client.post("/api/samples/clean")
    assert limited.status_code == 429 and "Retry-After" in limited.headers


def test_a_sample_uses_the_same_vision_header_checks(client):
    response = client.post("/api/samples/clean", headers={"X-Vision-Key": "sk-secret-key-material-9999"})
    assert response.status_code == 422 and "secret" not in response.text


def test_no_sample_file_is_left_in_the_uploads_directory(tmp_path):
    data = tmp_path / "data"
    client = TestClient(create_app(data_dir=data, vision=NullVisionProvider()))
    create(client, "clean")
    assert list((data / "uploads").iterdir()) == []
    assert not list(data.rglob("sample-*"))
