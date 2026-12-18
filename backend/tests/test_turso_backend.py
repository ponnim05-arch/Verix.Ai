import json
import os
import uuid

import pytest
from turso_fake import FakeTurso

from app.crypto import Vault
from app.db import StorageUnavailable
from app.storage import make_store
from app.turso_backend import TursoBackend

PNG = b"\x89PNG\r\n\x1a\n" + b"image-bytes-" * 20
WS_A = "a" * 64
WS_B = "b" * 64
URL = "https://verix-test.turso.io"


def row(doc_id=None, filename="inv.png", text="known-secret-text", **kw):
    return {
        "id": doc_id or uuid.uuid4().hex,
        "filename": filename,
        "result": {"id": "x", "note": text},
        "image": PNG,
        "verified": kw.get("verified", 2),
        "healed": kw.get("healed", 1),
        "filled": kw.get("filled", 0),
        "not_recoverable": kw.get("not_recoverable", 0),
        "processing": kw.get("processing", "done"),
    }


@pytest.fixture
def server():
    return FakeTurso()


@pytest.fixture
def backend(server):
    return TursoBackend(URL, server.token, Vault(os.urandom(32)), transport=server.transport)


def test_round_trip_and_image(backend):
    r = row()
    backend.insert_document(WS_A, r)
    assert backend.get_document(WS_A, r["id"]) == r["result"]
    assert backend.get_image(WS_A, r["id"]) == PNG
    assert backend.get_document(WS_A, "0" * 32) is None
    assert backend.get_image(WS_A, "0" * 32) is None


def test_list_newest_first_with_decrypted_filename(backend):
    a, b = row(filename="a.png"), row(filename="b.png")
    backend.insert_document(WS_A, a)
    backend.insert_document(WS_A, b)
    items = backend.list_documents(WS_A)
    assert {i["filename"] for i in items} == {"a.png", "b.png"}
    assert set(items[0]) == {
        "id", "filename", "created_at", "verified", "healed", "filled", "not_recoverable", "processing"}
    keys = [(i["created_at"], i["id"]) for i in items]
    assert keys == sorted(keys, reverse=True)


def test_workspace_isolation(backend):
    r = row()
    backend.insert_document(WS_A, r)
    assert backend.get_document(WS_B, r["id"]) is None
    assert backend.get_image(WS_B, r["id"]) is None
    assert backend.list_documents(WS_B) == []
    assert backend.delete_document(WS_B, r["id"]) is False
    assert backend.update_result(WS_B, r["id"], {"z": 1}, 0, 0, 0, 0, "done") is False
    assert backend.mutate_result(WS_B, r["id"], lambda d: (d, 0, 0, 0, 0, "done")) is False
    assert backend.stats(WS_B) == {"documents": 0, "verified": 0, "healed": 0, "filled": 0, "not_recoverable": 0}
    assert backend.get_document(WS_A, r["id"]) == r["result"]


def test_update_delete_stats_and_queue(backend):
    a, b = row(), row(processing="queued")
    backend.insert_document(WS_A, a)
    backend.insert_document(WS_A, b)
    assert backend.update_result(WS_A, a["id"], {"new": True}, 5, 4, 2, 3, "running") is True
    assert backend.get_document(WS_A, a["id"]) == {"new": True}
    assert backend.update_result(WS_A, "f" * 32, {}, 0, 0, 0, 0, "done") is False
    assert backend.stats(WS_A) == {"documents": 2, "verified": 7, "healed": 5, "filled": 2, "not_recoverable": 3}
    assert set(backend.iter_queued()) == {(WS_A, a["id"]), (WS_A, b["id"])}
    assert backend.delete_document(WS_A, a["id"]) is True
    assert backend.delete_document(WS_A, a["id"]) is False
    assert backend.delete_workspace(WS_A) == 1
    assert backend.list_documents(WS_A) == []


def test_duplicate_id_is_a_storage_error(backend):
    r = row()
    backend.insert_document(WS_A, r)
    with pytest.raises(StorageUnavailable):
        backend.insert_document(WS_A, r)


def test_nothing_readable_goes_over_the_wire_or_into_the_database(backend, server):
    backend.insert_document(WS_A, row(filename="secret-invoice.png", text="CONFIDENTIAL-KNOWN-TEXT"))
    wire = json.dumps(server.seen).encode()
    stored = b"".join(bytes(v) for r in server.db.execute("SELECT filename, result, image FROM documents") for v in r)
    for blob in (wire, stored):
        assert b"secret-invoice" not in blob and b"CONFIDENTIAL-KNOWN-TEXT" not in blob
    assert b"image-bytes-" not in stored
    assert b"image-bytes-" not in wire.replace(b"\\", b"")  # the image is encrypted before it is encoded


