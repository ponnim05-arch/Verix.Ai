from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from app.main import MAX_UPLOAD_BYTES, create_app
from app.recovery import NullVisionProvider
from docfactory import follow
from make_fixtures import make_invoice

S, T = Decimal("21186.44"), Decimal("3813.56")


@pytest.fixture
def client(tmp_path):
    return TestClient(create_app(inline_jobs=True, data_dir=tmp_path / "data", vision=NullVisionProvider()))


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
    return follow(client, client.post("/api/documents", files={"file": (name, data)}))


def test_upload_clean_png_gives_a_finished_document_with_twelve_fields(client, clean_bytes):
    response = upload(client, "invoice.png", clean_bytes)
    assert response.status_code == 200
    body = response.json()
    assert len(body["fields"]) == 12  # every field the page prints (no discount or shipping line)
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
    assert clean["not_recoverable"] == 0 and clean["verified"] + clean["healed"] == 12
    assert clean["filled"] == 0 and clean["processing"] == "done"
    # total unreadable: subtotal and tax are confirmed by the printed 18%, the total is calculated from them
    assert blurred["not_recoverable"] == 0 and blurred["filled"] == 1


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
    created = upload(client, "invoice.png", clean_bytes).json()
    assert list((tmp_path / "data" / "uploads").iterdir()) == []  # the temporary original is gone
    assert client.get(f"/api/documents/{created['id']}/image").status_code == 200  # only the page image is kept


def test_create_app_builds_its_vision_provider_from_the_environment(monkeypatch, tmp_path, blurred_bytes):
    class Reads25000:
        def read_region(self, image, field):
            return "25,000.00"

    monkeypatch.setattr("app.main.make_provider", lambda env, client=None: Reads25000())
    client = TestClient(create_app(inline_jobs=True, data_dir=tmp_path / "d"))
    fields = {f["field"]: f for f in upload(client, "b.png", blurred_bytes).json()["fields"]}
    assert fields["total"]["status"] == "healed"


def test_missing_tesseract_fails_the_document_with_a_fixed_message(client, clean_bytes, monkeypatch):
    import pytesseract

    from app import pipeline

    def missing(image):
        raise pytesseract.TesseractNotFoundError()

    monkeypatch.setattr(pipeline, "ocr_page", missing)
    created = client.post("/api/documents", files={"file": ("invoice.png", clean_bytes)})
    assert created.status_code == 202  # the reading happens in the job, which fails
    body = client.get(f"/api/documents/{created.json()['id']}").json()
    assert body["processing"] == "failed" and body["outcome"] == "failed"
    assert body["warnings"] == ["Text recognition is unavailable on the server."]


def test_upload_decodes_the_document_only_once(client, clean_bytes, monkeypatch):
    from app import loader, main, pipeline

    calls = []

    def counting(path):
        calls.append(path)
        return loader.load_first_page(path)

    monkeypatch.setattr(pipeline, "load_first_page", counting)
    monkeypatch.setattr(main, "load_first_page", counting)
    assert upload(client, "invoice.png", clean_bytes).status_code == 200
    assert len(calls) == 1


def test_oversized_page_is_a_422_not_a_crash(client, clean_bytes, monkeypatch):
    from app import loader

    monkeypatch.setattr(loader, "MAX_PNG_PIXELS", 1_000_000)
    response = upload(client, "invoice.png", clean_bytes)
    assert response.status_code == 422
    assert "too large" in response.json()["detail"]


# --- per-user provider and key, sent with the request and never stored ---

import json  # noqa: E402

import httpx  # noqa: E402

USER_KEY = "sk-user-own-key-123"


class SpyVision:
    def __init__(self):
        self.calls = 0

    def read_region(self, image, field):
        self.calls += 1
        return None


