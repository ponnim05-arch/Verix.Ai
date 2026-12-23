import logging
import os
import sqlite3
import uuid

import pytest

from app.crypto import Vault
from app.db import StorageUnavailable
from app.sqlite_backend import SqliteBackend

PNG = b"\x89PNG\r\n\x1a\n" + b"image-bytes-" * 20
WS_A = "a" * 64
WS_B = "b" * 64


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
def backend(tmp_path):
    return SqliteBackend(tmp_path / "v.sqlite3", Vault(os.urandom(32)))


def test_round_trip(backend):
    r = row()
    backend.insert_document(WS_A, r)
    assert backend.get_document(WS_A, r["id"]) == r["result"]
    assert backend.get_image(WS_A, r["id"]) == PNG


def test_unknown_id_is_none(backend):
    assert backend.get_document(WS_A, "0" * 32) is None
    assert backend.get_image(WS_A, "0" * 32) is None


def test_list_newest_first_with_decrypted_filename(backend):
    a, b = row(filename="a.png"), row(filename="b.png")
    backend.insert_document(WS_A, a)
    backend.insert_document(WS_A, b)
    items = backend.list_documents(WS_A)
    assert {i["id"] for i in items} == {a["id"], b["id"]}
    assert set(items[0]) == {
        "id", "filename", "created_at", "verified", "healed", "filled", "not_recoverable", "processing"}
    assert {i["filename"] for i in items} == {"a.png", "b.png"}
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
    assert backend.stats(WS_B) == {"documents": 0, "verified": 0, "healed": 0, "filled": 0, "not_recoverable": 0}
    assert backend.get_document(WS_A, r["id"]) == r["result"]


def test_update_result(backend):
    r = row()
    backend.insert_document(WS_A, r)
    assert backend.update_result(WS_A, r["id"], {"new": True}, 5, 4, 2, 3, "queued") is True
    assert backend.get_document(WS_A, r["id"]) == {"new": True}
    assert backend.stats(WS_A) == {"documents": 1, "verified": 5, "healed": 4, "filled": 2, "not_recoverable": 3}
    assert backend.list_documents(WS_A)[0]["processing"] == "queued"
    assert backend.update_result(WS_A, "f" * 32, {}, 0, 0, 0, 0, "done") is False


def test_delete_document_and_workspace(backend):
    a1, a2, b1 = row(), row(), row()
    backend.insert_document(WS_A, a1)
    backend.insert_document(WS_A, a2)
    backend.insert_document(WS_B, b1)
    assert backend.delete_document(WS_A, a1["id"]) is True
    assert backend.delete_document(WS_A, a1["id"]) is False
    assert backend.delete_workspace(WS_A) == 1
    assert backend.list_documents(WS_A) == []
    assert len(backend.list_documents(WS_B)) == 1


def test_stats_sums(backend):
    backend.insert_document(WS_A, row(verified=2, healed=1, filled=1, not_recoverable=0))
    backend.insert_document(WS_A, row(verified=3, healed=0, filled=2, not_recoverable=2))
    assert backend.stats(WS_A) == {"documents": 2, "verified": 5, "healed": 1, "filled": 3, "not_recoverable": 2}


def test_duplicate_id_is_a_storage_error(backend):
    r = row()
    backend.insert_document(WS_A, r)
    with pytest.raises(StorageUnavailable):
        backend.insert_document(WS_A, r)


def test_data_on_disk_is_ciphertext(tmp_path):
    path = tmp_path / "enc.sqlite3"
    b = SqliteBackend(path, Vault(os.urandom(32)))
    b.insert_document(WS_A, row(filename="secret-invoice.png", text="CONFIDENTIAL-KNOWN-TEXT"))
    b.close()
    raw = b"".join(p.read_bytes() for p in tmp_path.glob("enc.sqlite3*"))
    assert len(raw) > 0
    assert b"secret-invoice" not in raw
    assert b"CONFIDENTIAL-KNOWN-TEXT" not in raw
    assert b"\x89PNG" not in raw
    assert b"image-bytes-" not in raw


def test_swapped_ciphertext_between_rows_fails_to_decrypt(tmp_path):
    path = tmp_path / "swap.sqlite3"
    b = SqliteBackend(path, Vault(os.urandom(32)))
    r1, r2 = row(), row(text="other")
    b.insert_document(WS_A, r1)
    b.insert_document(WS_A, r2)
    conn = sqlite3.connect(path)
    res1 = conn.execute("SELECT result FROM documents WHERE id=?", (r1["id"],)).fetchone()[0]
    conn.execute("UPDATE documents SET result=? WHERE id=?", (res1, r2["id"]))
    conn.commit()
    conn.close()
    with pytest.raises(StorageUnavailable):
        b.get_document(WS_A, r2["id"])
    assert b.get_document(WS_A, r1["id"]) == r1["result"]


