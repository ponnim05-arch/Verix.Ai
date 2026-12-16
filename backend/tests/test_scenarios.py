"""The required scenarios (the human-review and manual-recovery ones were removed with those features), one clearly named test each, through the real API (TestClient).

Documents come from the generated demo invoices (`app.samples`, the same ones the Samples page uses) or a blank
image; a recovery that succeeds is made with a controlled vision provider (`FakeVision`: it only answers when the
pipeline asks, and the answer must still be confirmed by a rule). The database is the real encrypted SQLite store
(the autouse fixture in conftest). Nothing here is skipped.
"""

import csv
import io
import re

import cv2
import numpy as np
import pymupdf
import pytest
from fastapi.testclient import TestClient

from app.export import neutralise
from app.main import create_app
from docfactory import follow
from app.recovery import NullVisionProvider
from docfactory import make_client as make_stored_client, rich_fields, store_doc

NO_VISION = {"X-Vision-Provider": "none"}  # the upload itself uses no vision model; recovery uses the server's
STORAGE_DOWN = {"detail": "Storage is unavailable. Try again shortly."}
NOT_FOUND = {"detail": "Document not found."}


class FakeVision:
    """A controlled vision model: answers every region with `reply` (a real provider would read the pixels)."""

    def __init__(self, reply: str = "25,000.00"):
        self.reply, self.calls = reply, 0

    def read_region(self, image, field):
        self.calls += 1
        return self.reply


def make_client(tmp_path, vision=None):
    app = create_app(inline_jobs=True, data_dir=tmp_path / "data", vision=vision if vision is not None else NullVisionProvider())
    client = TestClient(app, raise_server_exceptions=False)
    client.get("/api/health")  # mints the workspace cookie
    return client, app


def upload_sample(client, name):
    created = client.post(f"/api/samples/{name}", headers=NO_VISION)
    assert created.status_code == 202, created.text
    response = follow(client, created)
    assert response.status_code == 200, response.text
    return response.json()


def field(doc, name):
    return next(f for f in doc["fields"] if f["field"] == name)


def validation(doc, rule):
    return next(v for v in doc["validations"] if v["rule"] == rule)


def get(client, doc_id):
    response = client.get(f"/api/documents/{doc_id}")
    assert response.status_code == 200
    return response.json()


def blank_png(path):
    cv2.imwrite(str(path), np.full((2339, 1654, 3), 255, np.uint8))
    return path.read_bytes()


def pdf_of(response):
    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == "application/pdf"
    assert response.content.startswith(b"%PDF")
    return pymupdf.open(stream=response.content, filetype="pdf")


def flat(text):
    return re.sub(r"\s+", " ", text)


def csv_rows(text):
    rows = list(csv.reader(io.StringIO(text)))
    return [dict(zip(rows[0], r)) for r in rows[1:]]


# ----------------------------------------------------------------------------- 1. normal clean document
def test_scenario_01_normal_clean_document(tmp_path):
    client, _ = make_client(tmp_path)
    doc = upload_sample(client, "clean")
    assert len(doc["fields"]) == 12  # discount and shipping are not printed on the sample, so have no record
    read = doc["fields"]
    assert all(f["status"] in ("verified", "healed") for f in read)
    assert field(doc, "vendor_name")["status"] == "verified"
    assert doc["processing"] == "done" and doc["outcome"] == "complete"
    assert doc["summary"]["not_recoverable"] == 0 and doc["summary"]["validations_failed"] == 0
    assert all(v["status"] == "passed" for v in doc["validations"])
    for f in read:
        assert f["confidence"]["estimated"] is True and f["confidence"]["signals"]  # real signals, labelled estimated
        assert f["source"]["page"] == 1 and f["source"]["bbox"]  # evidence points at the page
    assert client.get("/api/stats").json()["not_recoverable"] == 0


