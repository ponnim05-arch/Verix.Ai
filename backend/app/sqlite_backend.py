"""Encrypted SQLite storage, one row per document (and one profile per workspace), scoped by workspace.

filename, result, image, facts and the profile are AES-256-GCM encrypted with the place (column and id) as associated data.
Plaintext columns: id, workspace (a hash), created_at, the four counts and the job state (`processing`),
which the library and the startup queue need. All SQL is parameterised.
"""

import json
import logging
import os
import sqlite3
import threading
from collections.abc import Callable
from pathlib import Path
from typing import TypeVar

from app.business import Entry, facts
from app.crypto import DecryptionError, Vault
from app.db import LEGACY_COLUMN_RENAMES, LEGACY_REQUEUE_COLUMN, StorageUnavailable

log = logging.getLogger("verix.storage")
T = TypeVar("T")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS documents (
    id TEXT PRIMARY KEY CHECK (length(id) = 32),
    workspace TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    filename BLOB NOT NULL,
    result BLOB NOT NULL,
    image BLOB NOT NULL,
    verified INT NOT NULL,
    healed INT NOT NULL DEFAULT 0,
    filled INT NOT NULL DEFAULT 0,
    not_recoverable INT NOT NULL DEFAULT 0,
    processing TEXT NOT NULL DEFAULT 'done',
    facts BLOB
);
CREATE TABLE IF NOT EXISTS profiles (
    workspace TEXT PRIMARY KEY,
    data BLOB NOT NULL
);
CREATE TABLE IF NOT EXISTS records (
    workspace TEXT NOT NULL,
    kind TEXT NOT NULL,
    id TEXT NOT NULL,
    data BLOB NOT NULL,
    PRIMARY KEY (workspace, kind, id)
);
CREATE INDEX IF NOT EXISTS documents_workspace_created
    ON documents (workspace, created_at DESC);
