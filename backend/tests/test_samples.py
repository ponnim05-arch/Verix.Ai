import io

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app.main import create_app
from app.recovery import NullVisionProvider
from app.rules import check_gstin
from docfactory import follow
from app.samples import SAMPLES, VALID_GSTIN, bad_gstin, render_sample


@pytest.fixture
def client(tmp_path):
    return TestClient(create_app(inline_jobs=True, data_dir=tmp_path / "data", vision=NullVisionProvider()))


def status_of(doc, name):
    return next(f for f in doc["fields"] if f["field"] == name)


def create(client, name):
    created = client.post(f"/api/samples/{name}")
    assert created.status_code == 202, created.text
    response = follow(client, created)
    assert response.status_code == 200, response.text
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
    # The GSTIN word reads at OCR confidence ~0.6, but its check character confirms it: verified as read.
    assert [f["field"] for f in doc["fields"] if f["status"] != "verified"] == []
    assert doc["recovery_events"] == []
    assert doc["events"][0]["kind"] == "upload"
    assert client.get(f"/api/documents/{doc['id']}").json() == doc


def test_blurred_total_is_unreadable_and_is_calculated_not_read(client):
    doc = create(client, "blurred_total")
    total = status_of(doc, "total")
    assert total["status"] == "derived" and total["final_value"] == "25,000.00"
    assert total["evidence"]["formula"] == "total = subtotal - discount + shipping + tax"
    assert status_of(doc, "subtotal")["status"] == "verified"  # confirmed by the printed 18%
    assert status_of(doc, "tax")["status"] == "verified"


def test_wrong_total_is_never_accepted(client):
    doc = create(client, "wrong_total")
    total = status_of(doc, "total")
    assert total["status"] == "not_recoverable" and total["final_value"] is None
    assert total["original_value"] is not None  # it was read, and it disagrees
    totals_rule = next(r for r in doc["rule_results"] if r["name"] == "totals")
    assert totals_rule["passed"] is False


def test_missing_total_has_no_reading_and_is_derived(client):
    doc = create(client, "missing_total")
    total = status_of(doc, "total")
    assert total["status"] == "derived" and total["method"] == "derive"
    assert total["original_value"] is None and total["final_value"] == "25,000.00"


def test_bad_gstin_fails_its_check_and_is_not_verified(client):
    doc = create(client, "bad_gstin")
    gstin = status_of(doc, "gstin")
    assert gstin["status"] == "not_recoverable" and gstin["final_value"] is None
    rule = next(r for r in doc["rule_results"] if r["name"] == "gstin")
    assert rule["passed"] is False


def test_a_sample_counts_as_an_upload_for_the_rate_limit(tmp_path, monkeypatch):
    monkeypatch.setenv("VERIX_UPLOADS_PER_10MIN", "1")
    client = TestClient(create_app(inline_jobs=True, data_dir=tmp_path / "data", vision=NullVisionProvider()))
    assert client.post("/api/samples/clean").status_code == 202
    limited = client.post("/api/samples/clean")
    assert limited.status_code == 429 and "Retry-After" in limited.headers


def test_a_sample_uses_the_same_vision_header_checks(client):
    response = client.post("/api/samples/clean", headers={"X-Vision-Key": "sk-secret-key-material-9999"})
    assert response.status_code == 422 and "secret" not in response.text


def test_no_sample_file_is_left_in_the_uploads_directory(tmp_path):
    data = tmp_path / "data"
    client = TestClient(create_app(inline_jobs=True, data_dir=data, vision=NullVisionProvider()))
    create(client, "clean")
    assert list((data / "uploads").iterdir()) == []
    assert not list(data.rglob("sample-*"))


# --- Task 3: vendor header, ground truth, document-type generators ---

import pymupdf  # noqa: E402
from PIL import ImageDraw  # noqa: E402

from app.samples import (  # noqa: E402
    SAMPLE_TRUTH, make_blurred_photo, make_pdf_sample, make_receipt, make_scanned_pdf,
)
from app.textlayer import text_words  # noqa: E402

NAMES = [s.name for s in SAMPLES]


def test_sample_truth_covers_every_sample_and_the_receipt():
    assert set(SAMPLE_TRUTH) == set(NAMES) | {"receipt"}


