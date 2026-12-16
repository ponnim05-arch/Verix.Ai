"""T3 C: JSON, CSV and PDF exports of the same report agree, are safe and are valid files."""

import csv
import io
import re
import uuid

import pymupdf
import pytest
from fastapi.testclient import TestClient

from app.export import CSV_COLUMNS
from docfactory import make_client, not_recoverable, recovery_event, rich_fields, store_doc, verified


@pytest.fixture
def env(tmp_path):
    return make_client(tmp_path)


def rich_doc(client, app, **kw):
    return store_doc(
        client, app, rich_fields(),
        recovery_events=[recovery_event("total", 1), recovery_event("total", 2, recovered_value="25,000.00", outcome="recovered")],
        **kw,
    )


def pdf_doc(response):
    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == "application/pdf"
    assert response.content.startswith(b"%PDF")
    return pymupdf.open(stream=response.content, filetype="pdf")


def pdf_text(doc):
    return "\n".join(page.get_text() for page in doc)


def flat(text):
    return re.sub(r"\s+", " ", text)


def parse_csv(text):
    return list(csv.reader(io.StringIO(text)))


# --- JSON ---


def test_single_json_keeps_the_document_result_and_adds_the_report(env):
    client, app = env
    doc_id = rich_doc(client, app)
    stored = client.get(f"/api/documents/{doc_id}").json()
    body = client.get(f"/api/documents/{doc_id}/export?format=json").json()
    assert body["id"] == doc_id and body["fields"] == stored["fields"] and body["events"] == stored["events"]
    report = body["report"]
    assert report["app"] == "VERIX" and report["scope"] == "document" and report["documents"][0]["id"] == doc_id
    assert report["summary"]["fields"] == 7
    assert {r["field"]: r["kind"] for r in report["documents"][0]["recoveries"]} == {
        "invoice_number": "healed", "total": "derived", "vendor_name": "from_history"}


def test_library_json_is_still_a_list_of_documents_each_with_a_report(env):
    client, app = env
    a, b = rich_doc(client, app), rich_doc(client, app)
    body = client.get("/api/export?format=json").json()
    assert isinstance(body, list) and {d["id"] for d in body} == {a, b}
    assert all(d["report"]["documents"][0]["id"] == d["id"] for d in body)


# --- CSV ---


def test_csv_keeps_the_old_columns_in_order_and_appends_the_new_ones(env):
    client, app = env
    rows = parse_csv(client.get(f"/api/documents/{rich_doc(client, app)}/export?format=csv").text)
    assert rows[0][:7] == ["document_id", "filename", "field", "status", "original_value", "final_value", "verification"]
    assert rows[0][7:] == [
        "confidence_score", "confidence_level", "recovery_status", "validation_result", "source_page", "method", "evidence",
    ]
    assert list(CSV_COLUMNS) == rows[0] and all(len(r) == 14 for r in rows)
    by_field = {r[2]: dict(zip(rows[0], r)) for r in rows[1:]}
    assert by_field["subtotal"]["source_page"] == "1" and by_field["subtotal"]["recovery_status"] == "not_needed"
    assert by_field["date"]["confidence_score"] == "" and by_field["date"]["source_page"] == "1"
    assert by_field["invoice_number"]["recovery_status"] == "healed"
    assert by_field["invoice_number"]["status"] == "healed" and by_field["total"]["status"] == "derived"
    assert by_field["vendor_name"]["status"] == "from_history" and by_field["date"]["status"] == "not_recoverable"
    assert by_field["total"]["method"] == "derive" and by_field["total"]["evidence"].startswith("subtotal + tax")
    assert by_field["vendor_name"]["method"] == "history" and "earlier documents" in by_field["vendor_name"]["evidence"]
    assert by_field["date"]["method"] == ""


def test_csv_neutralises_formulas_in_every_cell(env):
    client, app = env
    fields = [
        verified("subtotal", "=1+1"), not_recoverable("customer_name", "@SUM(A1)"),
        not_recoverable("tax", "-5"),
    ]
    doc_id = store_doc(client, app, fields, filename='=HYPERLINK("x").png')
    text = client.get(f"/api/documents/{doc_id}/export?format=csv").text
    rows = parse_csv(text)
    assert rows[1][1] == "'=HYPERLINK(\"x\").png" and rows[1][4] == "'=1+1"
    assert all(not cell.startswith(("=", "+", "-", "@", "\t", "\r")) for row in rows for cell in row)


# --- PDF ---


def test_single_pdf_is_valid_with_safe_headers(env):
    client, app = env
    doc_id = rich_doc(client, app, filename="../../etc/passwd\r\n.png")
    response = client.get(f"/api/documents/{doc_id}/export?format=pdf")
    pdf = pdf_doc(response)
    assert pdf.page_count >= 1
    assert response.headers["content-disposition"] == f'attachment; filename="verix-report-{doc_id}.pdf"'
    text = flat(pdf_text(pdf))
    assert "VERIX — Verification Report" in text and "Page 1 of" in text
    assert re.search(r"Generated \d{4}-\d\d-\d\dT", text)
    for heading in ("Summary", "Fields", "Validation failures", "Recovery history", "Original and filled values",
                    "Final outcome"):
        assert heading in text, heading
    assert "Human corrections" not in text
    for label in ("Verified", "Auto-healed", "Derived (calculated)", "Filled from history", "Not recoverable"):
        assert label in text, label