def test_a_swapped_ciphertext_or_wrong_key_cannot_be_read(server):
    vault = Vault(os.urandom(32))
    b = TursoBackend(URL, server.token, vault, transport=server.transport)
    r1, r2 = row(), row(text="other")
    b.insert_document(WS_A, r1)
    b.insert_document(WS_A, r2)
    res1 = server.db.execute("SELECT result FROM documents WHERE id=?", (r1["id"],)).fetchone()[0]
    server.db.execute("UPDATE documents SET result=? WHERE id=?", (res1, r2["id"]))
    with pytest.raises(StorageUnavailable):
        b.get_document(WS_A, r2["id"])
    other = TursoBackend(URL, server.token, Vault(os.urandom(32)), transport=server.transport)
    with pytest.raises(StorageUnavailable):
        other.get_document(WS_A, r1["id"])


@pytest.mark.parametrize("evil", ["' OR '1'='1", "x'; DROP TABLE documents;--", "%", "0" * 32 + "' OR 1=1 --"])
def test_sql_injection_is_inert(backend, evil):
    r = row()
    backend.insert_document(WS_A, r)
    assert backend.get_document(WS_A, evil) is None
    assert backend.get_document(evil, r["id"]) is None
    assert backend.list_documents(evil) == []
    assert backend.get_document(WS_A, r["id"]) == r["result"]


def test_mutate_result_writes_counts_and_processing(backend):
    r = row()
    backend.insert_document(WS_A, r)
    assert backend.mutate_result(WS_A, r["id"], lambda d: ({**d, "n": 1}, 1, 2, 3, 4, "queued")) is True
    assert backend.get_document(WS_A, r["id"]) == {**r["result"], "n": 1}
    assert backend.stats(WS_A)["healed"] == 2
    assert backend.list_documents(WS_A)[0]["processing"] == "queued"


def test_mutate_result_retries_when_another_writer_got_in_first(backend, server):
    """The change is recomputed from the newer value; nothing is lost."""
    r = row()
    backend.insert_document(WS_A, r)
    raced = []

    def racing_writer(sql):
        if sql.startswith("UPDATE") and not raced:
            raced.append(True)
            backend.update_result(WS_A, r["id"], {"other": "writer"}, 0, 0, 0, 0, "done")

    server.before_execute = racing_writer
    seen = []

    def change(d):
        seen.append(dict(d))
        return ({**d, "mine": True}, 0, 0, 0, 0, "done")

    assert backend.mutate_result(WS_A, r["id"], change) is True
    assert len(seen) == 2 and seen[1] == {"other": "writer"}
    assert backend.get_document(WS_A, r["id"]) == {"other": "writer", "mine": True}


def test_mutate_result_gives_up_when_it_never_wins(backend, server):
    r = row()
    backend.insert_document(WS_A, r)
    server.before_execute = lambda sql: (
        backend.update_result(WS_A, r["id"], {"x": uuid.uuid4().hex}, 0, 0, 0, 0, "done")
        if sql.startswith("UPDATE") and "AND result" in sql else None
    )
    with pytest.raises(StorageUnavailable):
        backend.mutate_result(WS_A, r["id"], lambda d: (d, 0, 0, 0, 0, "done"))


def test_a_failed_request_is_a_storage_error_that_leaks_nothing(backend, server, caplog):
    server.fail_with = 500
    with pytest.raises(StorageUnavailable) as err:
        backend.list_documents(WS_A)
    text = str(err.value) + caplog.text
    assert "secret-db" not in text and server.token not in text and "boom" not in text


def test_a_wrong_token_is_a_storage_error(server):
    with pytest.raises(StorageUnavailable):
        TursoBackend(URL, "wrong", Vault(os.urandom(32)), transport=server.transport)


def test_the_token_is_sent_as_a_bearer_header_only(backend, server):
    backend.list_documents(WS_A)
    assert server.token not in json.dumps(server.seen)


def test_the_table_is_created_once_and_existing_rows_survive_a_second_start(server):
    vault = Vault(os.urandom(32))
    first = TursoBackend(URL, server.token, vault, transport=server.transport)
    r = row()
    first.insert_document(WS_A, r)
    second = TursoBackend(URL, server.token, vault, transport=server.transport)
    assert second.get_document(WS_A, r["id"]) == r["result"]


# --- make_store ------------------------------------------------------------------------------------------------

KEY = "A" * 43  # urlsafe base64 of 32 bytes


def test_make_store_uses_turso_when_configured(tmp_path, server, monkeypatch):
    monkeypatch.setattr("app.storage.TURSO_TRANSPORT", server.transport, raising=False)
    env = {"VERIX_ENCRYPTION_KEY": KEY, "VERIX_TURSO_URL": "libsql://verix-test.turso.io", "VERIX_TURSO_TOKEN": server.token}
    store = make_store(env, tmp_path / "data")
    assert isinstance(store.backend, TursoBackend)
    assert not (tmp_path / "data").exists()  # nothing local


