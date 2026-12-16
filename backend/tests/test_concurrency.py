"""A document's read-modify-write must be atomic, so concurrent writers never overwrite each other."""

import os
import threading
import uuid

import pytest

from app.crypto import Vault
from app.db import Store
from app.schema import DocumentResult, FieldRecord, FieldStatus
from app.sqlite_backend import SqliteBackend

WS = "a" * 64
NAMES = ("subtotal", "tax", "total")


def make_result() -> DocumentResult:
    return DocumentResult(
        id=uuid.uuid4().hex,
        filename="inv.png",
        fields=[
            FieldRecord(field=name, original_value="1.00", final_value=None,
                        status=FieldStatus.NOT_RECOVERABLE, reason="Awaiting healing")
            for name in NAMES
        ],
        rule_results=[],
    )


@pytest.fixture
def store(tmp_path):
    return Store(SqliteBackend(tmp_path / "s.sqlite3", Vault(os.urandom(32))))


def mark(result: DocumentResult, name: str) -> DocumentResult:
    next(f for f in result.fields if f.field == name).reason = f"Marked {name}"
    return result


def marked(store: Store, doc_id: str) -> int:
    return sum(f.reason.startswith("Marked") for f in store.get(WS, doc_id).fields)


def test_mutate_returns_the_stored_change_and_keeps_counts(store):
    result = make_result()
    store.save(WS, result, b"png")
    changed = store.mutate(WS, result.id, lambda r: mark(r, "tax"))
    assert changed is not None
    assert store.get(WS, result.id).fields[1].reason == "Marked tax"
    assert store.list(WS)[0].not_recoverable == 3


def test_mutate_on_a_missing_or_foreign_document_is_none_and_does_not_call_fn(store):
    result = make_result()
    store.save(WS, result, b"png")
    called = []
    assert store.mutate(WS, "f" * 32, lambda r: called.append(r) or r) is None
    assert store.mutate("b" * 64, result.id, lambda r: called.append(r) or r) is None
    assert store.mutate(WS, "not-an-id", lambda r: called.append(r) or r) is None
    assert called == []


def test_an_exception_in_fn_leaves_the_row_untouched(store):
    result = make_result()
    store.save(WS, result, b"png")

    def fail(r: DocumentResult) -> DocumentResult:
        mark(r, "tax")
        raise RuntimeError("no")

    with pytest.raises(RuntimeError):
        store.mutate(WS, result.id, fail)
    assert marked(store, result.id) == 0


def test_concurrent_mutations_of_one_document_are_all_kept(store):
    result = make_result()
    store.save(WS, result, b"png")
    for _ in range(60):
        store.mutate(WS, result.id, _clear)
        barrier = threading.Barrier(3)

        def go(name: str) -> None:
            barrier.wait()
            store.mutate(WS, result.id, lambda r: mark(r, name))

        threads = [threading.Thread(target=go, args=(n,)) for n in NAMES]
        [t.start() for t in threads]
        [t.join() for t in threads]
        assert marked(store, result.id) == 3


def _clear(result: DocumentResult) -> DocumentResult:
    for f in result.fields:
        f.reason = "Awaiting healing"
    return result