def test_clean_truth_is_the_exact_new_vendor_header():
    truth = SAMPLE_TRUTH["clean"]
    assert truth["vendor_name"] == "Bharat Office Supplies Pvt Ltd"
    assert truth["vendor_address"] == "14 Industrial Estate, Phase 2, Pune, Maharashtra 411001"
    assert truth["vendor_phone"] == "+91 20 5551 0142"
    assert truth["vendor_email"] == "accounts@bharatoffice.in"
    assert truth["tax_rate"] == "18%"
    assert truth["gstin"] == VALID_GSTIN
    assert check_gstin(truth["gstin"]).passed is True
    assert truth["total"] == "Rs. 25,000.00" and truth["subtotal"] == "Rs. 21,186.00" and truth["tax"] == "Rs. 3,814.00"


@pytest.mark.parametrize("name", NAMES + ["receipt"])
def test_sample_truth_is_exactly_what_the_generator_prints(name, monkeypatch):
    printed: list[str] = []
    real = ImageDraw.ImageDraw.text

    def spy(self, xy, text, *args, **kwargs):
        printed.append(text)
        return real(self, xy, text, *args, **kwargs)

    monkeypatch.setattr(ImageDraw.ImageDraw, "text", spy)
    render_sample.__wrapped__(name) if name != "receipt" else make_receipt()
    for field, value in SAMPLE_TRUTH[name].items():
        if field == "vendor_address":  # printed as separate lines, read back joined with ", "
            lines = [p for p in printed if p in value]
            assert ", ".join(lines) == value, (name, value, printed)
        else:
            assert value in printed, (name, field, value, printed)


def test_the_five_samples_print_their_intended_defects_in_the_truth():
    assert "total" not in SAMPLE_TRUTH["missing_total"]  # the line is not printed
    assert SAMPLE_TRUTH["wrong_total"]["total"] == "Rs. 26,000.00"
    assert SAMPLE_TRUTH["bad_gstin"]["gstin"] == bad_gstin()
    assert SAMPLE_TRUTH["blurred_total"]["total"] == "Rs. 25,000.00"  # printed, then smudged


def test_pdf_sample_has_a_text_layer_with_the_printed_words():
    pdf = make_pdf_sample("clean")
    assert pdf[:5] == b"%PDF-"
    with pymupdf.open(stream=pdf, filetype="pdf") as doc:
        text = doc[0].get_text()
    for field in ("vendor_name", "invoice_number", "gstin", "total"):
        assert SAMPLE_TRUTH["clean"][field] in text


def test_scanned_pdf_is_image_only():
    pdf = make_scanned_pdf("clean")
    assert pdf[:5] == b"%PDF-"
    with pymupdf.open(stream=pdf, filetype="pdf") as doc:
        assert doc[0].get_text().strip() == ""
        assert doc[0].get_images()


def test_blurred_photo_is_a_png_of_the_same_page_size_changed():
    photo = make_blurred_photo("clean")
    image = Image.open(io.BytesIO(photo))
    assert image.format == "PNG" and image.size[1] >= 1000
    assert photo != render_sample("clean")


def test_receipt_is_narrow_and_has_no_invoice_number_label():
    image = Image.open(io.BytesIO(make_receipt()))
    assert image.format == "PNG" and image.size[0] < 900
    assert "invoice_number" not in SAMPLE_TRUTH["receipt"]
    assert {"vendor_name", "total", "tax"} <= set(SAMPLE_TRUTH["receipt"])


def test_a_pdf_sample_exists_for_every_name():
    for name in NAMES:
        assert make_pdf_sample(name)[:5] == b"%PDF-"


def test_the_clean_sample_has_every_field_verified(client):
    doc = create(client, "clean")
    expected = [f for f in doc["fields"]]
    assert {f["field"] for f in expected} == set(SAMPLE_TRUTH["clean"])
    assert [f["field"] for f in expected if f["status"] not in ("verified", "healed")] == []


@pytest.mark.parametrize("name", ["blurred_total", "wrong_total", "missing_total", "bad_gstin"])
def test_defective_samples_fail_only_the_intended_fields(client, name):
    doc = create(client, name)
    failed = {f["field"] for f in doc["fields"] if f["status"] == "not_recoverable"}
    intended = {
        "blurred_total": set(),  # the total is derived
        "wrong_total": {"subtotal", "tax", "total"},
        "missing_total": set(),  # the total is derived
        "bad_gstin": {"gstin"},
    }[name]
    assert failed == intended


def test_the_pipeline_wires_the_new_fields(client):
    doc = create(client, "clean")
    got = {f["field"]: f["final_value"] for f in doc["fields"]}
    assert got == SAMPLE_TRUTH["clean"]
    assert doc["tax_inclusive"] is False
    rate = next(f for f in doc["fields"] if f["field"] == "tax_rate")
    assert any(c.startswith("tax_rate") for c in rate["checks_passed"])
