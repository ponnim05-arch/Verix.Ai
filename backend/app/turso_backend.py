"""Encrypted storage in a hosted Turso (libSQL) database, so documents survive a restart of this server.

Same table, same AES-256-GCM encryption and same SQL as `sqlite_backend`; only the transport differs: each call is
one HTTP request to Turso's SQL-over-HTTP API (`POST /v2/pipeline`). Turso only ever sees ciphertext, ids, the
workspace hash, counts and the job state. The token is sent as a Bearer header and is never logged or put in a
message; errors are fixed strings.

There is no transaction across requests, so `mutate_result` is optimistic: it writes only if the row still holds
the value it read (the stored result is compared as a whole), and otherwise reads and changes again.
"""

import base64
import json
import logging
from collections.abc import Callable, Sequence
from contextlib import contextmanager

import httpx

from app.business import Entry
from app.crypto import DecryptionError, Vault
from app.db import StorageUnavailable
from app.sqlite_backend import (
    _SCHEMA, _UPDATE, ADD_FACTS, DELETE_PROFILE, DELETE_RECORD, DELETE_RECORDS, DOCUMENT_RECORDS, GET_PROFILE, GET_RECORD,
    INSERT_DOCUMENT, LIST_ENTRIES,
    LIST_RECORDS, MOVE_DOCUMENTS, MOVE_RECORDS, PUT_PROFILE, PUT_RECORD, Sealed,
)

log = logging.getLogger("verix.storage")
_TRIES = 5  # how often a change is recomputed when another writer got in first


def _arg(value) -> dict:
    if value is None:
        return {"type": "null"}
    if isinstance(value, (bytes, bytearray)):
        return {"type": "blob", "base64": base64.b64encode(bytes(value)).decode()}
    if isinstance(value, int):
        return {"type": "integer", "value": str(value)}
    return {"type": "text", "value": str(value)}


def _val(cell: dict):
    kind = cell["type"]
    if kind == "null":
        return None
    if kind == "integer":
        return int(cell["value"])
    if kind == "blob":
        data = cell["base64"]
        return base64.b64decode(data + "=" * (-len(data) % 4))
    return cell["value"]


class _SqlError(Exception):
    """Turso answered a statement with an error (its text is never kept: it can name the table or the host)."""


