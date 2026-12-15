"""POST /api/documents/{id}/recover: bounded, atomic, workspace scoped, key-safe."""

import json
import threading
import uuid

import httpx
import pytest
from fastapi.testclient import TestClient

from app import main as main_module
from app.main import BUSY_MESSAGE, create_app, workspace_key
from app.recovery import NullVisionProvider
from app.samples import render_sample
from app.schema import DocumentResult, FieldRecord, FieldStatus, Source

NO_VISION = {"X-Vision-Provider": "none"}
USER_KEY = "sk-recover-own-key-456"
RUN_LIMIT_MESSAGE = "This document has reached its recovery limit."
IN_FLIGHT_MESSAGE = "A recovery is already running for this document."
CHANGED_MESSAGE = "The document changed while recovery was running. Reload it and try again."
FAILED_MESSAGE = "Recovery failed. The document was not changed."
RATE_MESSAGE = "Too many recovery requests. Wait a few minutes and try again."


class FakeVision:
    def __init__(self, reply="25,000.00"):
        self.reply, self.calls = reply, 0

    def read_region(self, image, field):
        self.calls += 1
        return self.reply


def make_client(tmp_path, vision=None, http=None):
    app = create_app(data_dir=tmp_path / "data", vision=vision or FakeVision(), http_client=http)
    return TestClient(app), app


def upload_sample(client, name, headers=NO_VISION):
    response = client.post(f"/api/samples/{name}", headers=headers)
    assert response.status_code == 201
    return response.json()


def field(body, name):
    return next(f for f in body["fields"] if f["field"] == name)


@pytest.fixture
def env(tmp_path):
    client, app = make_client(tmp_path)
    return client, app


def test_recovering_the_blurred_total_with_vision_verifies_it_and_logs_the_run(env):
    client, _ = env
    doc = upload_sample(client, "blurred_total")
    assert field(doc, "total")["status"] == "needs_review" and doc["recovery_runs"] == 0
    response = client.post(f"/api/documents/{doc['id']}/recover")
    assert response.status_code == 200
    body = response.json()
    result = body["result"]
    total = field(result, "total")
    assert total["status"] == "recovered_verified" and total["final_value"] == "25,000.00"
    assert total["state"] == "recovered"
    assert total["confidence"] is not None
    assert set(body["recovered"]) == {"subtotal", "tax", "total"}
    assert body["still_needs_review"] == []
    assert result["recovery_runs"] == 1
    events = [e for e in result["recovery_events"] if e["run"] == 1]
    assert [e["method"] for e in events] == [
        "enhance_reocr", "alt_ocr", "preprocess_contrast", "preprocess_binarize", "vision_model",
    ]  # manual runs may use up to 5 attempts
    assert events[-1]["outcome"] == "recovered" and events[-1]["recovered_value"] == "25,000.00"
    assert all(e["run"] == 1 and e["field"] == "total" for e in events)
    kinds = [e["kind"] for e in result["events"]]
    assert "vision" in kinds and "recovery" in kinds
    assert client.get(f"/api/documents/{doc['id']}").json() == result  # what was returned is what was stored
    assert client.get("/api/stats").json()["needs_review"] == 0


def test_without_a_vision_model_the_attempts_are_recorded_and_the_field_stays_unverified(tmp_path):
    client, _ = make_client(tmp_path, vision=NullVisionProvider())
    doc = upload_sample(client, "blurred_total")
    body = client.post(f"/api/documents/{doc['id']}/recover").json()
    total = field(body["result"], "total")
    assert total["status"] == "needs_review" and total["final_value"] is None
    assert body["recovered"] == [] and "total" in body["still_needs_review"]
    assert body["result"]["recovery_runs"] == 1
    events = [e for e in body["result"]["recovery_events"] if e["run"] == 1]
    assert len(events) == 5 and events[-1]["outcome"] == "human_review_required"


def test_recovery_only_touches_the_named_fields(tmp_path):
    client, _ = make_client(tmp_path, vision=NullVisionProvider())
    doc = upload_sample(client, "wrong_total")
    body = client.post(f"/api/documents/{doc['id']}/recover", json={"fields": ["subtotal"]}).json()
    assert {e["field"] for e in body["result"]["recovery_events"] if e["run"] == 1} <= {"subtotal"}
    assert field(body["result"], "total")["recovery_history"] == field(doc, "total")["recovery_history"]


def test_a_named_field_that_is_not_needs_review_is_ignored(env):
    client, _ = env
    doc = upload_sample(client, "blurred_total")
    body = client.post(f"/api/documents/{doc['id']}/recover", json={"fields": ["invoice_number"]})
    assert body.status_code == 200
    out = body.json()
    assert out["recovered"] == [] and out["result"]["recovery_runs"] == 0  # nothing ran: no run was used


