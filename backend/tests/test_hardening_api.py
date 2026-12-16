"""Server-side input hardening: size before spooling, vision header validation, rate limits."""

import pytest
from fastapi.testclient import TestClient

from app.main import MAX_UPLOAD_BYTES, create_app
from app.recovery import NullVisionProvider

SECRET = "sk-secret-key-material-9999"


@pytest.fixture
def client(tmp_path):
    return TestClient(create_app(inline_jobs=True, data_dir=tmp_path / "data", vision=NullVisionProvider()))


def post(client, headers=None, name="a.png", data=b"not an image"):
    return client.post("/api/documents", files={"file": (name, data)}, headers=headers or {})


# --- B3: Content-Length is checked before the body is read ---


def test_huge_content_length_is_413_before_the_body_is_read(client):
    response = client.post(
        "/api/documents",
        content=b"x",
        headers={"Content-Length": str(MAX_UPLOAD_BYTES + 10_000_000), "Content-Type": "multipart/form-data; boundary=b"},
    )
    assert response.status_code == 413
    assert response.json() == {"detail": "File is larger than 15 MB."}
    assert "verix_ws" in response.headers["set-cookie"]
    assert response.headers["x-content-type-options"] == "nosniff"


def test_a_content_length_just_over_the_limit_plus_overhead_is_413(client):
    response = client.post(
        "/api/documents",
        content=b"x",
        headers={"Content-Length": str(MAX_UPLOAD_BYTES + 70_000), "Content-Type": "multipart/form-data; boundary=b"},
    )
    assert response.status_code == 413


def test_streamed_read_check_still_rejects_an_oversize_body(client):
    assert post(client, data=b"0" * (MAX_UPLOAD_BYTES + 1)).status_code == 413


# --- B4: vision header validation ---

BAD_HEADERS = [
    {"X-Vision-Provider": "openrouter", "X-Vision-Key": "short"},  # under 8 chars
    {"X-Vision-Provider": "openrouter", "X-Vision-Key": "has space inside-" + SECRET},
    {"X-Vision-Provider": "openrouter", "X-Vision-Key": SECRET + "k" * 400},  # over 400
    {"X-Vision-Provider": "openrouter", "X-Vision-Key": SECRET + "é".encode("latin-1").decode("latin-1")},
    {"X-Vision-Provider": "nvidia", "X-Vision-Key": SECRET, "X-Vision-Model": "bad model!"},
    {"X-Vision-Provider": "nvidia", "X-Vision-Key": SECRET, "X-Vision-Model": "m" * 101},
    {"X-Vision-Provider": "nvidia", "X-Vision-Key": SECRET, "X-Vision-Model": "a;b"},
    {"X-Vision-Key": SECRET},  # key without a provider
    {"X-Vision-Model": "qwen/qwen4-35b-a3b"},  # model without a provider
    {"X-Vision-Key": SECRET, "X-Vision-Model": "qwen/qwen4-35b-a3b"},
]


@pytest.mark.parametrize("headers", BAD_HEADERS)
def test_bad_vision_headers_are_422_and_never_echo_the_key(client, headers):
    encoded = {k: v.encode("latin-1") for k, v in headers.items()}
    response = client.post("/api/documents", files={"file": ("a.png", b"x")}, headers=encoded)
    assert response.status_code == 422
    assert SECRET not in response.text
    detail = response.json()["detail"]
    assert isinstance(detail, str) and "Cannot read this document" not in detail  # rejected up front
    assert client.get("/api/documents").json() == []


def test_good_vision_headers_pass_validation(client):
    response = post(
        client,
        {"X-Vision-Provider": "openrouter", "X-Vision-Key": SECRET, "X-Vision-Model": "qwen/qwen4-35b-a3b:free"},
    )
    # the headers are accepted: the only complaint is the placeholder bytes not being an image
    assert "Cannot read this document" in response.json()["detail"]


def test_provider_none_with_no_key_is_still_allowed(client):
    assert "Cannot read this document" in post(client, {"X-Vision-Provider": "none"}).json()["detail"]


# --- B5: per-workspace rate limit and global OCR concurrency cap ---

BUSY = "The server is busy. Try again in a moment."