def test_wrong_key_cannot_read(tmp_path):
    path = tmp_path / "k.sqlite3"
    b = SqliteBackend(path, Vault(os.urandom(32)))
    r = row()
    b.insert_document(WS_A, r)
    b.close()
    other = SqliteBackend(path, Vault(os.urandom(32)))
    with pytest.raises(StorageUnavailable):
        other.get_document(WS_A, r["id"])


@pytest.mark.parametrize("evil", ["' OR '1'='1", "x'; DROP TABLE documents;--", "%", "0" * 32 + "' OR 1=1 --"])
def test_sql_injection_is_inert(backend, evil):
    r = row()
    backend.insert_document(WS_A, r)
    assert backend.get_document(evil, r["id"]) is None
    assert backend.get_document(WS_A, evil) is None
    assert backend.get_image(evil, evil) is None
    assert backend.list_documents(evil) == []
    assert backend.delete_document(evil, evil) is False
    assert backend.delete_workspace(evil) == 0
    assert backend.get_document(WS_A, r["id"]) == r["result"]


def test_pragmas_applied(backend):
    cur = backend._conn
    assert cur.execute("PRAGMA foreign_keys").fetchone()[0] == 1
    assert cur.execute("PRAGMA secure_delete").fetchone()[0] == 1
    assert cur.execute("PRAGMA journal_mode").fetchone()[0].lower() == "wal"


def test_closed_database_is_storage_unavailable_without_leaking_paths(tmp_path, caplog):
    path = tmp_path / "secretdir" / "closed.sqlite3"
    path.parent.mkdir()
    b = SqliteBackend(path, Vault(os.urandom(32)))
    b.close()
    with caplog.at_level(logging.ERROR, logger="verix.storage"):
        with pytest.raises(StorageUnavailable) as exc:
            b.list_documents(WS_A)
    assert "secretdir" not in str(exc.value) and str(tmp_path) not in str(exc.value)
    assert exc.value.__cause__ is None and exc.value.__suppress_context__
    assert str(exc.value) == "Storage request failed: list_documents"
    assert "secretdir" not in caplog.text and "ProgrammingError" in caplog.text


def test_corrupt_database_is_storage_unavailable(tmp_path):
    path = tmp_path / "bad.sqlite3"
    path.write_bytes(b"this is not a sqlite database" * 100)
    with pytest.raises(StorageUnavailable) as exc:
        SqliteBackend(path, Vault(os.urandom(32)))
    assert str(tmp_path) not in str(exc.value)


def test_database_files_are_private_to_the_owner(tmp_path):
    import os
    import stat

    from app.crypto import Vault
    from app.sqlite_backend import SqliteBackend

    path = tmp_path / "private.sqlite3"
    backend = SqliteBackend(path, Vault(os.urandom(32)))
    backend.insert_document(
        "ws", {"id": "a" * 32, "filename": "x.png", "result": {}, "image": b"png", "verified": 0, "healed": 0, "filled": 0, "not_recoverable": 0}
    )
    for candidate in (path, tmp_path / "private.sqlite3-wal", tmp_path / "private.sqlite3-shm"):
        if candidate.exists():
            assert stat.S_IMODE(candidate.stat().st_mode) == 0o600, candidate.name
    backend.close()


# --- M2: one damaged row must not lock the whole library ---


def test_a_damaged_row_is_skipped_in_listing_but_503_on_a_direct_read(tmp_path, caplog):
    import logging
    import os
    import sqlite3
    import uuid

    from app.crypto import Vault
    from app.db import StorageUnavailable, Store
    from app.schema import DocumentResult, FieldRecord, FieldStatus

    path = tmp_path / "d.sqlite3"
    store = Store(SqliteBackend(path, Vault(os.urandom(32))))
    ws = "c" * 64
    good, bad = uuid.uuid4().hex, uuid.uuid4().hex
    for doc_id in (good, bad):
        store.save(
            ws,
            DocumentResult(
                id=doc_id, filename="x.png", rule_results=[],
                fields=[FieldRecord(field="total", original_value=None, final_value=None,
                                    status=FieldStatus.NOT_RECOVERABLE, reason="Not found on the document")],
            ),
            b"png",
        )
    raw = sqlite3.connect(path)
    raw.execute("UPDATE documents SET filename = x'00', result = x'00' WHERE id = ?", (bad,))
    raw.commit()
    raw.close()

    with caplog.at_level(logging.ERROR, logger="verix.storage"):
        assert [d.id for d in store.list(ws)] == [good]
    assert "DecryptionError" in caplog.text and "x.png" not in caplog.text and bad not in caplog.text
    with pytest.raises(StorageUnavailable):
        store.get(ws, bad)
    assert store.get(ws, good) is not None
    assert store.delete(ws, bad) is True  # a damaged row can still be removed
    assert store.stats(ws)["documents"] == 1


# --- processing column, queue and in-place migration of the previous table ---

