"""Background jobs: 202 + live result, failure handling, history wiring, related-document retry, startup resubmission."""

import json
import logging
import threading
import time

import httpx
import pytest
from fastapi.testclient import TestClient

from app import jobs
from app.db import Store
from app.events import iso_utc
from app.main import create_app, workspace_key
from app.recovery import NullVisionProvider
from app.rules import gstin_check_char
from app.samples import VALID_GSTIN, VENDOR_NAME, make_variant, render_sample
from app.pipeline import process_document
from app.schema import DocumentResult, Event, FieldStatus

RETRY_TEXT = "Retried automatically after a related document arrived"
FAILED_WARNING = "Processing failed. The document could not be read."
KEY = "sk-job-secret-key-5555"


def make_app(tmp_path, monkeypatch, *, inline=True, vision=None, http=None, store=None):
    monkeypatch.setenv("VERIX_UPLOADS_PER_10MIN", "0")
    monkeypatch.setenv("VERIX_UPLOADS_PER_IP_10MIN", "0")
    monkeypatch.setenv("VERIX_MAX_OCR_JOBS", "4")
    return create_app(
        data_dir=tmp_path / "data", vision=vision or NullVisionProvider(), http_client=http, store=store,
        inline_jobs=inline,
    )


def post_png(client, data, name="doc.png", headers=None):
    return client.post("/api/documents", files={"file": (name, data)}, headers=headers or {})


def wait_done(client, doc_id, timeout=90):
    end = time.monotonic() + timeout
    while True:
        body = client.get(f"/api/documents/{doc_id}").json()
        if body["processing"] in ("done", "failed"):
            return body
        assert time.monotonic() < end, "the job did not finish"
        time.sleep(0.05)


def upload(client, data, **kw):
    response = post_png(client, data, **kw)
    assert response.status_code == 202, response.text
    return wait_done(client, response.json()["id"])


def field(body, name):
    return next((f for f in body["fields"] if f["field"] == name), None)


def other_gstin():
    base = "27BBPFU0939F1Z"
    return base + gstin_check_char(base)


@pytest.fixture(scope="module")
def doc_a():
    return make_variant("clean")[0]


@pytest.fixture(scope="module")
def doc_b():
    """Same vendor and GSTIN as A, another invoice number; the vendor name is smudged beyond reading."""
    return make_variant("clean", texts={"invoice_number": "INV-2025-0043"}, smudge=("vendor_name",), smudge_radius=8)[0]


@pytest.fixture
def client(tmp_path, monkeypatch):
    return TestClient(make_app(tmp_path, monkeypatch))


# --- 202 and the live result ---


def test_upload_returns_202_then_done(client):
    response = post_png(client, render_sample("clean"))
    assert response.status_code == 202
    body = response.json()
    assert set(body) == {"id", "processing"} and body["processing"] == "queued"
    result = client.get(f"/api/documents/{body['id']}").json()
    assert result["processing"] == "done" and result["filename"] == "doc.png"
    assert len(result["fields"]) == 12 and result["outcome"] == "complete"


def test_samples_also_return_202(client):
    response = client.post("/api/samples/clean")
    assert response.status_code == 202 and response.json()["processing"] == "queued"
    assert wait_done(client, response.json()["id"])["processing"] == "done"


def test_queued_then_running_are_visible_before_completion(tmp_path, monkeypatch):
    app = make_app(tmp_path, monkeypatch, inline=False)
    client = TestClient(app)
    entered, release = threading.Event(), threading.Event()
    real = jobs.run_document

    def blocking(path, **kw):
        kw["progress"](Event(at=iso_utc(__import__("datetime").datetime.now()), kind="recovery", field="total",
                             message="Total unclear -> enhanced image"))
        entered.set()
        assert release.wait(30)
        return real(path, **kw)

    monkeypatch.setattr(jobs, "run_document", blocking)
    created = post_png(client, render_sample("clean"))
    assert created.status_code == 202
    doc_id = created.json()["id"]
    assert entered.wait(30)
    live = client.get(f"/api/documents/{doc_id}").json()
    assert live["processing"] == "running" and live["outcome"] == "processing" and live["fields"] == []
    assert any(e["message"] == "Total unclear -> enhanced image" for e in live["events"])  # steps are live
    assert client.get("/api/documents").json()[0]["processing"] == "running"
    release.set()
    assert wait_done(client, doc_id)["processing"] == "done"