def make_client(tmp_path, monkeypatch, per_10min=None):
    if per_10min is not None:
        monkeypatch.setenv("VERIX_UPLOADS_PER_10MIN", str(per_10min))
    app = create_app(inline_jobs=True, data_dir=tmp_path / "data", vision=NullVisionProvider())
    return TestClient(app), app


def test_uploads_over_the_workspace_limit_get_429_with_retry_after(tmp_path, monkeypatch):
    client, _ = make_client(tmp_path, monkeypatch, per_10min=2)
    assert post(client, name="a.txt").status_code == 415  # rejected up front: not counted
    assert post(client).status_code == 422  # reached OCR: counted
    assert post(client).status_code == 422
    third = post(client)
    assert third.status_code == 429
    assert third.json() == {"detail": "Too many uploads. Wait a few minutes and try again."}
    assert 1 <= int(third.headers["retry-after"]) <= 600


def test_the_limit_is_per_workspace(tmp_path, monkeypatch):
    client, app = make_client(tmp_path, monkeypatch, per_10min=1)
    other = TestClient(app)  # its own cookie jar = its own workspace
    assert post(client).status_code == 422
    assert post(client).status_code == 429
    assert post(other).status_code == 422


def test_limit_zero_turns_the_limit_off(tmp_path, monkeypatch):
    client, _ = make_client(tmp_path, monkeypatch, per_10min=0)
    assert all(post(client).status_code == 422 for _ in range(30))


def test_default_limit_is_twenty(tmp_path, monkeypatch):
    monkeypatch.delenv("VERIX_UPLOADS_PER_10MIN", raising=False)
    client, _ = make_client(tmp_path, monkeypatch)
    codes = [post(client).status_code for _ in range(21)]
    assert codes[:20] == [422] * 20 and codes[20] == 429


def test_at_most_two_ocr_jobs_run_at_once(tmp_path, monkeypatch):
    client, app = make_client(tmp_path, monkeypatch, per_10min=0)
    slots = app.state.ocr_slots
    held = [slots.acquire(blocking=False) for _ in range(2)]
    assert all(held)
    busy = post(client)
    assert busy.status_code == 429 and busy.json() == {"detail": BUSY}
    slots.release()
    assert post(client).status_code == 422  # a slot is free again (and the file is unreadable)
    slots.release()


def test_the_slot_is_released_after_errors(tmp_path, monkeypatch):
    client, app = make_client(tmp_path, monkeypatch, per_10min=0)
    for _ in range(10):
        assert post(client).status_code == 422
    assert all(app.state.ocr_slots.acquire(blocking=False) for _ in range(2))


def test_a_busy_server_does_not_use_up_the_workspace_quota(tmp_path, monkeypatch):
    client, app = make_client(tmp_path, monkeypatch, per_10min=1)
    slots = app.state.ocr_slots
    for _ in range(2):
        slots.acquire(blocking=False)
    assert post(client).json() == {"detail": BUSY}
    for _ in range(2):
        slots.release()
    assert post(client).status_code == 422  # the quota was untouched


# --- I2: per-IP upload limit, document cap, OCR job cap ---


def ip_client(tmp_path, monkeypatch, trust=None, per_ws=0, per_ip=2):
    monkeypatch.setenv("VERIX_UPLOADS_PER_10MIN", str(per_ws))
    monkeypatch.setenv("VERIX_UPLOADS_PER_IP_10MIN", str(per_ip))
    if trust is None:
        monkeypatch.delenv("VERIX_TRUST_PROXY", raising=False)
    else:
        monkeypatch.setenv("VERIX_TRUST_PROXY", trust)
    return TestClient(create_app(inline_jobs=True, data_dir=tmp_path / "data", vision=NullVisionProvider()))


def fresh_post(client, headers=None):
    """A request with no cookie at all: a brand-new workspace every time."""
    client.cookies.clear()
    return post(client, headers=headers)


def test_the_ip_limit_stops_cookieless_uploads(tmp_path, monkeypatch):
    client = ip_client(tmp_path, monkeypatch)
    assert fresh_post(client).status_code == 422
    assert fresh_post(client).status_code == 422
    third = fresh_post(client)
    assert third.status_code == 429
    assert third.json() == {"detail": "Too many uploads. Wait a few minutes and try again."}
    assert 1 <= int(third.headers["retry-after"]) <= 600