def test_a_fully_verified_document_is_returned_unchanged_and_uses_no_run(env):
    client, _ = env
    doc = upload_sample(client, "clean")
    body = client.post(f"/api/documents/{doc['id']}/recover").json()
    assert body["recovered"] == [] and body["still_needs_review"] == []
    assert body["result"]["recovery_runs"] == 0 and body["result"] == client.get(f"/api/documents/{doc['id']}").json()


def test_a_wrong_total_stays_needs_review_and_the_attempts_are_logged(tmp_path):
    client, _ = make_client(tmp_path, vision=NullVisionProvider())
    doc = upload_sample(client, "wrong_total")
    body = client.post(f"/api/documents/{doc['id']}/recover").json()
    total = field(body["result"], "total")
    assert total["status"] == "needs_review" and total["final_value"] is None
    assert "total" in body["still_needs_review"] and body["recovered"] == []
    run1 = [e for e in body["result"]["recovery_events"] if e["run"] == 1 and e["field"] == "total"]
    assert run1 and all(e["outcome"] != "recovered" for e in run1)
    assert run1[-1]["outcome"] == "human_review_required"


def test_an_identical_re_read_is_not_recovered(tmp_path):
    """A rule that already passes on the original reading must not turn an identical re-read into a 'recovery'."""
    client, app = make_client(tmp_path, vision=FakeVision("Rs. 25,000.00"))
    seed = upload_sample(client, "blurred_total")
    ws = workspace_key(client.cookies.get("verix_ws"))
    image = app.state.store.image_bytes(ws, seed["id"])
    bbox = field(seed, "total")["source"]["bbox"]
    doc_id = uuid.uuid4().hex
    verified = lambda name, value: FieldRecord(  # noqa: E731
        field=name, original_value=value, final_value=value, status=FieldStatus.VERIFIED, verification="rule",
        source=Source(page=1, bbox=[10, 10, 20, 20]),
    )
    fields = [
        verified("subtotal", "Rs. 21,186.00"), verified("tax", "Rs. 3,814.00"),
        FieldRecord(field="total", original_value="Rs. 25,000.00", final_value=None,
                    status=FieldStatus.NEEDS_REVIEW, source=Source(page=1, bbox=bbox)),
    ]
    app.state.store.save(ws, DocumentResult(id=doc_id, filename="x.png", fields=fields, rule_results=[]), image)
    body = client.post(f"/api/documents/{doc_id}/recover").json()
    total = field(body["result"], "total")
    assert total["status"] == "needs_review" and total["final_value"] is None
    assert body["recovered"] == []
    run1 = [e for e in body["result"]["recovery_events"] if e["field"] == "total"]
    assert run1 and all(e["outcome"] != "recovered" for e in run1)
    assert any(e["recovered_value"] == "Rs. 25,000.00" for e in run1)  # logged, but not a recovery


def test_the_run_limit_is_enforced_with_a_fixed_message(tmp_path, monkeypatch):
    monkeypatch.setenv("VERIX_MAX_RECOVERY_RUNS", "1")
    client, _ = make_client(tmp_path, vision=NullVisionProvider())
    doc = upload_sample(client, "wrong_total")
    assert client.post(f"/api/documents/{doc['id']}/recover").status_code == 200
    second = client.post(f"/api/documents/{doc['id']}/recover")
    assert second.status_code == 409 and second.json() == {"detail": RUN_LIMIT_MESSAGE}
    assert client.get(f"/api/documents/{doc['id']}").json()["recovery_runs"] == 1


def test_default_run_limit_is_three(tmp_path):
    client, _ = make_client(tmp_path, vision=NullVisionProvider())
    doc = upload_sample(client, "wrong_total")
    for _ in range(3):
        assert client.post(f"/api/documents/{doc['id']}/recover").status_code == 200
    assert client.post(f"/api/documents/{doc['id']}/recover").status_code == 409


def test_a_second_recovery_for_the_same_document_is_a_409_while_one_runs(env, monkeypatch):
    client, _ = env
    doc = upload_sample(client, "blurred_total")
    started, release = threading.Event(), threading.Event()
    real = main_module.recover_document

    def slow(*args, **kwargs):
        started.set()
        assert release.wait(10)
        return real(*args, **kwargs)

    monkeypatch.setattr(main_module, "recover_document", slow)
    first = {}
    worker = threading.Thread(
        target=lambda: first.update(response=client.post(f"/api/documents/{doc['id']}/recover"))
    )
    worker.start()
    assert started.wait(10)
    other = client.post(f"/api/documents/{doc['id']}/recover")
    assert other.status_code == 409 and other.json() == {"detail": IN_FLIGHT_MESSAGE}
    release.set()
    worker.join(30)
    assert first["response"].status_code == 200
    assert client.get(f"/api/documents/{doc['id']}").json()["recovery_runs"] == 1  # only one run counted


