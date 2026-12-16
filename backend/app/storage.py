"""Builds the real store: encrypted SQLite in the data directory."""

from collections.abc import Mapping
from pathlib import Path

from app.crypto import load_vault
from app.db import Store
from app.sqlite_backend import SqliteBackend


def make_store(env: Mapping[str, str], data_dir: Path) -> Store:
    data_dir = Path(data_dir)
    configured = env.get("VERIX_DB_PATH", "").strip()
    path = Path(configured) if configured else data_dir / "verix.sqlite3"
    path.parent.mkdir(parents=True, exist_ok=True)
    return Store(SqliteBackend(path, load_vault(env, data_dir)))