# ----------------------------------------------------------------------------- 2. low-confidence field
def test_scenario_02_low_confidence_field_is_never_verified(tmp_path):
    client, _ = make_client(tmp_path)
    doc = upload_sample(client, "blurred_total")
    total = field(doc, "total")
    first = total["recovery_history"][0]
    assert first["method"] == "ocr" and (first["confidence"] is None or first["confidence"] < 0.60)
    # the weak reading never becomes the value: nothing re-read passed the gate, so the total is calculated, labelled so
    assert total["status"] == "derived" and total["final_value"] != first["result"]
    assert total["evidence"]["kind"] == "formula" and total["confidence"] is None
    # and nothing that is verified is low
    assert all(f["confidence"]["level"] != "low" for f in doc["fields"] if f["status"] == "verified")


# ----------------------------------------------------------------------------- 3. invalid GSTIN
def test_scenario_03_invalid_gstin_is_flagged_and_not_verified(tmp_path):
    client, _ = make_client(tmp_path)
    doc = upload_sample(client, "bad_gstin")
    gstin = field(doc, "gstin")
    assert gstin["status"] == "not_recoverable" and gstin["final_value"] is None
    assert gstin["original_value"].startswith("27AAPFU0939F1Z")  # the reading is kept
    check = validation(doc, "gstin")
    assert check["status"] == "failed" and check["failing_fields"] == ["gstin"]
    assert "check character" in check["reason"] and check["suggestion"] and check["expected"]
    assert doc["outcome"] == "partial" and doc["summary"]["validations_failed"] >= 1
    others = [f for f in doc["fields"] if f["field"] not in ("gstin", "vendor_name")]
    assert all(f["status"] == "verified" for f in others)  # nothing else is dragged in


# ----------------------------------------------------------------------------- 4. arithmetic mismatch
def test_scenario_04_arithmetic_mismatch_never_verifies_or_invents_a_value(tmp_path):
    client, _ = make_client(tmp_path)
    doc = upload_sample(client, "wrong_total")
    totals = validation(doc, "totals")
    assert totals["status"] == "failed"
    assert totals["failing_fields"] == ["subtotal", "tax", "total"]  # all three amounts are possible causes
    assert "25000.00" in totals["reason"] and "26000.00" in totals["reason"]  # expected against read
    for name in ("subtotal", "tax", "total"):
        f = field(doc, name)
        assert f["status"] == "not_recoverable" and f["final_value"] is None
    assert field(doc, "total")["original_value"] == "Rs. 26,000.00"  # the printed value, not the computed one
    assert doc["outcome"] == "partial"


# ----------------------------------------------------------------------------- 5. OCR failure / unreadable region
def test_scenario_05_unreadable_region_invents_nothing(tmp_path):
    client, _ = make_client(tmp_path)
    doc = upload_sample(client, "blurred_total")
    total = field(doc, "total")
    assert not total["original_value"] or "25,000" not in total["original_value"]  # nothing read is replaced
    events = [e for e in doc["recovery_events"] if e["field"] == "total"]
    rereads = [e for e in events if e["method"] not in ("derive", "vision_model")]
    assert rereads and all(e["outcome"] == "unsuccessful" for e in rereads)  # the region stayed unreadable
    assert [e["outcome"] for e in events if e["method"] == "vision_model"] == ["skipped"]  # no provider
    # the value is not a reading: it is calculated from verified amounts, with the formula and inputs stored
    assert total["status"] == "derived" and events[-1]["method"] == "derive"
    assert total["evidence"]["inputs"]["subtotal"] == field(doc, "subtotal")["final_value"]


def test_scenario_05_a_blank_image_reads_nothing_and_invents_nothing(tmp_path):
    client, _ = make_client(tmp_path)
    created = client.post("/api/documents", files={"file": ("blank.png", blank_png(tmp_path / "blank.png"))},
                          headers=NO_VISION)
    assert created.status_code == 202
    doc = follow(client, created).json()
    assert all(f["final_value"] is None and not f["original_value"] for f in doc["fields"])  # no invented value
    assert all(f["status"] == "not_recoverable" and f["reason"].startswith("Not found on the document") for f in doc["fields"])
    assert doc["outcome"] == "partial" and doc["summary"]["not_recoverable"] == len(doc["fields"])
    assert doc["summary"]["verified"] == 0