"""


_UPDATE = (
    "UPDATE documents SET result = ?, facts = ?, verified = ?, healed = ?, filled = ?, not_recoverable = ?, processing = ?"
    " WHERE workspace = ? AND id = ?"
)


# Added to a table made before the business part existed (both backends).
ADD_FACTS = "ALTER TABLE documents ADD COLUMN facts BLOB"
LIST_ENTRIES = (
    "SELECT id, filename, created_at, processing, facts FROM documents WHERE workspace = ? ORDER BY created_at, id"
)
GET_PROFILE = "SELECT data FROM profiles WHERE workspace = ?"
PUT_PROFILE = "INSERT INTO profiles (workspace, data) VALUES (?, ?) ON CONFLICT (workspace) DO UPDATE SET data = excluded.data"
DELETE_PROFILE = "DELETE FROM profiles WHERE workspace = ?"
# Small encrypted records: kind = "product", "apart", "expense", "vector", "authenticity" (the report) "evidence" (its
# pictures), "review" or "submission" (who sent it): these have the document's id. Also "audit", "audit_head", "organization", "member".
GET_RECORD = "SELECT id, data FROM records WHERE workspace = ? AND kind = ? AND id = ?"
LIST_RECORDS = "SELECT id, data FROM records WHERE workspace = ? AND kind = ? ORDER BY id"
PUT_RECORD = (
    "INSERT INTO records (workspace, kind, id, data) VALUES (?, ?, ?, ?)"
    " ON CONFLICT (workspace, kind, id) DO UPDATE SET data = excluded.data"
)
DELETE_RECORD = "DELETE FROM records WHERE workspace = ? AND kind = ? AND id = ?"
# Records that belong to one document (id = the document's) and go with it.
DOCUMENT_RECORDS = ("vector", "authenticity", "evidence", "review", "submission")
# "Delete all" removes the invoices, not the organization they belonged to, nor the trail that says who deleted them.
DELETE_RECORDS = "DELETE FROM records WHERE workspace = ? AND kind NOT IN ('organization', 'audit', 'audit_head')"
# A trail is a chain and cannot be mixed into another one: app.audit adds its lines to the new one instead.
MOVE_RECORDS = "UPDATE OR REPLACE records SET workspace = ? WHERE workspace = ? AND kind NOT IN ('audit', 'audit_head')"
INSERT_DOCUMENT = (
    "INSERT INTO documents"
    " (id, workspace, filename, result, image, verified, healed, filled, not_recoverable, processing, facts)"
    " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
)
MOVE_DOCUMENTS = "UPDATE documents SET workspace = ? WHERE workspace = ? AND processing IN ('done', 'failed')"


def _aad(column: str, doc_id: str) -> bytes:
    return f"documents:{column}:{doc_id}".encode()


class Sealed:
    """What both backends encrypt and decrypt the same way. `vault` also seals the session cookie (app.signin)."""

    vault: Vault

    def _enc(self, column: str, doc_id: str, data: bytes) -> bytes:
        return self.vault.encrypt(data, _aad(column, doc_id))

    def _dec(self, column: str, doc_id: str, blob: bytes) -> bytes:
        return self.vault.decrypt(blob, _aad(column, doc_id))

    def _enc_facts(self, doc_id: str, result: dict) -> bytes:
        return self._enc("facts", doc_id, json.dumps(facts(result)).encode())

    def _entry(self, row: tuple) -> Entry | None:
        """None when the row's name cannot be decrypted (the library skips such a row too). Unreadable facts leave the
        document visible with nothing known about it, so it is listed as left out, never silently dropped."""
        doc_id, filename, created_at, processing, blob = row
        try:
            name = self._dec("filename", doc_id, filename).decode()
        except (DecryptionError, UnicodeDecodeError) as exc:
            log.error("skipping an unreadable document row: %s", type(exc).__name__)
            return None
        known = {}
        if blob is not None:
            try:
                known = json.loads(self._dec("facts", doc_id, blob))
            except (DecryptionError, ValueError) as exc:
                log.error("the facts of a document could not be read: %s", type(exc).__name__)
        return Entry(id=doc_id, filename=name, created_at=created_at, processing=processing, **known)

    def _document_values(self, workspace: str, row: dict) -> tuple:
        doc_id = row["id"]
        return (
            doc_id, workspace,
            self._enc("filename", doc_id, row["filename"].encode()),
            self._enc("result", doc_id, json.dumps(row["result"]).encode()),
            self._enc("image", doc_id, row["image"]),
            int(row["verified"]), int(row["healed"]), int(row["filled"]), int(row["not_recoverable"]),
            row.get("processing", "done"),
            self._enc_facts(doc_id, row["result"]),
        )

    def _seal_record(self, kind: str, record_id: str, data: dict) -> bytes:
        return self.vault.encrypt(json.dumps(data).encode(), f"records:{kind}:{record_id}".encode())

    def _open_records(self, kind: str, rows: list[tuple]) -> list[tuple[str, dict]]:
        out = []
        for record_id, blob in rows:
            try:
                out.append((record_id, json.loads(self.vault.decrypt(blob, f"records:{kind}:{record_id}".encode()))))
            except (DecryptionError, ValueError) as exc:  # one damaged record must not lock the page
                log.error("skipping an unreadable %s record: %s", kind, type(exc).__name__)
        return out

    def _seal_profile(self, workspace: str, profile: dict) -> bytes:
        return self.vault.encrypt(json.dumps(profile).encode(), f"profiles:data:{workspace}".encode())

    def _open_profile(self, workspace: str, blob: bytes) -> dict:
        return json.loads(self.vault.decrypt(blob, f"profiles:data:{workspace}".encode()))


class SqliteBackend(Sealed):
    def __init__(self, path: Path | str, vault: Vault):
        self.vault = vault
        self._lock = threading.Lock()
        self._run("open", self._open, path)

    def _open(self, path: Path | str) -> None:
        # Create the file private before SQLite does: its -wal and -shm files copy the main file's mode.
        if str(path) != ":memory:" and not Path(path).exists():
            Path(path).parent.mkdir(parents=True, exist_ok=True)
            os.close(os.open(path, os.O_WRONLY | os.O_CREAT, 0o600))
        self._conn = sqlite3.connect(str(path), check_same_thread=False)
        try:
            self._conn.execute("PRAGMA journal_mode=WAL")
            self._conn.execute("PRAGMA foreign_keys=ON")
            self._conn.execute("PRAGMA secure_delete=ON")
            self._conn.executescript(_SCHEMA)
            self._migrate()
            self._conn.commit()
        except sqlite3.Error:
            self._conn.close()
            raise

    def _migrate(self) -> None:
        """Bring a table made by the previous version up to date in place. Idempotent, keeps every row.

        The old count columns are renamed (see LEGACY_COLUMN_RENAMES), `filled` and `processing` are added, and
        a row that had fields needing a person's attention is queued again so the agent heals it on startup.
        """
        columns = {row[1] for row in self._conn.execute("PRAGMA table_info(documents)")}
        old = [(was, now) for was, now in LEGACY_COLUMN_RENAMES if was in columns]
        if not old and {"filled", "processing", "facts"} <= columns:
            return
        self._conn.execute("BEGIN IMMEDIATE")
        try:
            for was, now in old:
                self._conn.execute(f"ALTER TABLE documents RENAME COLUMN {was} TO {now}")  # fixed names, no input
            if "filled" not in columns:
                self._conn.execute("ALTER TABLE documents ADD COLUMN filled INT NOT NULL DEFAULT 0")
            if "processing" not in columns:
                self._conn.execute("ALTER TABLE documents ADD COLUMN processing TEXT NOT NULL DEFAULT 'done'")
            if "facts" not in columns:
                self._conn.execute(ADD_FACTS)
            if LEGACY_REQUEUE_COLUMN in columns:
                self._conn.execute("UPDATE documents SET processing = 'queued' WHERE not_recoverable > 0")
            self._conn.commit()
        except sqlite3.Error:
            self._conn.rollback()
            raise

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def _run(self, operation: str, work: Callable[..., T], *args) -> T:
        """Run work under the lock; any storage or decryption failure becomes StorageUnavailable."""
        try:
            with self._lock:
                return work(*args)
        except (sqlite3.Error, DecryptionError) as exc:
            log.error("storage operation %s failed: %s", operation, type(exc).__name__)
            raise StorageUnavailable(f"Storage request failed: {operation}") from None

    def insert_document(self, workspace: str, row: dict) -> None:
        self.insert_documents(workspace, [row])

    def insert_documents(self, workspace: str, rows: list[dict]) -> None:
        def work() -> None:
            self._conn.executemany(INSERT_DOCUMENT, [self._document_values(workspace, row) for row in rows])
            self._conn.commit()

        self._run_write("insert_document", work)

    def _run_write(self, operation: str, work: Callable[[], T]) -> T:
        def guarded() -> T:
            try:
                return work()
            except BaseException:
                try:
                    self._conn.rollback()
                except sqlite3.Error:
                    pass
                raise

        return self._run(operation, guarded)

    def get_document(self, workspace: str, doc_id: str) -> dict | None:
        def work() -> dict | None:
            found = self._conn.execute(
                "SELECT result FROM documents WHERE workspace = ? AND id = ?", (workspace, doc_id)
            ).fetchone()
            if found is None:
                return None
            return json.loads(self._dec("result", doc_id, found[0]))

        return self._run("get_document", work)

    def get_image(self, workspace: str, doc_id: str) -> bytes | None:
        def work() -> bytes | None:
            found = self._conn.execute(
                "SELECT image FROM documents WHERE workspace = ? AND id = ?", (workspace, doc_id)
            ).fetchone()
            return None if found is None else self._dec("image", doc_id, found[0])

        return self._run("get_image", work)

    def list_documents(self, workspace: str) -> list[dict]:
        def work() -> list[dict]:
            rows = self._conn.execute(
                "SELECT id, filename, created_at, verified, healed, filled, not_recoverable, processing FROM documents"
                " WHERE workspace = ? ORDER BY created_at DESC, id DESC",
                (workspace,),
            ).fetchall()
            listed = []
            for r in rows:
                try:
                    filename = self._dec("filename", r[0], r[1]).decode()
                except (DecryptionError, UnicodeDecodeError) as exc:
                    # One damaged row must not lock the whole library; log the class only, never the row.
                    log.error("skipping an unreadable document row: %s", type(exc).__name__)
                    continue
                listed.append(
                    {
                        "id": r[0],
                        "filename": filename,
                        "created_at": r[2],
                        "verified": r[3],
                        "healed": r[4],
                        "filled": r[5],
                        "not_recoverable": r[6],
                        "processing": r[7],
                    }
                )
            return listed

        return self._run("list_documents", work)

    def update_result(
        self, workspace: str, doc_id: str, result: dict,
        verified: int, healed: int, filled: int, not_recoverable: int, processing: str,
    ) -> bool:
        def work() -> bool:
            cur = self._conn.execute(_UPDATE, (
                self._enc("result", doc_id, json.dumps(result).encode()), self._enc_facts(doc_id, result),
                int(verified), int(healed), int(filled), int(not_recoverable), processing, workspace, doc_id,
            ))
            self._conn.commit()
            return cur.rowcount > 0

        return self._run_write("update_result", work)

    def mutate_result(
        self, workspace: str, doc_id: str, change: Callable[[dict], tuple[dict, int, int, int, int, str]]
    ) -> bool:
        """Read, change and write one row while holding the lock and a write transaction."""

        def work() -> bool:
            self._conn.execute("BEGIN IMMEDIATE")
            found = self._conn.execute(
                "SELECT result FROM documents WHERE workspace = ? AND id = ?", (workspace, doc_id)
            ).fetchone()
            if found is None:
                self._conn.rollback()
                return False
            result, verified, healed, filled, not_recoverable, processing = change(
                json.loads(self._dec("result", doc_id, found[0]))
            )
            self._conn.execute(_UPDATE, (
                self._enc("result", doc_id, json.dumps(result).encode()), self._enc_facts(doc_id, result),
                int(verified), int(healed), int(filled), int(not_recoverable), processing, workspace, doc_id,
            ))
            self._conn.commit()
            return True

        return self._run_write("mutate_result", work)

    def delete_document(self, workspace: str, doc_id: str) -> bool:
        def work() -> bool:
            cur = self._conn.execute(
                "DELETE FROM documents WHERE workspace = ? AND id = ?", (workspace, doc_id)
            )
            for kind in DOCUMENT_RECORDS:
                self._conn.execute(DELETE_RECORD, (workspace, kind, doc_id))
            self._conn.commit()
            return cur.rowcount > 0

        return self._run_write("delete_document", work)

    def delete_workspace(self, workspace: str) -> int:
        def work() -> int:
            cur = self._conn.execute("DELETE FROM documents WHERE workspace = ?", (workspace,))
            self._conn.execute(DELETE_PROFILE, (workspace,))
            self._conn.execute(DELETE_RECORDS, (workspace,))
            self._conn.commit()
            return cur.rowcount

        return self._run_write("delete_workspace", work)

    def stats(self, workspace: str) -> dict:
        def work() -> dict:
            r = self._conn.execute(
                "SELECT COUNT(*), COALESCE(SUM(verified), 0), COALESCE(SUM(healed), 0),"
                " COALESCE(SUM(filled), 0), COALESCE(SUM(not_recoverable), 0) FROM documents WHERE workspace = ?",
                (workspace,),
            ).fetchone()
            return {"documents": r[0], "verified": r[1], "healed": r[2], "filled": r[3], "not_recoverable": r[4]}

        return self._run("stats", work)

    def iter_queued(self) -> list[tuple[str, str]]:
        """(workspace, document id) of every row whose job is queued or running, oldest first."""

        def work() -> list[tuple[str, str]]:
            rows = self._conn.execute(
                "SELECT workspace, id FROM documents WHERE processing IN ('queued', 'running')"
                " ORDER BY created_at, id"
            ).fetchall()
            return [(r[0], r[1]) for r in rows]

        return self._run("iter_queued", work)

    def list_entries(self, workspace: str) -> list[Entry]:
        """Every document of the workspace with its facts, oldest first."""
        rows = self._run("list_entries", lambda: self._conn.execute(LIST_ENTRIES, (workspace,)).fetchall())
        return [e for row in rows if (e := self._entry(row))]

    def get_profile(self, workspace: str) -> dict | None:
        def work() -> dict | None:
            found = self._conn.execute(GET_PROFILE, (workspace,)).fetchone()
            return None if found is None else self._open_profile(workspace, found[0])

        return self._run("get_profile", work)

    def _write(self, operation: str, sql: str, *args) -> int:
        def work() -> int:
            cur = self._conn.execute(sql, args)
            self._conn.commit()
            return cur.rowcount

        return self._run_write(operation, work)

    def put_profile(self, workspace: str, profile: dict) -> None:
        self._write("put_profile", PUT_PROFILE, workspace, self._seal_profile(workspace, profile))

    def delete_profile(self, workspace: str) -> None:
        self._write("delete_profile", DELETE_PROFILE, workspace)

    def move_documents(self, source: str, target: str) -> int:
        """Give the finished documents of one workspace to another. One still being read stays: its job writes to it."""
        return self._write("move_documents", MOVE_DOCUMENTS, target, source)

    def list_records(self, workspace: str, kind: str) -> list[tuple[str, dict]]:
        rows = self._run("list_records", lambda: self._conn.execute(LIST_RECORDS, (workspace, kind)).fetchall())
        return self._open_records(kind, rows)

    def get_record(self, workspace: str, kind: str, record_id: str) -> dict | None:
        rows = self._run("get_record", lambda: self._conn.execute(GET_RECORD, (workspace, kind, record_id)).fetchall())
        return next((data for _, data in self._open_records(kind, rows)), None)

    def put_records(self, workspace: str, kind: str, records: list[tuple[str, dict]]) -> None:
        def work() -> None:
            self._conn.executemany(PUT_RECORD, [(workspace, kind, i, self._seal_record(kind, i, d)) for i, d in records])
            self._conn.commit()

        self._run_write("put_records", work)

    def delete_record(self, workspace: str, kind: str, record_id: str) -> bool:
        return self._write("delete_record", DELETE_RECORD, workspace, kind, record_id) > 0

    def move_records(self, source: str, target: str) -> None:
        self._write("move_records", MOVE_RECORDS, target, source)