def test_the_ocr_slot_is_held_by_the_job_not_the_request(tmp_path, monkeypatch):
    app = make_app(tmp_path, monkeypatch, inline=False)
    client = TestClient(app)
    entered, release = threading.Event(), threading.Event()
    real = jobs.run_document

    def blocking(path, **kw):
        entered.set()
        assert release.wait(30)
        return real(path, **kw)

    monkeypatch.setattr(jobs, "run_document", blocking)
    slots = app.state.ocr_slots
    post_png(client, render_sample("clean"))
    assert entered.wait(30)
    held = [slots.acquire(blocking=False) for _ in range(4)]
    assert held.count(True) == 3  # one of the four is held by the running job after the request returned
    for ok in held:
        if ok:
            slots.release()
    release.set()
    doc_id = client.get("/api/documents").json()[0]["id"]
    wait_done(client, doc_id)
    deadline = time.monotonic() + 5
    while not all([slots.acquire(blocking=False) for _ in range(4)]):  # the job frees its slot just after `done`
        assert time.monotonic() < deadline
        time.sleep(0.05)


def test_progress_events_are_capped(tmp_path, monkeypatch):
    app = make_app(tmp_path, monkeypatch)
    client = TestClient(app)
    real = jobs.run_document

    def chatty(path, **kw):
        for i in range(500):
            kw["progress"](Event(at="2026-01-01T00:00:00Z", kind="recovery", message=f"step {i}"))
        return real(path, **kw)

    monkeypatch.setattr(jobs, "run_document", chatty)
    body = upload(client, render_sample("clean"))
    assert body["processing"] == "done" and len(body["events"]) <= 300


# --- failure ---


def test_job_failure_marks_failed(client, monkeypatch):
    def boom(path, **kw):
        raise RuntimeError(f"/secret/path and {KEY}")

    monkeypatch.setattr(jobs, "run_document", boom)
    body = upload(client, render_sample("clean"))
    assert body["processing"] == "failed" and body["outcome"] == "failed"
    assert body["warnings"] == [FAILED_WARNING]
    assert "/secret/path" not in json.dumps(body) and KEY not in json.dumps(body)


def test_a_job_stopped_by_a_base_exception_is_not_left_running(client, monkeypatch):
    class Stop(BaseException):  # not an Exception: e.g. a thread being torn down
        pass

    def stop(path, **kw):
        raise Stop()

    monkeypatch.setattr(jobs, "run_document", stop)
    body = upload(client, render_sample("clean"))
    assert body["processing"] == "failed" and body["warnings"] == [FAILED_WARNING]


def test_a_queued_row_without_a_page_image_ends_failed(tmp_path, monkeypatch, sqlite_backend):
    store = Store(sqlite_backend)
    store.save("w" * 64, DocumentResult(id="d" * 32, filename="x.png", fields=[], rule_results=[], processing="queued"),
               render_sample("clean"))
    monkeypatch.setattr(Store, "image_bytes", lambda self, ws, doc_id: None)
    make_app(tmp_path, monkeypatch, inline=True, store=store)
    assert store.get("w" * 64, "d" * 32).processing == "failed"
    assert store.iter_queued() == []


def test_ocr_unavailable_marks_the_job_failed_with_its_own_message(client, monkeypatch):
    from app.pipeline import OcrUnavailable

    def missing(path, **kw):
        raise OcrUnavailable("/usr/bin/tesseract missing")

    monkeypatch.setattr(jobs, "run_document", missing)
    body = upload(client, render_sample("clean"))
    assert body["processing"] == "failed"
    assert body["warnings"] == ["Text recognition is unavailable on the server."]


def test_a_failing_history_lookup_does_not_stick_the_job(client, monkeypatch):
    def broken(*a, **k):
        raise RuntimeError("history exploded")

    monkeypatch.setattr(jobs, "load_history", broken)
    body = upload(client, render_sample("clean"))
    assert body["processing"] == "done"  # healed without history, and said so
    assert any("history" in w.lower() for w in body["warnings"])


def test_a_failed_job_releases_its_slot_and_temp_file(tmp_path, monkeypatch):
    app = make_app(tmp_path, monkeypatch)
    client = TestClient(app)
    monkeypatch.setattr(jobs, "run_document", lambda path, **kw: (_ for _ in ()).throw(RuntimeError("x")))
    for _ in range(6):
        assert upload(client, render_sample("clean"))["processing"] == "failed"
    assert all(app.state.ocr_slots.acquire(blocking=False) for _ in range(4))
    assert list((tmp_path / "data" / "uploads").iterdir()) == []