# ----------------------------------------------------------------------------- 6. successful recovery
def test_scenario_06_successful_recovery_is_rule_confirmed_and_logged(tmp_path):
    vision = FakeVision("25,000.00")
    client, _ = make_client(tmp_path, vision=vision)
    created = client.post("/api/samples/blurred_total")  # the server's vision model is used for the upload
    assert created.status_code == 202
    result = follow(client, created).json()
    total = field(result, "total")
    assert vision.calls >= 1
    assert total["status"] == "healed" and total["method"] == "vision_model"
    assert total["final_value"] == "25,000.00"
    assert validation(result, "totals")["status"] == "passed"  # a rule confirmed the re-read value
    events = [e for e in result["recovery_events"] if e["field"] == "total"]
    assert events[-1]["outcome"] == "recovered" and events[-1]["recovered_value"] == "25,000.00"
    assert events[-1]["validation_result"] == "passed" and events[-1]["method"] == "vision_model"
    assert all(e["outcome"] != "recovered" for e in events[:-1])
    assert get(client, result["id"]) == result  # what was returned is what is stored


def test_scenario_06_a_re_read_that_no_rule_confirms_is_not_accepted(tmp_path):
    """The other half of 'successful': a vision answer that does not satisfy the totals rule is never a final value."""
    client, _ = make_client(tmp_path, vision=FakeVision("30,000.00"))
    result = follow(client, client.post("/api/samples/blurred_total")).json()
    total = field(result, "total")
    assert total["final_value"] != "30,000.00" and total["status"] != "healed"
    assert all(e["outcome"] != "recovered" for e in result["recovery_events"] if e["field"] == "total" and e["method"] == "vision_model")
    assert total["status"] == "derived"  # calculated from the verified subtotal and tax instead, and labelled so


# ----------------------------------------------------------------------------- 7. unsuccessful recovery
def test_scenario_07_unsuccessful_recovery_preserves_the_original(tmp_path):
    client, _ = make_client(tmp_path)  # no vision model: the cheaper strategies are all that can run
    doc = upload_sample(client, "wrong_total")
    total = field(doc, "total")
    assert total["status"] == "not_recoverable" and total["final_value"] is None
    assert total["original_value"] == "Rs. 26,000.00"  # preserved
    events = [e for e in doc["recovery_events"] if e["field"] == "total"]
    assert events and "recovered" not in {e["outcome"] for e in events}
    assert {e["outcome"] for e in events} == {"unsuccessful", "skipped"}
    assert {e["method"] for e in events if e["outcome"] == "skipped"} == {"vision_model"}  # no provider configured
    assert all(e["original_value"] == "Rs. 26,000.00" for e in events)
    assert doc["outcome"] == "partial"


# ----------------------------------------------------------------------------- 11-13. exports
@pytest.fixture
def exported(tmp_path):
    """A document with failed checks and recovery attempts, so every export section has content."""
    client, _ = make_client(tmp_path)
    doc = upload_sample(client, "wrong_total")
    return client, doc["id"]


def test_scenario_11_pdf_export(exported):
    client, doc_id = exported
    response = client.get(f"/api/documents/{doc_id}/export?format=pdf")
    pdf = pdf_of(response)
    assert response.headers["content-disposition"] == f'attachment; filename="verix-report-{doc_id}.pdf"'
    text = flat("\n".join(page.get_text() for page in pdf))
    for heading in ("VERIX — Verification Report", "Fields", "Validation failures", "Recovery history",
                    "Final outcome"):
        assert heading in text, heading
    assert "Human corrections" not in text
    assert "sample-wrong_total.png" in text and "Partial" in text and "Not recoverable" in text
    assert "Rs. 26,000.00" in text  # the printed reading, never presented as a final value
    assert "Page 1 of" in text