OLD_DDL = """
CREATE TABLE documents (
    id TEXT PRIMARY KEY CHECK (length(id) = 32),
    workspace TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    filename BLOB NOT NULL,
    result BLOB NOT NULL,
    image BLOB NOT NULL,
    verified INT NOT NULL,
    recovered INT NOT NULL,
    needs_review INT NOT NULL
);
CREATE INDEX documents_workspace_created ON documents (workspace, created_at DESC);
"""


def make_old_db(path, vault, rows):
    """A database exactly as the previous version created it, holding (id, verified, recovered, needs_review) rows."""
    conn = sqlite3.connect(path)
    conn.executescript(OLD_DDL)
    for doc_id, verified, recovered, needs_review in rows:
        conn.execute(
            "INSERT INTO documents (id, workspace, filename, result, image, verified, recovered, needs_review)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (doc_id, WS_A, vault.encrypt(b"old.png", f"documents:filename:{doc_id}".encode()),
             vault.encrypt(b'{"old": true}', f"documents:result:{doc_id}".encode()),
             vault.encrypt(PNG, f"documents:image:{doc_id}".encode()), verified, recovered, needs_review),
        )
    conn.commit()
    conn.close()


def columns(path):
    conn = sqlite3.connect(path)
    cols = {r[1]: r for r in conn.execute("PRAGMA table_info(documents)")}
    conn.close()
    return cols


def test_new_database_has_the_new_columns(tmp_path):
    SqliteBackend(tmp_path / "n.sqlite3", Vault(os.urandom(32))).close()
    assert set(columns(tmp_path / "n.sqlite3")) == {
        "id", "workspace", "created_at", "filename", "result", "image",
        "verified", "healed", "filled", "not_recoverable", "processing", "facts"}


def test_old_table_is_migrated_in_place_keeping_every_row(tmp_path):
    vault = Vault(os.urandom(32))
    path = tmp_path / "old.sqlite3"
    done, pending = "1" * 32, "2" * 32
    make_old_db(path, vault, [(done, 3, 1, 0), (pending, 2, 0, 4)])
    backend = SqliteBackend(path, vault)
    assert set(columns(path)) >= {"healed", "filled", "not_recoverable", "processing"}
    assert not set(columns(path)) & {"recovered", "needs_review"}
    assert backend.get_document(WS_A, done) == {"old": True}  # still decrypts
    assert backend.get_image(WS_A, pending) == PNG
    by_id = {d["id"]: d for d in backend.list_documents(WS_A)}
    assert (by_id[done]["verified"], by_id[done]["healed"], by_id[done]["filled"], by_id[done]["not_recoverable"]) == (3, 1, 0, 0)
    assert (by_id[pending]["verified"], by_id[pending]["healed"], by_id[pending]["not_recoverable"]) == (2, 0, 4)
    assert backend.stats(WS_A) == {"documents": 2, "verified": 5, "healed": 1, "filled": 0, "not_recoverable": 4}


def test_migration_requeues_rows_that_had_fields_needing_review(tmp_path):
    vault = Vault(os.urandom(32))
    path = tmp_path / "old.sqlite3"
    make_old_db(path, vault, [("1" * 32, 3, 1, 0), ("2" * 32, 2, 0, 4)])
    backend = SqliteBackend(path, vault)
    by_id = {d["id"]: d["processing"] for d in backend.list_documents(WS_A)}
    assert by_id == {"1" * 32: "done", "2" * 32: "queued"}
    assert backend.iter_queued() == [(WS_A, "2" * 32)]


def test_migration_is_idempotent_and_does_not_requeue_again(tmp_path):
    vault = Vault(os.urandom(32))
    path = tmp_path / "old.sqlite3"
    make_old_db(path, vault, [("2" * 32, 2, 0, 4)])
    SqliteBackend(path, vault).close()
    backend = SqliteBackend(path, vault)  # second open: nothing to migrate
    assert backend.update_result(WS_A, "2" * 32, {"old": True}, 2, 0, 0, 4, "done") is True  # healing finished
    backend.close()
    again = SqliteBackend(path, vault)  # third open must not flip the finished row back to queued
    assert again.iter_queued() == []
    assert again.get_document(WS_A, "2" * 32) == {"old": True}


def test_iter_queued_orders_oldest_first_and_skips_done_and_failed(backend):
    a, b, c, d = row(processing="queued"), row(processing="running"), row(processing="done"), row(processing="failed")
    for r in (a, b, c, d):
        backend.insert_document(WS_A, r)
    assert {doc for _, doc in backend.iter_queued()} == {a["id"], b["id"]}
    assert all(ws == WS_A for ws, _ in backend.iter_queued())


def test_mutate_result_writes_counts_and_processing(backend):
    r = row()
    backend.insert_document(WS_A, r)
    assert backend.mutate_result(WS_A, r["id"], lambda data: ({"changed": True}, 1, 2, 3, 4, "running")) is True
    assert backend.get_document(WS_A, r["id"]) == {"changed": True}
    assert backend.stats(WS_A) == {"documents": 1, "verified": 1, "healed": 2, "filled": 3, "not_recoverable": 4}
    assert backend.iter_queued() == [(WS_A, r["id"])]