def test_storage_failure_while_stubbing_is_a_503_and_nothing_queued(tmp_path, monkeypatch):
    app = make_app(tmp_path, monkeypatch)
    client = TestClient(app, raise_server_exceptions=False)

    def down(*a, **k):
        from app.db import StorageUnavailable

        raise StorageUnavailable("x")

    monkeypatch.setattr(app.state.store, "save", down)
    assert post_png(client, render_sample("clean")).status_code == 503
    assert all(app.state.ocr_slots.acquire(blocking=False) for _ in range(4))  # the slot was given back


# --- history wiring end to end ---


def test_history_fill_end_to_end(client, doc_a, doc_b):
    a = upload(client, doc_a)
    assert field(a, "vendor_name")["status"] == "verified" and field(a, "vendor_name")["final_value"] == VENDOR_NAME
    assert field(a, "gstin")["status"] == "verified"
    b = upload(client, doc_b)
    name = field(b, "vendor_name")
    assert name["status"] == "from_history" and name["final_value"] == VENDOR_NAME and name["method"] == "history"
    assert name["evidence"]["kind"] == "history" and name["evidence"]["source_documents"] == [a["id"]]
    assert name["original_value"] is None  # nothing was read: the first reading is kept as it was
    assert field(b, "gstin")["status"] in ("verified", "healed") and b["outcome"] == "complete"


def test_history_is_workspace_scoped(tmp_path, monkeypatch, doc_a, doc_b):
    app = make_app(tmp_path, monkeypatch)
    one, two = TestClient(app), TestClient(app)  # two cookie jars = two workspaces
    upload(one, doc_a)
    b = upload(two, doc_b)
    name = field(b, "vendor_name")
    assert name["status"] == "not_recoverable" and name["final_value"] is None


def test_filled_values_never_history_evidence(client, doc_a, doc_b):
    a = upload(client, doc_a)
    b = upload(client, doc_b)
    assert field(b, "vendor_name")["status"] == "from_history"
    assert client.delete(f"/api/documents/{a['id']}").status_code == 204  # only B (with a FILLED name) remains
    c = upload(client, make_variant("clean", texts={"invoice_number": "INV-2025-0044"}, smudge=("vendor_name",), smudge_radius=8)[0])
    assert field(c, "vendor_name")["status"] == "not_recoverable"
    assert field(c, "gstin")["status"] in ("verified", "healed")


def test_similar_name_with_a_different_gstin_is_not_used(client):
    for number in ("0050", "0051"):
        upload(client, make_variant("clean", texts={"invoice_number": f"INV-2025-{number}"})[0])
    other = make_variant(
        "clean", texts={"gstin": other_gstin(), "invoice_number": "INV-2025-0052"}, smudge=("vendor_name",), smudge_radius=8
    )[0]
    body = upload(client, other)
    assert field(body, "gstin")["status"] in ("verified", "healed") and field(body, "gstin")["final_value"] == other_gstin()
    assert field(body, "vendor_name")["status"] == "not_recoverable"


def test_the_invoice_number_is_never_copied_from_history(client, doc_a):
    upload(client, doc_a)
    same_vendor = make_variant("clean", smudge=("invoice_number",), texts={"customer_name": "Other Buyer Ltd"})[0]
    body = upload(client, same_vendor)
    number = field(body, "invoice_number")
    assert number["status"] == "not_recoverable" and number["final_value"] is None
    assert body["outcome"] == "partial"


# --- a later related document retries the earlier one ---


def test_later_related_document_triggers_retry(client, doc_a, doc_b):
    b = upload(client, doc_b)
    assert field(b, "vendor_name")["status"] == "not_recoverable"
    assert b["outcome"] == "partial"
    a = upload(client, doc_a)
    healed = client.get(f"/api/documents/{b['id']}").json()
    name = field(healed, "vendor_name")
    assert name["status"] == "from_history" and name["final_value"] == VENDOR_NAME
    assert name["evidence"]["source_documents"] == [a["id"]]
    assert healed["outcome"] == "complete" and healed["processing"] == "done"
    assert any(e["message"] == RETRY_TEXT for e in healed["events"])


def test_the_retry_is_idempotent_and_does_not_chain(tmp_path, monkeypatch, doc_a, doc_b):
    app = make_app(tmp_path, monkeypatch)
    client = TestClient(app)
    b = upload(client, doc_b)
    a = upload(client, doc_a)
    before = client.get(f"/api/documents/{b['id']}").json()
    runner = app.state.jobs
    ws = _rows(app)[0][0]
    assert jobs.retry_related(app.state.store, ws, a["id"], limits=runner.limits, history_max=100) == 0  # nothing left to fix
    assert client.get(f"/api/documents/{b['id']}").json() == before