@pytest.mark.parametrize("url", [
    "http://verix-test.turso.io", "https://evil.example.com", "https://turso.io.evil.com",
    "https://verix-test.turso.io@evil.com", "https://127.0.0.1", "https://verix-test.turso.io/../x", "ftp://a.turso.io",
])
def test_make_store_refuses_a_url_that_is_not_a_turso_host(tmp_path, url):
    env = {"VERIX_ENCRYPTION_KEY": KEY, "VERIX_TURSO_URL": url, "VERIX_TURSO_TOKEN": "t"}
    with pytest.raises(RuntimeError) as err:
        make_store(env, tmp_path)
    assert "t" != str(err.value) and url not in str(err.value)


def test_make_store_needs_the_token_with_the_url(tmp_path):
    with pytest.raises(RuntimeError):
        make_store({"VERIX_ENCRYPTION_KEY": KEY, "VERIX_TURSO_URL": URL}, tmp_path)


def test_storage_turso_without_settings_refuses_to_start_instead_of_using_a_temporary_file(tmp_path):
    with pytest.raises(RuntimeError):
        make_store({"VERIX_ENCRYPTION_KEY": KEY, "VERIX_STORAGE": "turso"}, tmp_path / "data")
    assert not (tmp_path / "data").exists()


def test_default_is_still_local_sqlite(tmp_path):
    store = make_store({"VERIX_ENCRYPTION_KEY": KEY}, tmp_path / "data")
    assert (tmp_path / "data" / "verix.sqlite3").exists() and not isinstance(store.backend, TursoBackend)



# --- the whole app on top of it (background job, polling, library, export), as it runs on Render ------------------

def test_the_app_runs_end_to_end_on_turso(tmp_path, server):
    import time

    from fastapi.testclient import TestClient

    from app.db import Store
    from app.main import create_app
    from app.recovery import NullVisionProvider

    store = Store(TursoBackend(URL, server.token, Vault(os.urandom(32)), transport=server.transport))
    client = TestClient(create_app(data_dir=tmp_path / "data", vision=NullVisionProvider(), store=store))

    queued = client.post("/api/samples/clean")
    assert queued.status_code == 202
    doc_id = queued.json()["id"]
    for _ in range(300):  # real OCR and healing run on a background thread
        body = client.get(f"/api/documents/{doc_id}").json()
        if body["processing"] in ("done", "failed"):
            break
        time.sleep(0.2)
    assert body["processing"] == "done" and body["outcome"] == "complete", body.get("outcome")
    assert {f["field"]: f["final_value"] for f in body["fields"]}["total"]

    assert [d["id"] for d in client.get("/api/documents").json()] == [doc_id]
    assert client.get(f"/api/documents/{doc_id}/image").content.startswith(b"\x89PNG")
    assert client.get(f"/api/documents/{doc_id}/export?format=csv").status_code == 200
    assert client.get("/api/stats").json()["documents"] == 1

    stored = b"".join(bytes(v) for r in server.db.execute("SELECT filename, result, image FROM documents") for v in r)
    assert b"total" not in stored and b"\x89PNG" not in stored  # only ciphertext reached Turso

    assert client.delete(f"/api/documents/{doc_id}").status_code in (200, 204)
    assert client.get("/api/documents").json() == []


@pytest.mark.parametrize("scheme", ["libsql://", "turso://", "https://", "HTTPS://"])
def test_make_store_accepts_every_documented_address_form(tmp_path, server, monkeypatch, scheme):
    monkeypatch.setattr("app.storage.TURSO_TRANSPORT", server.transport)
    env = {"VERIX_ENCRYPTION_KEY": KEY, "VERIX_TURSO_URL": f"  {scheme}verix-db-org.aws-us-west-2.turso.io\n",
           "VERIX_TURSO_TOKEN": server.token}
    assert isinstance(make_store(env, tmp_path / "data").backend, TursoBackend)


@pytest.mark.parametrize("url, hint", [
    ("verix-db.turso.io", "must start with"),
    ("ftp://verix-db.turso.io", "must start with"),
    ('"libsql://verix-db.turso.io"', "unexpected character"),
    ("libsql://verix-db.turso.io?authToken=SECRET-TOKEN", "unexpected character"),
    ("libsql://verix db.turso.io", "unexpected character"),
    ("https://verix-db.turso.io/v2/pipeline", "only the address"),
    ("https://verix-db.example.com", "end with .turso.io"),
])
def test_the_url_error_says_which_part_is_wrong_without_repeating_the_value(tmp_path, url, hint):
    env = {"VERIX_ENCRYPTION_KEY": KEY, "VERIX_TURSO_URL": url, "VERIX_TURSO_TOKEN": "t"}
    with pytest.raises(RuntimeError) as err:
        make_store(env, tmp_path / "data")
    message = str(err.value)
    assert hint in message
    assert "SECRET-TOKEN" not in message and "verix" not in message and "example.com" not in message