def test_a_spoofed_forwarded_header_does_not_bypass_the_ip_limit_when_untrusted(tmp_path, monkeypatch):
    client = ip_client(tmp_path, monkeypatch, trust=None)
    codes = [fresh_post(client, {"X-Forwarded-For": f"9.9.9.{i}"}).status_code for i in range(4)]
    assert codes == [422, 422, 429, 429]
    client = ip_client(tmp_path, monkeypatch, trust="0")
    codes = [fresh_post(client, {"X-Forwarded-For": f"9.9.8.{i}"}).status_code for i in range(4)]
    assert codes == [422, 422, 429, 429]


def test_a_trusted_proxy_makes_the_last_forwarded_entry_the_client(tmp_path, monkeypatch):
    client = ip_client(tmp_path, monkeypatch, trust="1")
    # a client can prepend anything; only the last entry (added by the proxy) counts
    a = {"X-Forwarded-For": "1.1.1.1, 7.7.7.7"}
    a2 = {"X-Forwarded-For": "2.2.2.2, 7.7.7.7"}
    b = {"X-Forwarded-For": "1.1.1.1, 8.8.8.8"}
    assert fresh_post(client, a).status_code == 422
    assert fresh_post(client, a2).status_code == 422
    assert fresh_post(client, a).status_code == 429  # same proxy-added address
    assert fresh_post(client, b).status_code == 422  # another client


def test_the_ip_limit_zero_is_off(tmp_path, monkeypatch):
    client = ip_client(tmp_path, monkeypatch, per_ip=0)
    assert all(fresh_post(client).status_code == 422 for _ in range(30))


def test_the_default_ip_limit_is_sixty(tmp_path, monkeypatch):
    monkeypatch.delenv("VERIX_UPLOADS_PER_IP_10MIN", raising=False)
    monkeypatch.setenv("VERIX_UPLOADS_PER_10MIN", "0")
    client = TestClient(create_app(inline_jobs=True, data_dir=tmp_path / "data", vision=NullVisionProvider()))
    codes = [fresh_post(client).status_code for _ in range(61)]
    assert codes[:60] == [422] * 60 and codes[60] == 429


def test_the_document_cap_is_a_409_telling_the_user_to_delete_some(tmp_path, monkeypatch):
    monkeypatch.setenv("VERIX_MAX_DOCS_PER_WORKSPACE", "2")
    monkeypatch.setenv("VERIX_UPLOADS_PER_10MIN", "0")
    monkeypatch.setenv("VERIX_UPLOADS_PER_IP_10MIN", "0")
    client = TestClient(create_app(inline_jobs=True, data_dir=tmp_path / "data", vision=NullVisionProvider()))
    assert client.post("/api/samples/clean").status_code == 202
    assert client.post("/api/samples/clean").status_code == 202
    full = client.post("/api/samples/clean")
    assert full.status_code == 409
    assert full.json() == {"detail": "This workspace holds the maximum number of documents. Delete some documents and try again."}
    doc = client.get("/api/documents").json()[0]
    assert client.delete(f"/api/documents/{doc['id']}").status_code == 204
    assert client.post("/api/samples/clean").status_code == 202
    other = TestClient(client.app)  # another workspace is not affected
    assert other.post("/api/samples/clean").status_code == 202