@pytest.fixture
def spy_app(tmp_path):
    """An app whose server-side default vision is a spy, and whose outbound HTTP is recorded."""
    seen = []

    def handler(request):
        seen.append(request)
        if "openrouter" in request.url.host:
            body = {"output": [{"type": "message", "content": [{"type": "output_text", "text": "25,000.00"}]}]}
        else:
            body = {"choices": [{"message": {"content": "25,000.00"}}]}
        return httpx.Response(200, json=body)

    spy = SpyVision()
    http = httpx.Client(transport=httpx.MockTransport(handler))
    app = create_app(inline_jobs=True, data_dir=tmp_path / "data", vision=spy, http_client=http)
    return TestClient(app), seen, spy, tmp_path / "data"


def with_headers(client, data, **headers):
    return follow(client, client.post("/api/documents", files={"file": ("blurred.png", data)}, headers=headers))


def test_user_openrouter_key_recovers_the_total_and_is_used_for_that_request_only(spy_app, blurred_bytes):
    client, seen, spy, _ = spy_app
    response = with_headers(
        client, blurred_bytes, **{"X-Vision-Provider": "openrouter", "X-Vision-Key": USER_KEY}
    )
    assert response.status_code == 200
    total = next(f for f in response.json()["fields"] if f["field"] == "total")
    assert total["status"] == "healed"
    assert seen and seen[0].url.host == "openrouter.ai"
    assert seen[0].headers["authorization"] == f"Bearer {USER_KEY}"
    assert spy.calls == 0  # the server default was not used
    assert USER_KEY not in response.text


def test_user_can_choose_nvidia_and_a_model(spy_app, blurred_bytes):
    client, seen, _, _ = spy_app
    response = with_headers(
        client, blurred_bytes,
        **{"X-Vision-Provider": "nvidia", "X-Vision-Key": "nvapi-user", "X-Vision-Model": "meta/some-vlm"},
    )
    assert response.status_code == 200
    assert seen[0].url.host == "integrate.api.nvidia.com"
    assert json.loads(seen[0].content)["model"] == "meta/some-vlm"
    assert seen[0].headers["authorization"] == "Bearer nvapi-user"


def test_provider_none_turns_vision_off_even_when_the_server_has_a_default(spy_app, blurred_bytes):
    client, seen, spy, _ = spy_app
    response = with_headers(client, blurred_bytes, **{"X-Vision-Provider": "none"})
    assert response.status_code == 200
    assert spy.calls == 0 and seen == []
    total = next(f for f in response.json()["fields"] if f["field"] == "total")
    assert total["status"] == "derived"  # never read: calculated from the verified subtotal and tax


def test_without_headers_the_server_default_is_used(spy_app, blurred_bytes):
    client, seen, spy, _ = spy_app
    assert with_headers(client, blurred_bytes).status_code == 200
    assert spy.calls > 0 and seen == []


@pytest.mark.parametrize(
    "headers",
    [
        {"X-Vision-Provider": "openrouter"},  # key missing
        {"X-Vision-Provider": "openrouter", "X-Vision-Key": "   "},
        {"X-Vision-Provider": "madeup", "X-Vision-Key": USER_KEY},
        {"X-Vision-Provider": "nvidia", "X-Vision-Key": "k" * 600},
        {"X-Vision-Provider": "nvidia", "X-Vision-Key": USER_KEY, "X-Vision-Model": "m" * 300},
    ],
)
def test_bad_vision_settings_are_a_422_and_store_nothing(spy_app, blurred_bytes, headers):
    client, seen, _, _ = spy_app
    response = with_headers(client, blurred_bytes, **headers)
    assert response.status_code == 422
    assert USER_KEY not in response.text
    assert client.get("/api/documents").json() == [] and seen == []


def test_the_key_is_never_written_to_disk_or_storage(spy_app, blurred_bytes, tmp_path):
    client, _, _, data_dir = spy_app
    created = with_headers(
        client, blurred_bytes, **{"X-Vision-Provider": "openrouter", "X-Vision-Key": USER_KEY}
    ).json()
    assert USER_KEY not in client.get(f"/api/documents/{created['id']}").text
    for path in data_dir.rglob("*"):
        if path.is_file():
            assert USER_KEY.encode() not in path.read_bytes(), path
    for path in tmp_path.glob("test-store.sqlite3*"):
        assert USER_KEY.encode() not in path.read_bytes(), path


