"""What the business part stores: encrypted facts next to each document, the profile, and moving a workspace."""

import os
import sqlite3
import uuid

import pytest

from app.crypto import Vault
from app.db import Store
from app.schema import DocumentResult
from app.sqlite_backend import SqliteBackend
from app.turso_backend import TursoBackend
from docfactory import not_recoverable, verified
from turso_fake import FakeTurso

ME, OTHER = "a" * 64, "b" * 64


@pytest.fixture(params=["sqlite", "turso"])
def store(request, tmp_path):
    vault = Vault(os.urandom(32))
    if request.param == "sqlite":
        backend = SqliteBackend(tmp_path / "b.sqlite3", vault)
        backend.raw = backend._conn
    else:
        server = FakeTurso()
        backend = TursoBackend("https://db.turso.io", "test-token", vault, transport=server.transport)
        backend.raw = server.db
    yield Store(backend)
    backend.close()


def document(**over):
    fields = over.pop("fields", [
        verified("invoice_number", "AT-9"), verified("date", "16-09-2026"), verified("vendor_name", "Asha Traders"),
        verified("customer_name", "Lotus Hotel"), verified("subtotal", "Rs. 1,000.00"), verified("tax", "Rs. 180.00"),
        verified("total", "Rs. 1,180.00"),
    ])
    return DocumentResult(id=uuid.uuid4().hex, filename="a.png", fields=fields, rule_results=[], **over)


def test_entries_carry_the_facts_a_report_needs(store):
    doc = document(section="sale", kind="credit_note", currency="INR", content_hash="c" * 64)
    store.save(ME, doc, b"png")
    [entry] = store.entries(ME)
    assert (entry.id, entry.filename, entry.processing) == (doc.id, "a.png", "done")
    assert (entry.section, entry.kind, entry.currency, entry.content_hash) == ("sale", "credit_note", "INR", "c" * 64)
    assert (entry.number, entry.date, entry.seller, entry.buyer) == ("AT-9", "2026-09-16", "Asha Traders", "Lotus Hotel")
    assert (entry.total, entry.tax) == ("1180.00", "180.00")
    assert store.entries(OTHER) == []


def test_facts_follow_every_kind_of_write(store):
    doc = document(section="sale")
    store.save(ME, doc, b"png")

    def to_purchase(result):
        result.section = "purchase"
        return result

    store.mutate(ME, doc.id, to_purchase)
    assert store.entries(ME)[0].section == "purchase"
    doc.section = None
    store.update(ME, doc)
    assert store.entries(ME)[0].section is None


def test_a_tax_that_was_not_read_is_unknown_and_a_bill_without_tax_has_zero(store):
    unread = document(fields=[verified("total", "1,180.00"), not_recoverable("tax", "18O.OO")])
    plain = document(fields=[verified("subtotal", "1,500.00"), verified("total", "1,500.00")])
    store.save(ME, unread, b"png")
    store.save(ME, plain, b"png")
    tax = {e.id: e.tax for e in store.entries(ME)}
    assert tax == {unread.id: None, plain.id: "0"}


def test_facts_and_profile_are_encrypted(store):
    store.save(ME, document(section="sale"), b"png")
    store.save_profile(ME, {"name": "Asha Traders", "gstin": None})
    raw = store.backend.raw
    blobs = [bytes(r[0]) for r in raw.execute("SELECT facts FROM documents UNION ALL SELECT data FROM profiles")]
    assert len(blobs) == 2
    assert not any(word in blob for blob in blobs for word in (b"Asha", b"Lotus", b"sale", b"1180"))


def test_profile_is_per_workspace_and_replaced(store):
    assert store.profile(ME) is None
    store.save_profile(ME, {"name": "One"})
    store.save_profile(ME, {"name": "Two"})
    assert store.profile(ME) == {"name": "Two"}
    assert store.profile(OTHER) is None


def test_deleting_everything_deletes_the_profile_too(store):
    store.save(ME, document(), b"png")
    store.save_profile(ME, {"name": "One"})
    store.save_profile(OTHER, {"name": "Other"})
    assert store.delete_all(ME) == 1  # documents only are counted
    assert store.profile(ME) is None and store.profile(OTHER) == {"name": "Other"}