def test_scenario_12_csv_export(exported):
    client, doc_id = exported
    response = client.get(f"/api/documents/{doc_id}/export?format=csv")
    assert response.status_code == 200 and response.headers["content-type"].startswith("text/csv")
    rows = csv_rows(response.text)
    assert [r["field"] for r in rows] == [
        "invoice_number", "date", "vendor_name", "vendor_address", "vendor_phone", "vendor_email", "gstin",
        "customer_name", "subtotal", "tax_rate", "tax", "total"]
    for column in ("confidence_score", "confidence_level", "recovery_status", "validation_result", "source_page"):
        assert column in rows[0]
    assert "human_decision" not in rows[0]
    total = next(r for r in rows if r["field"] == "total")
    assert total["status"] == "not_recoverable" and total["final_value"] == ""
    assert total["validation_result"] == "failed"  # total itself is a cause of the failed totals check
    assert next(r for r in rows if r["field"] == "date")["validation_result"] == "passed"


def test_scenario_13_json_export_and_all_three_formats_agree(exported):
    client, doc_id = exported
    body = client.get(f"/api/documents/{doc_id}/export?format=json").json()
    assert body["id"] == doc_id and body["report"]["scope"] == "document"
    report = body["report"]
    doc = report["documents"][0]
    assert report["document_count"] == 1
    assert doc["recovery_events"] and doc["validations"]
    rows = csv_rows(client.get(f"/api/documents/{doc_id}/export?format=csv").text)
    text = flat("\n".join(page.get_text() for page in pdf_of(client.get(f"/api/documents/{doc_id}/export?format=pdf"))))
    # JSON == CSV, row for row
    assert [r["field"] for r in rows] == [f["field"] for f in doc["fields"]]
    for csv_row, row in zip(rows, doc["fields"]):
        assert csv_row["status"] == row["status"]
        assert csv_row["final_value"] == neutralise(row["final_value"] or "")  # a "+91 ..." phone gets the formula guard
        assert csv_row["recovery_status"] == row["recovery_status"]
        assert csv_row["validation_result"] == row["validation_result"]
    # JSON == PDF: states, values, summary numbers
    for row in doc["fields"]:
        assert row["field"] in text and row["status_label"] in text
        if row["final_value"]:
            assert row["final_value"] in text
    summary = report["summary"]
    lines = [line.strip() for page in pdf_of(client.get(f"/api/documents/{doc_id}/export?format=pdf")) for line in
             page.get_text().splitlines()]
    for label, key in (("Total fields", "fields"), ("Verified", "verified"), ("Not recoverable", "not_recoverable"),
                       ("Validations failed", "validations_failed")):
        assert lines[lines.index(label) + 1] == str(summary[key]), label
    # and the stored result says the same
    stored = get(client, doc_id)
    assert stored["summary"] == {k: v for k, v in summary.items() if k in stored["summary"]}