def test_concurrent_uploads_cannot_pass_the_document_cap_together(tmp_path, monkeypatch):
    import threading

    from app import main as main_module

    monkeypatch.setenv("VERIX_MAX_DOCS_PER_WORKSPACE", "1")
    monkeypatch.setenv("VERIX_UPLOADS_PER_10MIN", "0")
    monkeypatch.setenv("VERIX_UPLOADS_PER_IP_10MIN", "0")
    monkeypatch.setenv("VERIX_MAX_OCR_JOBS", "4")
    real, both = main_module.load_first_page, threading.Barrier(2, timeout=20)

    def slow_decode(path):  # both requests are past the first count before either stores its document
        both.wait()
        return real(path)

    monkeypatch.setattr(main_module, "load_first_page", slow_decode)
    client = TestClient(create_app(inline_jobs=False, data_dir=tmp_path / "data", vision=NullVisionProvider()))
    client.get("/api/documents")  # one workspace cookie for both
    codes = []
    threads = [threading.Thread(target=lambda: codes.append(client.post("/api/samples/clean").status_code)) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(60)
    assert sorted(codes) == [202, 409]
    assert len(client.get("/api/documents").json()) == 1


def test_the_document_cap_zero_is_off(tmp_path, monkeypatch):
    monkeypatch.setenv("VERIX_MAX_DOCS_PER_WORKSPACE", "0")
    client = TestClient(create_app(inline_jobs=True, data_dir=tmp_path / "data", vision=NullVisionProvider()))
    assert client.app.state.max_docs == 0


def test_the_document_cap_defaults_to_200(tmp_path, monkeypatch):
    monkeypatch.delenv("VERIX_MAX_DOCS_PER_WORKSPACE", raising=False)
    assert create_app(inline_jobs=True, data_dir=tmp_path / "data", vision=NullVisionProvider()).state.max_docs == 200


def test_the_ocr_job_cap_is_configurable_and_defaults_to_two(tmp_path, monkeypatch):
    monkeypatch.delenv("VERIX_MAX_OCR_JOBS", raising=False)
    app = create_app(inline_jobs=True, data_dir=tmp_path / "a", vision=NullVisionProvider())
    assert [app.state.ocr_slots.acquire(blocking=False) for _ in range(3)] == [True, True, False]
    monkeypatch.setenv("VERIX_MAX_OCR_JOBS", "1")
    app = create_app(inline_jobs=True, data_dir=tmp_path / "b", vision=NullVisionProvider())
    assert [app.state.ocr_slots.acquire(blocking=False) for _ in range(2)] == [True, False]


def test_a_non_ascii_vision_gstin_is_not_a_500(tmp_path):
    class Vision:
        def read_region(self, image, field):
            return "२७AAPFU0939F1ZV" if field == "gstin" else None

    client = TestClient(create_app(inline_jobs=True, data_dir=tmp_path / "data", vision=Vision()), raise_server_exceptions=False)
    response = client.post("/api/samples/bad_gstin")
    assert response.status_code == 202
    body = client.get(f"/api/documents/{response.json()['id']}").json()
    assert body["processing"] == "done"
    gstin = next(f for f in body["fields"] if f["field"] == "gstin")
    assert gstin["status"] == "not_recoverable" and gstin["final_value"] is None



# --- M1: error bodies never contain file-system paths ---


@pytest.mark.parametrize("name", ["fake.png", "fake.pdf", "fake.jpg"])
def test_an_unreadable_document_gets_a_fixed_message_without_paths(client, name):
    response = post(client, name=name, data=b"just some text, not a document")
    assert response.status_code == 422
    assert response.json() == {"detail": "Cannot read this document. Use a clear PDF, JPG or PNG."}


def test_a_password_protected_or_empty_pdf_gets_a_fixed_message(client, tmp_path):
    import pymupdf

    pdf = tmp_path / "locked.pdf"
    with pymupdf.open() as doc:
        doc.new_page()
        doc.save(pdf, encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="x", owner_pw="y")
    response = post(client, name="locked.pdf", data=pdf.read_bytes())
    assert response.status_code == 422
    assert "/" not in response.json()["detail"]
    assert response.json()["detail"].startswith("Cannot read this document")


def test_ocr_unavailable_is_a_fixed_message_on_a_failed_document(client, monkeypatch):
    from app import jobs
    from app.pipeline import OcrUnavailable

    def boom(*a, **k):
        raise OcrUnavailable("/usr/bin/tesseract missing")

    monkeypatch.setattr(jobs, "run_document", boom)
    response = client.post("/api/samples/clean")
    assert response.status_code == 202  # the reading happens in the job
    body = client.get(f"/api/documents/{response.json()['id']}").json()
    assert body["processing"] == "failed"
    assert body["warnings"] == ["Text recognition is unavailable on the server."]
    assert "tesseract" not in str(body).lower().replace("text recognition", "")