class TursoBackend(Sealed):
    def __init__(self, url: str, token: str, vault: Vault, transport: httpx.BaseTransport | None = None):
        self.vault = vault
        self._client = httpx.Client(
            base_url=url.rstrip("/"),
            headers={"Authorization": f"Bearer {token}"},
            timeout=httpx.Timeout(30.0),
            transport=transport or httpx.HTTPTransport(retries=2),
            follow_redirects=False,
        )
        self._send("open", [(sql.strip(), ()) for sql in _SCHEMA.split(";") if sql.strip()])
        if not self._has_facts():
            try:
                self._send("add_facts", [(ADD_FACTS, ())])
            except StorageUnavailable:  # another process starting at the same moment may have added it first
                if not self._has_facts():
                    raise

    def _has_facts(self) -> bool:
        rows = self._one("columns", "SELECT name FROM pragma_table_info('documents')")["rows"]
        return any(_val(r[0]) == "facts" for r in rows)

    def close(self) -> None:
        self._client.close()

    def _send(self, operation: str, statements: Sequence[tuple[str, tuple]]) -> list[dict]:
        """Run the statements in order in one request; one result dict per statement."""
        body = {
            "requests": [
                {"type": "execute", "stmt": {"sql": sql, "args": [_arg(a) for a in args]}} for sql, args in statements
            ]
            + [{"type": "close"}]
        }
        try:
            response = self._client.post("/v2/pipeline", json=body)
            response.raise_for_status()
            results = response.json()["results"][: len(statements)]
            if len(results) != len(statements) or any(r["type"] != "ok" for r in results):
                raise _SqlError
            return [r["response"]["result"] for r in results]
        except (httpx.HTTPError, _SqlError, ValueError, KeyError, TypeError) as exc:
            log.error("storage operation %s failed: %s", operation, type(exc).__name__)
            raise StorageUnavailable(f"Storage request failed: {operation}") from None

    @contextmanager
    def _guard(self, operation: str):
        try:
            yield
        except DecryptionError as exc:
            log.error("storage operation %s failed: %s", operation, type(exc).__name__)
            raise StorageUnavailable(f"Storage request failed: {operation}") from None

    def _one(self, operation: str, sql: str, *args) -> dict:
        return self._send(operation, [(sql, args)])[0]

    def insert_document(self, workspace: str, row: dict) -> None:
        self.insert_documents(workspace, [row])

    def insert_documents(self, workspace: str, rows: list[dict]) -> None:
        self._send_all("insert_document", [(INSERT_DOCUMENT, self._document_values(workspace, row)) for row in rows])

    def _send_all(self, operation: str, statements: list[tuple[str, tuple]]) -> None:
        for i in range(0, len(statements), 50):  # one HTTP request for up to 50 rows
            self._send(operation, statements[i : i + 50])

    def get_document(self, workspace: str, doc_id: str) -> dict | None:
        rows = self._one(
            "get_document", "SELECT result FROM documents WHERE workspace = ? AND id = ?", workspace, doc_id
        )["rows"]
        if not rows:
            return None
        with self._guard("get_document"):
            return json.loads(self._dec("result", doc_id, _val(rows[0][0])))

    def get_image(self, workspace: str, doc_id: str) -> bytes | None:
        rows = self._one(
            "get_image", "SELECT image FROM documents WHERE workspace = ? AND id = ?", workspace, doc_id
        )["rows"]
        if not rows:
            return None
        with self._guard("get_image"):
            return self._dec("image", doc_id, _val(rows[0][0]))

    def list_documents(self, workspace: str) -> list[dict]:
        rows = self._one(
            "list_documents",
            "SELECT id, filename, created_at, verified, healed, filled, not_recoverable, processing FROM documents"
            " WHERE workspace = ? ORDER BY created_at DESC, id DESC",
            workspace,
        )["rows"]
        listed = []
        for cells in rows:
            r = [_val(c) for c in cells]
            try:
                filename = self._dec("filename", r[0], r[1]).decode()
            except (DecryptionError, UnicodeDecodeError) as exc:
                # One damaged row must not lock the whole library; log the class only, never the row.
                log.error("skipping an unreadable document row: %s", type(exc).__name__)
                continue
            listed.append(dict(zip(
                ("id", "filename", "created_at", "verified", "healed", "filled", "not_recoverable", "processing"),
                (r[0], filename, *r[2:]),
            )))
        return listed

    def update_result(
        self, workspace: str, doc_id: str, result: dict,
        verified: int, healed: int, filled: int, not_recoverable: int, processing: str,
    ) -> bool:
        done = self._one(
            "update_result", _UPDATE,
            self._enc("result", doc_id, json.dumps(result).encode()), self._enc_facts(doc_id, result),
            int(verified), int(healed), int(filled), int(not_recoverable), processing, workspace, doc_id,
        )
        return done["affected_row_count"] > 0

    def mutate_result(
        self, workspace: str, doc_id: str, change: Callable[[dict], tuple[dict, int, int, int, int, str]]
    ) -> bool:
        """Read, change and write one row; if another writer changed it meanwhile, read and change again.

        `change` can therefore run more than once. The write only matches the exact stored value that was read.
        """
        for _ in range(_TRIES):
            rows = self._one(
                "mutate_result", "SELECT result FROM documents WHERE workspace = ? AND id = ?", workspace, doc_id
            )["rows"]
            if not rows:
                return False
            old = _val(rows[0][0])
            with self._guard("mutate_result"):
                result, verified, healed, filled, not_recoverable, processing = change(
                    json.loads(self._dec("result", doc_id, old))
                )
                new, new_facts = self._enc("result", doc_id, json.dumps(result).encode()), self._enc_facts(doc_id, result)
            done = self._one(
                "mutate_result", _UPDATE + " AND result = ?",
                new, new_facts, int(verified), int(healed), int(filled), int(not_recoverable), processing, workspace, doc_id, old,
            )
            if done["affected_row_count"] == 1:
                return True
        raise StorageUnavailable("Storage request failed: mutate_result")

    def delete_document(self, workspace: str, doc_id: str) -> bool:
        done = self._send("delete_document", [
            ("DELETE FROM documents WHERE workspace = ? AND id = ?", (workspace, doc_id)),
            *((DELETE_RECORD, (workspace, kind, doc_id)) for kind in DOCUMENT_RECORDS),
        ])
        return done[0]["affected_row_count"] > 0

    def delete_workspace(self, workspace: str) -> int:
        done = self._send("delete_workspace", [
            ("DELETE FROM documents WHERE workspace = ?", (workspace,)), (DELETE_PROFILE, (workspace,)),
            (DELETE_RECORDS, (workspace,)),
        ])
        return done[0]["affected_row_count"]

    def stats(self, workspace: str) -> dict:
        r = [
            _val(c)
            for c in self._one(
                "stats",
                "SELECT COUNT(*), COALESCE(SUM(verified), 0), COALESCE(SUM(healed), 0),"
                " COALESCE(SUM(filled), 0), COALESCE(SUM(not_recoverable), 0) FROM documents WHERE workspace = ?",
                workspace,
            )["rows"][0]
        ]
        return {"documents": r[0], "verified": r[1], "healed": r[2], "filled": r[3], "not_recoverable": r[4]}

    def iter_queued(self) -> list[tuple[str, str]]:
        """(workspace, document id) of every row whose job is queued or running, oldest first."""
        rows = self._one(
            "iter_queued",
            "SELECT workspace, id FROM documents WHERE processing IN ('queued', 'running') ORDER BY created_at, id",
        )["rows"]
        return [(_val(r[0]), _val(r[1])) for r in rows]

    def list_entries(self, workspace: str) -> list[Entry]:
        rows = self._one("list_entries", LIST_ENTRIES, workspace)["rows"]
        return [e for cells in rows if (e := self._entry(tuple(_val(c) for c in cells)))]

    def get_profile(self, workspace: str) -> dict | None:
        rows = self._one("get_profile", GET_PROFILE, workspace)["rows"]
        if not rows:
            return None
        with self._guard("get_profile"):
            return self._open_profile(workspace, _val(rows[0][0]))

    def put_profile(self, workspace: str, profile: dict) -> None:
        self._one("put_profile", PUT_PROFILE, workspace, self._seal_profile(workspace, profile))

    def delete_profile(self, workspace: str) -> None:
        self._one("delete_profile", DELETE_PROFILE, workspace)

    def move_documents(self, source: str, target: str) -> int:
        return self._one("move_documents", MOVE_DOCUMENTS, target, source)["affected_row_count"]

    def list_records(self, workspace: str, kind: str) -> list[tuple[str, dict]]:
        rows = self._one("list_records", LIST_RECORDS, workspace, kind)["rows"]
        return self._open_records(kind, [(_val(r[0]), _val(r[1])) for r in rows])

    def get_record(self, workspace: str, kind: str, record_id: str) -> dict | None:
        rows = self._one("get_record", GET_RECORD, workspace, kind, record_id)["rows"]
        return next((data for _, data in self._open_records(kind, [(_val(r[0]), _val(r[1])) for r in rows])), None)

    def put_records(self, workspace: str, kind: str, records: list[tuple[str, dict]]) -> None:
        self._send_all("put_records", [(PUT_RECORD, (workspace, kind, i, self._seal_record(kind, i, d))) for i, d in records])

    def delete_record(self, workspace: str, kind: str, record_id: str) -> bool:
        return self._one("delete_record", DELETE_RECORD, workspace, kind, record_id)["affected_row_count"] > 0

    def move_records(self, source: str, target: str) -> None:
        self._one("move_records", MOVE_RECORDS, target, source)