# ----------------------------------------------------------------------------- 14. multi-page PDF
def test_scenario_14_multi_page_pdf_from_many_documents_and_from_long_text(tmp_path):
    client, app = make_stored_client(tmp_path)
    for n in range(14):
        store_doc(client, app, rich_fields(), filename=f"invoice-{n:02d}.png")
    library = pdf_of(client.get("/api/export?format=pdf"))
    assert library.page_count > 1
    text = flat("\n".join(page.get_text() for page in library))
    assert "invoice-00.png" in text and "invoice-13.png" in text  # every document is in it
    assert f"Page {library.page_count} of {library.page_count}" in text  # numbered to the end

    # one document with a very long customer name and many recovery events also flows onto further pages
    from docfactory import recovery_event, not_recoverable

    long_fields = rich_fields()
    long_fields[6] = not_recoverable("customer_name", "Acme Trading Company " * 40)
    events = [recovery_event("total", n, run=1 + n // 5) for n in range(1, 31)]
    doc_id = store_doc(client, app, long_fields, filename="long.png", recovery_events=events)
    single = pdf_of(client.get(f"/api/documents/{doc_id}/export?format=pdf"))
    assert single.page_count > 1
    single_text = flat("\n".join(page.get_text() for page in single))
    assert f"Page {single.page_count} of {single.page_count}" in single_text and "Final outcome" in single_text
    for page in single:  # nothing is clipped past the page edge
        assert all(block[2] <= page.rect.width + 0.5 for block in page.get_text("blocks"))


# ----------------------------------------------------------------------------- 15. missing document data
@pytest.mark.parametrize("path, method", [
    ("/api/documents/{id}", "get"), ("/api/documents/{id}/image", "get"),
    ("/api/documents/{id}/export?format=json", "get"), ("/api/documents/{id}/export?format=csv", "get"),
    ("/api/documents/{id}/export?format=pdf", "get"), ("/api/documents/{id}", "delete"),
])
def test_scenario_15_an_unknown_document_is_a_404_everywhere(tmp_path, path, method):
    client, _ = make_client(tmp_path)
    response = getattr(client, method)(path.format(id="f" * 32))
    assert response.status_code == 404
    if "image" not in path:
        assert response.json() == NOT_FOUND


def test_scenario_15_a_corrupted_stored_row_is_a_fixed_string_error_not_a_traceback(tmp_path, sqlite_backend):
    client, _ = make_client(tmp_path)
    doc = upload_sample(client, "clean")
    garbage = sqlite_backend._enc("result", doc["id"], b'{"id": "x", "fields": "not a list"}')
    sqlite_backend._conn.execute("UPDATE documents SET result = ?", (garbage,))
    sqlite_backend._conn.commit()
    for url in (f"/api/documents/{doc['id']}", f"/api/documents/{doc['id']}/export?format=json",
                f"/api/documents/{doc['id']}/export?format=csv", f"/api/documents/{doc['id']}/export?format=pdf",
                "/api/export?format=pdf"):
        response = client.get(url)
        assert response.status_code == 503, url
        assert response.json() == STORAGE_DOWN, url
        assert "fields" not in response.text and str(tmp_path) not in response.text


def test_scenario_15_a_document_with_no_fields_read_is_reported_without_inventing_values(tmp_path):
    client, _ = make_client(tmp_path)
    upload = client.post("/api/documents", files={"file": ("blank.png", blank_png(tmp_path / "blank.png"))},
                         headers=NO_VISION)
    assert upload.status_code == 202
    doc_id = upload.json()["id"]
    body = client.get(f"/api/documents/{doc_id}/export?format=json").json()
    assert all(r["original_value"] is None and r["final_value"] is None for r in body["report"]["documents"][0]["fields"])
    assert body["report"]["summary"]["outcome"] == "partial"
    rows = csv_rows(client.get(f"/api/documents/{doc_id}/export?format=csv").text)
    assert rows and all(r["final_value"] == "" and r["status"] == "not_recoverable" for r in rows)
    text = flat("\n".join(page.get_text() for page in pdf_of(client.get(f"/api/documents/{doc_id}/export?format=pdf"))))
    assert "(not read)" in text and "Not recoverable" in text


def test_scenario_15_a_stored_document_with_no_fields_at_all_still_exports(tmp_path):
    client, app = make_stored_client(tmp_path)
    doc_id = store_doc(client, app, [], filename="empty.png")
    assert client.get(f"/api/documents/{doc_id}").status_code == 200
    assert client.get(f"/api/documents/{doc_id}/export?format=json").status_code == 200
    assert client.get(f"/api/documents/{doc_id}/export?format=csv").status_code == 200
    text = flat("\n".join(page.get_text() for page in pdf_of(client.get(f"/api/documents/{doc_id}/export?format=pdf"))))
    assert "No fields were extracted." in text