def test_a_busy_ocr_slot_is_a_429_and_nothing_is_changed(tmp_path, monkeypatch):
    monkeypatch.setenv("VERIX_MAX_OCR_JOBS", "1")
    client, app = make_client(tmp_path)
    doc = upload_sample(client, "blurred_total")
    assert app.state.ocr_slots.acquire(blocking=False)
    try:
        response = client.post(f"/api/documents/{doc['id']}/recover")
    finally:
        app.state.ocr_slots.release()
    assert response.status_code == 429 and response.json() == {"detail": BUSY_MESSAGE}
    assert client.get(f"/api/documents/{doc['id']}").json()["recovery_runs"] == 0
    assert client.post(f"/api/documents/{doc['id']}/recover").status_code == 200  # guard was released


def test_recovery_requests_are_rate_limited_per_workspace(tmp_path, monkeypatch):
    monkeypatch.setenv("VERIX_RECOVERIES_PER_10MIN", "1")
    client, _ = make_client(tmp_path, vision=NullVisionProvider())
    doc = upload_sample(client, "wrong_total")
    assert client.post(f"/api/documents/{doc['id']}/recover").status_code == 200
    second = client.post(f"/api/documents/{doc['id']}/recover")
    assert second.status_code == 429 and second.json() == {"detail": RATE_MESSAGE}
    assert "retry-after" in second.headers


def test_another_workspace_cannot_recover_the_document(env, tmp_path):
    client, app = env
    doc = upload_sample(client, "blurred_total")
    stranger = TestClient(app)
    response = stranger.post(f"/api/documents/{doc['id']}/recover")
    assert response.status_code == 404 and response.json() == {"detail": "Document not found."}
    assert client.get(f"/api/documents/{doc['id']}").json()["recovery_runs"] == 0


@pytest.mark.parametrize("doc_id", ["f" * 32, "not-an-id", "..%2f..%2fetc"])
def test_unknown_documents_are_404(env, doc_id):
    client, _ = env
    assert client.post(f"/api/documents/{doc_id}/recover").status_code == 404


def test_an_unknown_field_name_is_rejected_with_a_fixed_string(env):
    client, _ = env
    doc = upload_sample(client, "blurred_total")
    response = client.post(f"/api/documents/{doc['id']}/recover", json={"fields": ["<script>"]})
    assert response.status_code == 422 and response.json() == {"detail": "Unknown field name."}
    assert "script" not in response.text
    assert client.get(f"/api/documents/{doc['id']}").json()["recovery_runs"] == 0


@pytest.mark.parametrize("body", [{"fields": "total"}, {"fields": [1]}, {"other": 1}, {"fields": ["total"] * 20}])
def test_a_malformed_body_is_a_fixed_422(env, body):
    client, _ = env
    doc = upload_sample(client, "blurred_total")
    response = client.post(f"/api/documents/{doc['id']}/recover", json=body)
    assert response.status_code == 422
    assert response.json() == {"detail": "The request is not valid."}


def test_bad_vision_settings_are_a_422_and_nothing_runs(env):
    client, _ = env
    doc = upload_sample(client, "blurred_total")
    response = client.post(f"/api/documents/{doc['id']}/recover", headers={"X-Vision-Provider": "madeup", "X-Vision-Key": USER_KEY})
    assert response.status_code == 422 and USER_KEY not in response.text
    assert client.get(f"/api/documents/{doc['id']}").json()["recovery_runs"] == 0


def test_a_backend_failure_keeps_the_original_and_returns_a_fixed_error(env, monkeypatch):
    client, _ = env
    doc = upload_sample(client, "blurred_total")
    before = client.get(f"/api/documents/{doc['id']}").json()

    def boom(*args, **kwargs):
        raise RuntimeError(f"secret detail {USER_KEY} /var/data/x")

    monkeypatch.setattr(main_module, "recover_document", boom)
    response = client.post(f"/api/documents/{doc['id']}/recover")
    assert response.status_code == 500 and response.json() == {"detail": FAILED_MESSAGE}
    assert "secret" not in response.text and USER_KEY not in response.text
    assert client.get(f"/api/documents/{doc['id']}").json() == before
    monkeypatch.undo()
    assert client.post(f"/api/documents/{doc['id']}/recover").status_code == 200  # slot and guard were released


def test_ocr_being_unavailable_is_a_503(env, monkeypatch):
    client, _ = env
    doc = upload_sample(client, "blurred_total")

    def missing(*args, **kwargs):
        raise main_module.OcrUnavailable("no tesseract")

    monkeypatch.setattr(main_module, "recover_document", missing)
    response = client.post(f"/api/documents/{doc['id']}/recover")
    assert response.status_code == 503 and response.json() == {"detail": main_module.OCR_UNAVAILABLE_MESSAGE}


