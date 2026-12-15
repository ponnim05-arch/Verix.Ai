"""Every test gets an isolated encrypted SQLite store in its own temp dir, with a random key."""

import os

import pytest

from app.crypto import Vault
from app.db import Store
from app.sqlite_backend import SqliteBackend


@pytest.fixture(autouse=True)
def sqlite_backend(monkeypatch, tmp_path):
    backend = SqliteBackend(tmp_path / "test-store.sqlite3", Vault(os.urandom(32)))
    monkeypatch.setattr("app.main.make_store", lambda env, data_dir: Store(backend))
    yield backend
    backend.close()