def _rows(app):
    backend = app.state.store.backend
    return backend._conn.execute("SELECT workspace, id FROM documents").fetchall()


def test_retry_looks_at_most_twenty_documents_of_the_same_workspace(tmp_path, monkeypatch):
    from docfactory import not_recoverable, store_doc, verified

    app = make_app(tmp_path, monkeypatch)
    client = TestClient(app)
    client.get("/api/health")  # mints the workspace cookie
    other = TestClient(app)
    other.get("/api/health")
    for i in range(25):  # each has a vendor name nothing has settled
        store_doc(client, app, [verified("gstin", VALID_GSTIN), not_recoverable("vendor_name")], filename=f"d{i}.png")
    other_id = store_doc(other, app, [not_recoverable("vendor_name")])
    new_id = store_doc(client, app, [verified("gstin", VALID_GSTIN)])
    ws = workspace_key(client.cookies.get("verix_ws"))
    seen = []
    real = jobs.load_history

    def spy(store_, workspace, exclude_id, limit):
        seen.append((workspace, exclude_id))
        return real(store_, workspace, exclude_id, limit)

    monkeypatch.setattr(jobs, "load_history", spy)
    jobs.retry_related(app.state.store, ws, new_id, limits=app.state.jobs.limits, history_max=100)
    assert len(seen) == jobs.RETRY_LIMIT == 20
    assert other_id not in [i for _, i in seen] and new_id not in [i for _, i in seen]


# --- concurrency, dedupe, shutdown ---


def test_concurrent_uploads_of_the_same_vendor_do_not_crash_or_duplicate(tmp_path, monkeypatch, doc_a):
    app = make_app(tmp_path, monkeypatch, inline=False)
    client = TestClient(app)
    variants = [make_variant("clean", texts={"invoice_number": f"INV-2025-01{i}0"})[0] for i in range(3)]
    ids = [post_png(client, data).json()["id"] for data in variants]
    results = [wait_done(client, i) for i in ids]
    assert [r["processing"] for r in results] == ["done"] * 3
    assert len(set(ids)) == 3 and len(client.get("/api/documents").json()) == 3
    assert all(field(r, "vendor_name")["final_value"] == VENDOR_NAME for r in results)


def test_one_document_is_never_processed_by_two_threads(tmp_path, monkeypatch):
    app = make_app(tmp_path, monkeypatch, inline=False)
    client = TestClient(app)
    running, release, calls = threading.Event(), threading.Event(), []
    real = jobs.run_document

    def slow(path, **kw):
        calls.append(path)
        running.set()
        assert release.wait(30)
        return real(path, **kw)

    monkeypatch.setattr(jobs, "run_document", slow)
    doc_id = post_png(client, render_sample("clean")).json()["id"]
    assert running.wait(30)
    ws = _rows(app)[0][0]
    runner = app.state.jobs
    assert runner.claim(doc_id) is False  # already in flight
    runner.resubmit_queued()  # a startup-style resubmission while it runs: skipped
    release.set()
    assert wait_done(client, doc_id)["processing"] == "done"
    assert len(calls) == 1
    assert runner.claim(doc_id) is True
    runner.release(doc_id)


def test_jobs_run_on_daemon_threads(tmp_path, monkeypatch):
    app = make_app(tmp_path, monkeypatch, inline=False)
    client = TestClient(app)
    release, seen = threading.Event(), []
    real = jobs.run_document

    def peek(path, **kw):
        seen.append(threading.current_thread().daemon)
        return real(path, **kw)

    monkeypatch.setattr(jobs, "run_document", peek)
    wait_done(client, post_png(client, render_sample("clean")).json()["id"])
    assert seen == [True]


# --- startup resubmission ---


def test_legacy_queued_rows_are_resubmitted_at_startup(tmp_path, monkeypatch, sqlite_backend):
    store = Store(sqlite_backend)
    legacy = DocumentResult(id="a" * 32, filename="legacy.png", fields=[], rule_results=[], processing="queued")
    store.save("w" * 64, legacy, render_sample("clean"))
    assert store.iter_queued() == [("w" * 64, "a" * 32)]
    app = make_app(tmp_path, monkeypatch, inline=True, store=store)
    done = store.get("w" * 64, "a" * 32)
    assert done.processing == "done" and done.filename == "legacy.png" and len(done.fields) == 12
    assert store.iter_queued() == []
    assert app.state.jobs is not None