def test_a_document_changed_during_recovery_is_a_409_and_the_run_is_not_applied(env, monkeypatch):
    client, app = env
    doc = upload_sample(client, "blurred_total")
    ws = workspace_key(client.cookies.get("verix_ws"))
    real = main_module.recover_document

    def racing(*args, **kwargs):
        outcome = real(*args, **kwargs)

        def bump(result):  # someone else's recovery finished while ours was reading
            result.recovery_runs += 1
            return result

        app.state.store.mutate(ws, doc["id"], bump)
        return outcome

    monkeypatch.setattr(main_module, "recover_document", racing)
    response = client.post(f"/api/documents/{doc['id']}/recover")
    assert response.status_code == 409 and response.json() == {"detail": CHANGED_MESSAGE}
    stored = client.get(f"/api/documents/{doc['id']}").json()
    assert stored["recovery_runs"] == 1  # only the other writer's bump
    assert field(stored, "total")["status"] == "needs_review"
    assert all(e["run"] == 0 for e in stored["recovery_events"])  # nothing of the rejected run was applied


def test_a_review_added_during_recovery_is_not_overwritten(env, monkeypatch):
    client, app = env
    doc = upload_sample(client, "blurred_total")
    real = main_module.recover_document

    def racing(*args, **kwargs):
        outcome = real(*args, **kwargs)
        client.put(f"/api/documents/{doc['id']}/fields/tax/review", json={"decision": "confirmed", "value": field(doc, "tax")["original_value"]})
        return outcome

    monkeypatch.setattr(main_module, "recover_document", racing)
    response = client.post(f"/api/documents/{doc['id']}/recover")
    assert response.status_code == 409
    assert field(client.get(f"/api/documents/{doc['id']}").json(), "tax")["review"]["decision"] == "confirmed"


def test_fields_with_a_human_review_are_left_alone(env):
    client, _ = env
    doc = upload_sample(client, "blurred_total")
    client.put(f"/api/documents/{doc['id']}/fields/tax/review", json={"decision": "confirmed", "value": field(doc, "tax")["original_value"]})
    body = client.post(f"/api/documents/{doc['id']}/recover").json()
    tax = field(body["result"], "tax")
    assert tax["review"]["decision"] == "confirmed" and tax["status"] == "needs_review"
    assert "tax" in body["still_needs_review"] and "tax" not in body["recovered"]
    assert field(body["result"], "total")["status"] == "recovered_verified"


def test_the_users_vision_key_is_used_for_the_request_only_and_never_stored(tmp_path):
    seen = []

    def handler(request):
        seen.append(request)
        body = {"output": [{"type": "message", "content": [{"type": "output_text", "text": "25,000.00"}]}]}
        return httpx.Response(200, json=body)

    http = httpx.Client(transport=httpx.MockTransport(handler))
    client, app = make_client(tmp_path, vision=NullVisionProvider(), http=http)
    doc = upload_sample(client, "blurred_total")
    headers = {"X-Vision-Provider": "openrouter", "X-Vision-Key": USER_KEY}
    response = client.post(f"/api/documents/{doc['id']}/recover", headers=headers)
    assert response.status_code == 200
    assert seen and seen[0].headers["authorization"] == f"Bearer {USER_KEY}"
    assert field(response.json()["result"], "total")["status"] == "recovered_verified"
    assert USER_KEY not in response.text
    assert USER_KEY not in client.get(f"/api/documents/{doc['id']}").text
    assert USER_KEY not in client.get(f"/api/documents/{doc['id']}/export?format=json").text
    for path in (tmp_path / "data").rglob("*"):
        if path.is_file():
            assert USER_KEY.encode() not in path.read_bytes(), path
    for path in tmp_path.glob("test-store.sqlite3*"):
        assert USER_KEY.encode() not in path.read_bytes(), path


def test_a_rejected_user_key_is_a_warning_without_the_key(tmp_path):
    http = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(401, text=f"bad {USER_KEY}")))
    client, _ = make_client(tmp_path, vision=NullVisionProvider(), http=http)
    doc = upload_sample(client, "blurred_total")
    response = client.post(
        f"/api/documents/{doc['id']}/recover",
        headers={"X-Vision-Provider": "openrouter", "X-Vision-Key": USER_KEY},
    )
    assert response.status_code == 200
    assert USER_KEY not in response.text
    assert any("Vision step" in w for w in response.json()["result"]["warnings"])
    assert USER_KEY not in json.dumps(client.get(f"/api/documents/{doc['id']}").json())
