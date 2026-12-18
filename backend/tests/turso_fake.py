"""A stand-in for a Turso database: answers POST /v2/pipeline by running the SQL on in-memory SQLite.

Only what TursoBackend sends is supported (`execute` and `close`, no baton). Values use the Hrana JSON encoding:
integer values are strings, blobs are base64.
"""

import base64
import json
import sqlite3
import threading

import httpx


def _decode(arg: dict):
    kind = arg["type"]
    if kind == "null":
        return None
    if kind == "integer":
        return int(arg["value"])
    if kind == "float":
        return float(arg["value"])
    if kind == "blob":
        return base64.b64decode(arg["base64"] + "=" * (-len(arg["base64"]) % 4))
    return arg["value"]


def _encode(value) -> dict:
    if value is None:
        return {"type": "null"}
    if isinstance(value, int):
        return {"type": "integer", "value": str(value)}
    if isinstance(value, float):
        return {"type": "float", "value": value}
    if isinstance(value, bytes):
        return {"type": "blob", "base64": base64.b64encode(value).decode().rstrip("=")}
    return {"type": "text", "value": value}


class FakeTurso:
    def __init__(self, token: str = "test-token"):
        self.token = token
        self.db = sqlite3.connect(":memory:", check_same_thread=False, isolation_level=None)
        self.lock = threading.Lock()
        self.seen: list[dict] = []  # every request body, so tests can look at what went over the wire
        self.before_execute = None  # optional hook(sql) run before each statement (to simulate a racing writer)
        self.fail_with: int | None = None  # answer every request with this HTTP status
        self.transport = httpx.MockTransport(self._handle)

    def _handle(self, request: httpx.Request) -> httpx.Response:
        if self.fail_with:
            return httpx.Response(self.fail_with, text="boom https://secret-db.turso.io token")
        if request.headers.get("authorization") != f"Bearer {self.token}":
            return httpx.Response(401, json={"error": "unauthorized"})
        assert request.method == "POST" and request.url.path == "/v2/pipeline"
        body = json.loads(request.content)
        self.seen.append(body)
        results = []
        for item in body["requests"]:
            if item["type"] == "close":
                results.append({"type": "ok", "response": {"type": "close"}})
                continue
            stmt = item["stmt"]
            if self.before_execute:
                self.before_execute(stmt["sql"])
            args = [_decode(a) for a in stmt.get("args", [])]
            try:
                with self.lock:
                    cur = self.db.execute(stmt["sql"], args)
                    rows = cur.fetchall()
                    affected = cur.rowcount if cur.rowcount >= 0 else 0
                    cols = [{"name": d[0]} for d in (cur.description or [])]
            except sqlite3.Error as exc:
                results.append({"type": "error", "error": {"message": str(exc), "code": "SQLITE_ERROR"}})
                break
            results.append({
                "type": "ok",
                "response": {"type": "execute", "result": {
                    "cols": cols, "rows": [[_encode(v) for v in row] for row in rows],
                    "affected_row_count": affected, "last_insert_rowid": None,
                }},
            })
        return httpx.Response(200, json={"baton": None, "base_url": None, "results": results})