def test_the_final_timeline_keeps_the_live_steps(client):
    body = upload(client, render_sample("missing_total"))
    messages = [e["message"] for e in body["events"]]
    assert messages[0] == "Document uploaded and queued for reading"
    assert "Read total: " not in " ".join(messages) and "Could not read total" in messages  # page 1 as it was read
    # the total had no reading at all: its first (and only) healing step, a calculation, is still on the timeline
    assert any(m.startswith("Total ") and "-> calculated from verified amounts -> '25,000.00' -> derived (" in m
               for m in messages), messages
    assert not any("Calculation of" in m or "no reading" in m or "nothing read -> skipped" in m for m in messages)
    assert messages[-1].startswith("Verification finished:")
    assert messages.index("Could not read total") < next(i for i, m in enumerate(messages) if "-> derived" in m)


def _legacy_row(tmp_path, doc_id):
    """A result exactly as the human-review version stored it for the clean sample: a verified total, a vendor name
    awaiting review (misread, one earlier re-read), its old timeline and recovery events."""
    path = tmp_path / "legacy-source.png"
    path.write_bytes(render_sample("clean"))
    read = {f.field: f for f in process_document(path).fields}
    vendor, total = read["vendor_name"], read["total"]
    return {
        "id": doc_id, "filename": "legacy.png",
        "fields": [
            {"field": "total", "original_value": total.original_value, "final_value": total.final_value,
             "status": "verified", "source": total.source.model_dump(), "recovery_history": [], "state": "verified",
             "verification": "totals ok", "reviewed_by": None, "review": None},
            {"field": "vendor_name", "original_value": "Bharat 0ff1ce Supp1ies", "final_value": None,
             "status": "needs_review", "source": vendor.source.model_dump(), "state": "pending", "verification": None,
             "reviewed_by": None, "review": None,
             "recovery_history": [
                 {"attempt": 1, "method": "ocr", "result": "Bharat 0ff1ce Supp1ies", "confidence": 0.41},
                 {"attempt": 2, "method": "alt_ocr", "result": "Bharat 0ffice Supp1ies", "confidence": 0.52}]},
        ],
        "rule_results": [], "warnings": [],
        "events": [
            {"at": "2025-01-01T00:00:00Z", "kind": "upload", "message": "Document uploaded and page 1 read"},
            {"at": "2025-01-01T00:00:01Z", "kind": "recovery", "field": "vendor_name",
             "message": "Alternative OCR of vendor_name: read Bharat 0ffice Supp1ies"},
        ],
        "recovery_events": [
            {"id": "r0-vendor_name-2", "run": 0, "at": "2025-01-01T00:00:01Z", "field": "vendor_name", "attempt": 2,
             "original_value": "Bharat 0ff1ce Supp1ies", "detected_error": "e", "error_category": "low_confidence",
             "diagnosis": "d", "method": "alt_ocr", "recovered_value": "Bharat 0ffice Supp1ies",
             "confidence_before": 0.41, "confidence_after": 0.52, "validation_result": "not_checked",
             "outcome": "human_review_required"}],
        "outcome": "needs_review",
    }


def test_a_requeued_legacy_row_keeps_its_history_and_readings(tmp_path, monkeypatch, sqlite_backend):
    store = Store(sqlite_backend)
    doc_id, ws = "c" * 32, "w" * 64
    row = _legacy_row(tmp_path, doc_id)
    sqlite_backend.insert_document(ws, {"id": doc_id, "filename": "legacy.png", "result": row,
                                        "image": render_sample("clean"), "verified": 1, "healed": 0, "filled": 0,
                                        "not_recoverable": 1, "processing": "queued"})
    assert store.iter_queued() == [(ws, doc_id)]
    make_app(tmp_path, monkeypatch, inline=True, store=store)
    done = store.get(ws, doc_id)
    assert done.processing == "done"
    by = {f.field: f for f in done.fields}
    assert set(by) == {"total", "vendor_name"}  # healed in place: the old readings are not replaced by a new read
    assert by["total"].status == FieldStatus.VERIFIED and by["total"].final_value == row["fields"][0]["final_value"]
    vendor = by["vendor_name"]
    assert vendor.original_value == "Bharat 0ff1ce Supp1ies"
    assert [(a.method, a.result) for a in vendor.recovery_history[:2]] == [
        ("ocr", "Bharat 0ff1ce Supp1ies"), ("alt_ocr", "Bharat 0ffice Supp1ies")]
    assert [a.method for a in vendor.recovery_history].count("alt_ocr") == 1  # the same re-read is not repeated
    assert [e.message for e in done.events[:2]] == [e["message"] for e in row["events"]]  # appended, not replaced
    assert done.events[-1].message.startswith("Verification finished:")
    assert done.recovery_events[0].id == "r0-vendor_name-2"
    assert all(e.run >= 1 for e in done.recovery_events[1:])