def test_pdf_agrees_with_json_and_csv_for_the_same_document(env):
    client, app = env
    doc_id = rich_doc(client, app)
    report = client.get(f"/api/documents/{doc_id}/export?format=json").json()["report"]
    rows = parse_csv(client.get(f"/api/documents/{doc_id}/export?format=csv").text)
    header, data = rows[0], [dict(zip(rows[0], r)) for r in rows[1:]]
    doc = report["documents"][0]
    summary = report["summary"]
    # CSV vs JSON: one row per field, same raw status and final value
    assert [r["field"] for r in data] == [f["field"] for f in doc["fields"]]
    for csv_row, row in zip(data, doc["fields"]):
        assert csv_row["status"] == row["status"] and csv_row["final_value"] == (row["final_value"] or "")
        assert csv_row["method"] == (row["method"] or "") and csv_row["evidence"] == (row["evidence_summary"] or "")
        assert csv_row["recovery_status"] == row["recovery_status"] and csv_row["validation_result"] == row["validation_result"]
    assert sum(r["status"] == "verified" for r in data) == summary["verified"]
    for status, key in (("healed", "healed"), ("derived", "derived"), ("from_history", "from_history"),
                        ("not_recoverable", "not_recoverable")):
        assert sum(r["status"] == status for r in data) == summary[key], status
    # PDF vs JSON: summary numbers, and per field the status label and final value
    text = pdf_text(pdf_doc(client.get(f"/api/documents/{doc_id}/export?format=pdf")))
    lines = [l.strip() for l in text.splitlines()]
    for label, key in (
        ("Total fields", "fields"), ("Verified", "verified"), ("Auto-healed", "healed"),
        ("Derived", "derived"), ("Filled from history", "from_history"), ("Not recoverable", "not_recoverable"),
        ("Validations failed", "validations_failed"), ("Recovery attempts", "attempts"),
    ):
        assert lines[lines.index(label) + 1] == str(summary[key]), label
    assert summary["outcome_label"] in flat(text)
    flat_text = flat(text)
    for row in doc["fields"]:
        assert row["status_label"] in flat_text
        assert row["field"] in flat_text
        if row["final_value"]:
            assert row["final_value"] in flat_text
    assert header[3] == "status"
    # derived and history values are labelled as such in every format, with how they were obtained
    assert "Derived (calculated)" in flat_text and "subtotal + tax" in flat_text
    assert "verified in earlier documents" in flat_text


def test_pdf_wraps_long_values_and_stays_inside_the_page(env):
    client, app = env
    long = "A" * 200
    spaced = " ".join(["word"] * 40)
    fields = [not_recoverable(f"field_{i}", long if i % 2 else spaced) for i in range(60)]
    doc_id = store_doc(client, app, fields, filename="f" * 120 + ".png")
    pdf = pdf_doc(client.get(f"/api/documents/{doc_id}/export?format=pdf"))
    assert pdf.page_count > 2  # many fields: the table runs over several pages
    for page in pdf:
        for x0, y0, x1, y1, *_ in page.get_text("words"):
            assert 0 <= x0 and x1 <= page.rect.width - 10 and 0 <= y0 and y1 <= page.rect.height, (x1, page.rect.width)
    # repeated header row: every page of the field table starts with the column titles
    assert sum("Extracted value" in p.get_text() for p in pdf) >= 2
    assert re.sub(r"\s", "", pdf_text(pdf)).count("A" * 200) >= 1  # a long value survives, only wrapped


def test_library_pdf_has_a_summary_page_then_a_section_per_document_over_many_pages(env):
    client, app = env
    ids = []
    for n in range(6):
        ids.append(store_doc(client, app, rich_fields(), filename=f"inv-{n}.png"))
    response = client.get("/api/export?format=pdf")
    pdf = pdf_doc(response)
    assert response.headers["content-disposition"] == 'attachment; filename="verix-report.pdf"'
    assert pdf.page_count >= 7
    text = flat(pdf_text(pdf))
    assert "Library report" in text and "6 documents" in text
    for n in range(6):
        assert f"inv-{n}.png" in text
    assert re.search(rf"Page {pdf.page_count} of {pdf.page_count}", text)


def test_pdf_with_non_latin_text_does_not_crash_and_other_exports_keep_it(env):
    client, app = env
    fields = [not_recoverable("customer_name", "नमस्ते 中文 \u0007bell ☃")]
    doc_id = store_doc(client, app, fields, filename="日本語.png")
    pdf = pdf_doc(client.get(f"/api/documents/{doc_id}/export?format=pdf"))
    text = pdf_text(pdf)
    assert "?" in text and "中文" not in text and "\u0007" not in text
    assert "中文" in client.get(f"/api/documents/{doc_id}/export?format=csv").text