def test_moving_takes_finished_documents_and_the_profile(store):
    done, busy = document(section="sale"), document(processing="queued", fields=[])
    for doc in (done, busy):
        store.save(ME, doc, b"png")
    store.save_profile(ME, {"name": "Mine"})
    assert store.move(ME, OTHER) == 1
    assert [e.id for e in store.entries(OTHER)] == [done.id]
    assert [e.id for e in store.entries(ME)] == [busy.id]  # its job still writes to this workspace
    assert store.get(OTHER, done.id).section == "sale" and store.image_bytes(OTHER, done.id) == b"png"
    assert store.profile(OTHER) == {"name": "Mine"} and store.profile(ME) is None


def test_moving_never_replaces_the_accounts_own_profile(store):
    store.save_profile(ME, {"name": "Browser"})
    store.save_profile(OTHER, {"name": "Account"})
    store.move(ME, OTHER)
    assert store.profile(OTHER) == {"name": "Account"}


OLD_TABLE = """CREATE TABLE documents (id TEXT PRIMARY KEY CHECK (length(id) = 32), workspace TEXT NOT NULL,
 created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')), filename BLOB NOT NULL, result BLOB NOT NULL,
 image BLOB NOT NULL, verified INT NOT NULL, healed INT NOT NULL DEFAULT 0, filled INT NOT NULL DEFAULT 0,
 not_recoverable INT NOT NULL DEFAULT 0, processing TEXT NOT NULL DEFAULT 'done')"""


@pytest.mark.parametrize("kind", ["sqlite", "turso"])
def test_a_database_made_by_the_version_on_main_gains_the_column_and_keeps_its_rows(kind, tmp_path):
    vault, path, server = Vault(os.urandom(32)), tmp_path / "old.sqlite3", FakeTurso()

    def connect():
        if kind == "sqlite":
            return SqliteBackend(path, vault)
        return TursoBackend("https://db.turso.io", "test-token", vault, transport=server.transport)

    raw = sqlite3.connect(path) if kind == "sqlite" else server.db
    raw.execute(OLD_TABLE)
    doc_id = "d" * 32
    seal = lambda column, data: vault.encrypt(data, f"documents:{column}:{doc_id}".encode())  # noqa: E731
    body = document().model_copy(update={"id": doc_id}).model_dump_json(exclude={"section", "kind", "currency", "content_hash"})
    raw.execute("INSERT INTO documents (id, workspace, filename, result, image, verified) VALUES (?, ?, ?, ?, ?, 7)",
                (doc_id, ME, seal("filename", b"old.png"), seal("result", body.encode()), seal("image", b"png")))
    if kind == "sqlite":
        raw.commit()
        raw.close()
    for _ in range(2):  # opening twice changes nothing more
        store = Store(connect())
        [entry] = store.entries(ME)
        assert (entry.filename, entry.section, entry.total) == ("old.png", None, None)  # no facts yet: not sorted
        assert store.get(ME, doc_id).kind == "invoice"
        store.backend.close() if kind == "sqlite" else None
    store = Store(connect())
    store.mutate(ME, doc_id, lambda r: r.model_copy(update={"section": "sale"}))
    assert store.entries(ME)[0].total == "1180.00"


def test_records_are_encrypted_scoped_replaced_and_deleted(store):
    store.save_records(ME, "expense", [("1" * 32, {"note": "Rent"}), ("2" * 32, {"note": "Power"})])
    store.save_records(ME, "expense", [("1" * 32, {"note": "Shop rent"})])
    assert store.records(ME, "expense") == [("1" * 32, {"note": "Shop rent"}), ("2" * 32, {"note": "Power"})]
    assert store.records(OTHER, "expense") == [] and store.records(ME, "product") == []
    assert not any(b"ent" in bytes(r[0]) for r in store.backend.raw.execute("SELECT data FROM records"))
    assert store.delete_record(OTHER, "expense", "1" * 32) is False
    assert store.delete_record(ME, "expense", "1" * 32) is True


def test_records_follow_the_documents(store):
    doc = document()
    store.save(ME, doc, b"png")
    store.save_records(ME, "vector", [(doc.id, {"v": "x"})])
    store.save_records(ME, "product", [("3" * 32, {"name": "Rice"})])
    store.move(ME, OTHER)
    assert store.records(OTHER, "product") == [("3" * 32, {"name": "Rice"})] and store.records(ME, "product") == []
    store.delete(OTHER, doc.id)
    assert store.records(OTHER, "vector") == []
    store.delete_all(OTHER)
    assert store.records(OTHER, "product") == []


def test_many_documents_are_saved_at_once(store):
    docs = [document() for _ in range(120)]
    store.save_many(ME, [(d, b"") for d in docs])
    assert len(store.entries(ME)) == 120 and store.image_bytes(ME, docs[0].id) == b""