def test_startup_resubmission_runs_in_a_background_thread_when_not_inline(tmp_path, monkeypatch, sqlite_backend):
    store = Store(sqlite_backend)
    store.save("w" * 64, DocumentResult(id="b" * 32, filename="legacy.png", fields=[], rule_results=[], processing="running"),
               render_sample("clean"))
    seen = []
    real = jobs.run_document

    def peek(path, **kw):
        seen.append((threading.current_thread() is threading.main_thread(), kw.get("vision")))
        return real(path, **kw)

    monkeypatch.setattr(jobs, "run_document", peek)
    make_app(tmp_path, monkeypatch, inline=False, store=store)
    deadline = time.monotonic() + 60
    while store.get("w" * 64, "b" * 32).processing != "done":
        assert time.monotonic() < deadline
        time.sleep(0.05)
    assert seen == [(False, None)]  # off the main thread, and without a vision key


# --- the per-request vision key ---


def test_the_vision_key_never_reaches_storage_events_or_logs(tmp_path, monkeypatch, caplog):
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(401, text=f"bad {KEY}")

    http = httpx.Client(transport=httpx.MockTransport(handler))
    app = make_app(tmp_path, monkeypatch, inline=False, http=http)
    client = TestClient(app)
    caplog.set_level(logging.DEBUG)
    created = post_png(
        client, render_sample("blurred_total"), headers={"X-Vision-Provider": "openrouter", "X-Vision-Key": KEY}
    )
    assert created.status_code == 202 and KEY not in created.text
    body = wait_done(client, created.json()["id"])
    assert seen and seen[0].headers["authorization"] == f"Bearer {KEY}"  # it was used for this job
    assert KEY not in json.dumps(body)  # result, events, warnings
    assert KEY not in caplog.text
    assert KEY not in json.dumps(client.get("/api/documents").json())
    for path in tmp_path.rglob("*"):
        if path.is_file():
            assert KEY.encode() not in path.read_bytes(), path
    # a failure message cannot carry it either
    monkeypatch.setattr(jobs, "run_document", lambda path, **kw: (_ for _ in ()).throw(RuntimeError(KEY)))
    failed = wait_done(client, post_png(
        client, render_sample("clean"), headers={"X-Vision-Provider": "openrouter", "X-Vision-Key": KEY}
    ).json()["id"])
    assert failed["processing"] == "failed" and KEY not in json.dumps(failed) and KEY not in caplog.text


# --- VERIX_INLINE_JOBS: serverless hosts run the job inside the request ---


@pytest.mark.parametrize("value,inline", [("1", True), ("true", True), ("", False), ("0", False)])
def test_inline_jobs_env_switch(tmp_path, monkeypatch, value, inline):
    monkeypatch.setenv("VERIX_INLINE_JOBS", value)
    monkeypatch.setenv("VERIX_UPLOADS_PER_10MIN", "0")
    monkeypatch.setenv("VERIX_UPLOADS_PER_IP_10MIN", "0")
    app = create_app(data_dir=tmp_path / "data", vision=NullVisionProvider())
    assert app.state.jobs.inline is inline


def test_inline_jobs_env_finishes_the_document_inside_the_request(tmp_path, monkeypatch):
    monkeypatch.setenv("VERIX_INLINE_JOBS", "1")
    monkeypatch.setenv("VERIX_UPLOADS_PER_10MIN", "0")
    monkeypatch.setenv("VERIX_UPLOADS_PER_IP_10MIN", "0")
    client = TestClient(create_app(data_dir=tmp_path / "data", vision=NullVisionProvider()))
    response = post_png(client, render_sample("clean"))
    assert response.status_code == 202
    # no waiting: the very first read of the document is already the finished one
    body = client.get(f"/api/documents/{response.json()['id']}").json()
    assert body["processing"] == "done" and body["outcome"] == "complete"