def test_a_rejected_user_key_is_reported_as_a_warning_not_hidden(tmp_path, blurred_bytes):
    http = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(401, text=f"bad {USER_KEY}")))
    client = TestClient(create_app(inline_jobs=True, data_dir=tmp_path / "data", vision=SpyVision(), http_client=http))
    response = with_headers(
        client, blurred_bytes, **{"X-Vision-Provider": "openrouter", "X-Vision-Key": USER_KEY}
    )
    assert response.status_code == 200
    body = response.json()
    total = next(f for f in body["fields"] if f["field"] == "total")
    assert total["status"] == "derived"  # the vision step failed; the verified amounts still give the total
    assert any("rejected" in w and "openrouter" in w.lower() for w in body["warnings"]), body["warnings"]
    assert USER_KEY not in response.text


def test_no_warning_when_the_model_simply_cannot_read(tmp_path, blurred_bytes):
    http = httpx.Client(transport=httpx.MockTransport(
        lambda r: httpx.Response(200, json={"output": [{"type": "message", "content": [{"type": "output_text", "text": "UNKNOWN"}]}]})
    ))
    client = TestClient(create_app(inline_jobs=True, data_dir=tmp_path / "data", vision=SpyVision(), http_client=http))
    response = with_headers(
        client, blurred_bytes, **{"X-Vision-Provider": "openrouter", "X-Vision-Key": USER_KEY}
    )
    assert response.status_code == 200 and response.json()["warnings"] == []


# --- workspaces, deletion, stats and headers ---


def test_the_workspace_cookie_is_httponly_samesite_lax_and_set_once(client, clean_bytes):
    response = client.post("/api/documents", files={"file": ("invoice.png", clean_bytes)})
    assert response.status_code == 202
    cookie = response.headers["set-cookie"].lower()
    assert "verix_ws=" in cookie and "httponly" in cookie and "samesite=lax" in cookie
    assert "path=/" in cookie and "max-age=31536000" in cookie and "secure" not in cookie
    again = client.get("/api/documents")
    assert "set-cookie" not in again.headers  # the cookie is reused, not re-minted


def test_the_cookie_is_secure_over_https(client):
    assert "secure" in client.get("/api/documents", headers={"X-Forwarded-Proto": "https"}).headers["set-cookie"].lower()


def test_an_invalid_cookie_is_replaced(tmp_path):
    app = create_app(inline_jobs=True, data_dir=tmp_path / "data", vision=NullVisionProvider())
    c = TestClient(app)
    response = c.get("/api/documents", headers={"Cookie": "verix_ws=short"})
    assert "verix_ws=" in response.headers["set-cookie"]
    assert "verix_ws=short;" not in response.headers["set-cookie"]


def test_another_browser_cannot_see_or_open_the_document(client, clean_bytes, tmp_path):
    created = upload(client, "invoice.png", clean_bytes).json()
    other = TestClient(create_app(inline_jobs=True, data_dir=tmp_path / "data", vision=NullVisionProvider()))
    assert other.get("/api/documents").json() == []
    assert other.get(f"/api/documents/{created['id']}").status_code == 404
    assert other.get(f"/api/documents/{created['id']}/image").status_code == 404
    assert other.delete(f"/api/documents/{created['id']}").status_code == 404
    assert other.delete("/api/documents").json() == {"deleted": 0}
    assert client.get(f"/api/documents/{created['id']}").status_code == 200


def test_delete_document(client, clean_bytes):
    doc_id = upload(client, "invoice.png", clean_bytes).json()["id"]
    assert client.delete(f"/api/documents/{doc_id}").status_code == 204
    assert client.get(f"/api/documents/{doc_id}").status_code == 404
    assert client.delete(f"/api/documents/{doc_id}").status_code == 404
    assert client.delete("/api/documents/not-an-id").status_code == 404


