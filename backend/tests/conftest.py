"""Every test gets an in-memory store, so the suite never reaches the real Supabase project."""

import pytest
from memory_backend import MemoryBackend

from app.db import Store


@pytest.fixture(autouse=True)
def memory_backend(monkeypatch):
    backend = MemoryBackend()
    monkeypatch.setattr("app.main.make_store", lambda env: Store(backend))
    return backend
