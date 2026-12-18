"""Builds the real store: encrypted documents in a local SQLite file, or in Turso when configured."""

import re
from collections.abc import Mapping
from pathlib import Path

import httpx

from app.crypto import load_vault
from app.db import Store
from app.sqlite_backend import SqliteBackend
from app.turso_backend import TursoBackend

# Only a Turso database host is accepted, so the setting cannot point the server at anything else.
_TURSO_HOST = re.compile(r"https://[a-z0-9][a-z0-9-]*(\.[a-z0-9][a-z0-9-]*)*\.turso\.io/?")
TURSO_TRANSPORT: httpx.BaseTransport | None = None  # tests put a fake here


def make_store(env: Mapping[str, str], data_dir: Path) -> Store:
    data_dir = Path(data_dir)
    url = env.get("VERIX_TURSO_URL", "").strip()
    token = env.get("VERIX_TURSO_TOKEN", "").strip()
    if env.get("VERIX_STORAGE", "").strip().lower() == "turso" and not (url and token):
        raise RuntimeError("VERIX_STORAGE=turso needs VERIX_TURSO_URL and VERIX_TURSO_TOKEN.")
    if url:
        url = re.sub(r"^libsql://", "https://", url.lower())
        if not _TURSO_HOST.fullmatch(url):
            raise RuntimeError("VERIX_TURSO_URL must be the https (or libsql) address of a *.turso.io database.")
        if not token:
            raise RuntimeError("VERIX_TURSO_URL is set but VERIX_TURSO_TOKEN is not.")
        return Store(TursoBackend(url, token, load_vault(env, data_dir), transport=TURSO_TRANSPORT))
    configured = env.get("VERIX_DB_PATH", "").strip()
    path = Path(configured) if configured else data_dir / "verix.sqlite3"
    path.parent.mkdir(parents=True, exist_ok=True)
    return Store(SqliteBackend(path, load_vault(env, data_dir)))