def test_delete_all_documents_and_stats(client, clean_bytes, blurred_bytes):
    assert client.get("/api/stats").json() == {"documents": 0, "verified": 0, "healed": 0, "filled": 0, "not_recoverable": 0}
    upload(client, "clean.png", clean_bytes)
    upload(client, "blurred.png", blurred_bytes)
    stats = client.get("/api/stats").json()
    assert stats["documents"] == 2 and stats["not_recoverable"] == 0 and stats["filled"] == 1 and stats["verified"] + stats["healed"] > 12
    assert client.delete("/api/documents").json() == {"deleted": 2}
    assert client.get("/api/documents").json() == []
    assert client.get("/api/stats").json()["documents"] == 0


def test_security_headers_on_every_response(client):
    for url in ("/api/documents", "/api/stats", "/nope"):
        h = client.get(url).headers
        assert h["x-content-type-options"] == "nosniff"
        assert h["referrer-policy"] == "no-referrer"
        assert h["x-frame-options"] == "DENY"
    assert client.get("/api/documents").headers["cache-control"] == "no-store"
    assert "cache-control" not in client.get("/nope").headers


def test_image_route_cache_control(client, clean_bytes):
    doc_id = upload(client, "invoice.png", clean_bytes).json()["id"]
    assert client.get(f"/api/documents/{doc_id}/image").headers["cache-control"] == "private, max-age=0, must-revalidate"


def test_a_7000_square_upload_is_a_422_with_a_fixed_message(client, tmp_path):
    import cv2
    import numpy as np

    path = tmp_path / "blank.png"
    cv2.imwrite(str(path), np.full((7000, 7000, 3), 255, np.uint8))
    response = upload(client, "blank.png", path.read_bytes())
    assert response.status_code == 422
    assert "too large" in response.json()["detail"]


def test_upload_returns_confidence_validations_and_summary(client, clean_bytes):
    body = upload(client, "invoice.png", clean_bytes).json()
    assert body["outcome"] == "complete" and body["processing"] == "done"
    assert body["summary"]["fields"] == 12 and body["summary"]["validations_failed"] == 0
    assert body["summary"]["not_recoverable"] == 0 and body["summary"]["derived"] == 0
    assert [v["rule"] for v in body["validations"]] == [
        "totals", "gst_rate", "date", "gstin", "required", "invoice_number"]
    total = next(f for f in body["fields"] if f["field"] == "total")
    assert total["status"] == "verified" and total["method"] == "ocr" and "state" not in total
    assert total["confidence"]["estimated"] is True and total["confidence"]["signals"]
    assert {e["field"] for e in body["recovery_events"]} <= {"gstin"}


def test_get_completes_an_old_stored_row_without_writing(client, sqlite_backend):
    from app.main import workspace_key
    from test_store import old_row
    row = old_row()
    client.get("/api/health")  # mints the workspace cookie
    ws = workspace_key(client.cookies.get("verix_ws"))
    sqlite_backend.insert_document(ws, {"id": row["id"], "filename": "old.png", "result": row,
                                        "image": b"p", "verified": 1, "healed": 1, "filled": 0, "not_recoverable": 1})
    before = sqlite_backend.get_document(ws, row["id"])
    for path in (f"/api/documents/{row['id']}", f"/api/documents/{row['id']}/export?format=json"):
        body = client.get(path).json()
        assert body["summary"]["fields"] == 3 and body["fields"][0]["status"] == "verified"
        assert body["fields"][1]["status"] == "healed" and body["fields"][2]["status"] == "not_recoverable"
        assert body["processing"] == "queued" and body["outcome"] == "processing"
    assert client.get("/api/export?format=json").json()[0]["summary"]["fields"] == 3
    assert sqlite_backend.get_document(ws, row["id"]) == before