def test_pdf_escapes_markup_in_values(env):
    client, app = env
    doc_id = store_doc(client, app, [not_recoverable("customer_name", "<b>Acme</b> & <font size=99>x")])
    text = flat(pdf_text(pdf_doc(client.get(f"/api/documents/{doc_id}/export?format=pdf"))))
    assert "<b>Acme</b> & <font size=99>x" in text


def test_empty_library_pdf_is_a_valid_short_pdf(env):
    client, _ = env
    pdf = pdf_doc(client.get("/api/export?format=pdf"))
    assert pdf.page_count == 1 and "0 documents" in flat(pdf_text(pdf))


def test_pdf_contains_no_secrets(env, monkeypatch):
    client, app = env
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-SECRET-111")
    monkeypatch.setenv("NVIDIA_API_KEY", "nvapi-SECRET-222")
    response = client.get(f"/api/documents/{rich_doc(client, app)}/export?format=pdf")
    assert b"SECRET" not in response.content and "SECRET" not in pdf_text(pdf_doc(response))


def test_unknown_format_message_and_status(env):
    client, app = env
    doc_id = rich_doc(client, app)
    for url in (f"/api/documents/{doc_id}/export?format=xml", "/api/export?format=docx", "/api/export?format=PDF"):
        response = client.get(url)
        assert response.status_code == 400 and response.json()["detail"] == "Unknown format. Use json, csv or pdf."


def test_pdf_of_another_workspace_or_missing_document_is_404(env):
    client, app = env
    doc_id = rich_doc(client, app)
    assert TestClient(app).get(f"/api/documents/{doc_id}/export?format=pdf").status_code == 404
    assert client.get(f"/api/documents/{'0' * 32}/export?format=pdf").status_code == 404
    # the stranger's library report does not list this workspace's documents
    stranger = TestClient(app)
    assert pdf_doc(stranger.get("/api/export?format=pdf")).page_count == 1


def test_pdf_export_never_writes(env):
    client, app = env
    doc_id = rich_doc(client, app)
    before = client.get(f"/api/documents/{doc_id}").json()
    client.get(f"/api/documents/{doc_id}/export?format=pdf")
    client.get("/api/export?format=pdf")
    assert client.get(f"/api/documents/{doc_id}").json() == before


@pytest.mark.parametrize("fmt", ["json", "csv", "pdf"])
def test_a_storage_failure_is_the_fixed_503_not_a_traceback(env, monkeypatch, fmt):
    from app.db import StorageUnavailable

    client, app = env
    doc_id = rich_doc(client, app)

    def boom(*args, **kwargs):
        raise StorageUnavailable("secret internal detail /var/db")

    monkeypatch.setattr(app.state.store, "get", boom)
    for url in (f"/api/documents/{doc_id}/export?format={fmt}", f"/api/export?format={fmt}"):
        response = TestClient(app, raise_server_exceptions=False, cookies=client.cookies).get(url)
        assert response.status_code == 503 and response.json() == {"detail": "Storage is unavailable. Try again shortly."}
        assert "secret" not in response.text


@pytest.mark.parametrize("fmt", ["json", "csv", "pdf"])
def test_a_stored_row_that_fails_to_load_is_the_fixed_503(env, monkeypatch, fmt):
    client, app = env
    doc_id = rich_doc(client, app)
    monkeypatch.setattr(app.state.store.backend, "get_document", lambda ws, i: {"id": i, "fields": "garbage"})
    for url in (f"/api/documents/{doc_id}/export?format={fmt}", f"/api/export?format={fmt}"):
        response = TestClient(app, raise_server_exceptions=False, cookies=client.cookies).get(url)
        assert response.status_code == 503 and response.json() == {"detail": "Storage is unavailable. Try again shortly."}
        assert "garbage" not in response.text and "Traceback" not in response.text


def test_single_pdf_page_one_is_not_left_mostly_empty_and_validation_is_consistent(env):
    """The Fields table starts on page 1; a verified field is never 'failed' because of another field's check."""
    client, app = env
    fields = [verified("invoice_number", "INV-001"), verified("date", "01/01/2025"), verified("subtotal", "1,000.00"),
              verified("tax", "180.00"), not_recoverable("total", None), verified("customer_name", "Acme")]
    doc_id = store_doc(client, app, fields)
    pdf = pdf_doc(client.get(f"/api/documents/{doc_id}/export?format=pdf"))
    page1 = flat(pdf[0].get_text())
    assert "Document: invoice.png" in page1 and "Fields" in page1 and "customer_name" in page1
    # JSON, CSV agree: invoice_number/date passed, total failed, customer_name not checked
    rows = {r["field"]: r["validation_result"]
            for r in client.get(f"/api/documents/{doc_id}/export?format=json").json()["report"]["documents"][0]["fields"]}
    assert rows["invoice_number"] == "passed" and rows["date"] == "passed"
    assert rows["total"] == "failed" and rows["customer_name"] == "not_checked"
    csv_rows = parse_csv(client.get(f"/api/documents/{doc_id}/export?format=csv").text)
    head = csv_rows[0]
    by_field = {r[head.index("field")]: r[head.index("validation_result")] for r in csv_rows[1:]}
    assert by_field["invoice_number"] == "passed" and by_field["total"] == "failed"
