"""I1: a document's read-modify-write must be atomic, so concurrent reviews never overwrite each other."""

import os
import threading
import uuid

import pytest
from fastapi.testclient import TestClient

from app.crypto import Vault
from app.db import Store
from app.main import create_app
from app.recovery import NullVisionProvider
from app.review import ReviewRejected
from app.schema import DocumentResult, FieldRecord, FieldStatus, Review
from app.sqlite_backend import SqliteBackend

WS = "a" * 64
VALUES = {"subtotal": "Rs. 21,186.00", "tax": "Rs. 3,814.00", "total": "Rs. 26,000.00"}


def make_result() -> DocumentResult:
    return DocumentResult(
        id=uuid.uuid4().hex,
        filename="inv.png",
        fields=[
            FieldRecord(field=name, original_value=value, final_value=None, status=FieldStatus.NEEDS_REVIEW)
            for name, value in VALUES.items()
        ],
        rule_results=[],
    )


@pytest.fixture
def store(tmp_path):
    return Store(SqliteBackend(tmp_path / "s.sqlite3", Vault(os.urandom(32))))


def set_review(result: DocumentResult, name: str) -> DocumentResult:
    next(f for f in result.fields if f.field == name).review = Review(
        decision="confirmed", value=VALUES[name], note=None, at="2026-01-01T00:00:00Z"
    )
    return result


def test_mutate_returns_the_stored_change_and_keeps_counts(store):
    result = make_result()
    store.save(WS, result, b"png")
    changed = store.mutate(WS, result.id, lambda r: set_review(r, "tax"))
    assert changed is not None
    assert store.get(WS, result.id).fields[1].review.value == VALUES["tax"]
    assert store.list(WS)[0].needs_review == 3  # a review never changes the counts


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
        set_review(r, "tax")
        raise ReviewRejected(409, "no")

    with pytest.raises(ReviewRejected):
        store.mutate(WS, result.id, fail)
    assert all(f.review is None for f in store.get(WS, result.id).fields)


def test_concurrent_mutations_of_one_document_are_all_kept(store):
    result = make_result()
    store.save(WS, result, b"png")
    for _ in range(60):
        store.mutate(WS, result.id, lambda r: _clear(r))
        barrier = threading.Barrier(3)

        def go(name: str) -> None:
            barrier.wait()
            store.mutate(WS, result.id, lambda r: set_review(r, name))

        threads = [threading.Thread(target=go, args=(n,)) for n in VALUES]
        [t.start() for t in threads]
        [t.join() for t in threads]
        assert sum(f.review is not None for f in store.get(WS, result.id).fields) == 3


def _clear(result: DocumentResult) -> DocumentResult:
    for f in result.fields:
        f.review = None
    return result


def test_concurrent_review_puts_over_http_never_lose_a_review(tmp_path):
    client = TestClient(create_app(data_dir=tmp_path / "data", vision=NullVisionProvider()))
    doc = client.post("/api/samples/wrong_total").json()
    needs = [f for f in doc["fields"] if f["status"] == "needs_review" and f["original_value"]]
    assert len(needs) >= 2
    for _ in range(25):
        for f in needs:
            client.delete(f"/api/documents/{doc['id']}/fields/{f['field']}/review")
        barrier = threading.Barrier(len(needs))

        def go(f: dict) -> None:
            barrier.wait()
            r = client.put(
                f"/api/documents/{doc['id']}/fields/{f['field']}/review",
                json={"decision": "confirmed", "value": f["original_value"]},
            )
            assert r.status_code == 200

        threads = [threading.Thread(target=go, args=(f,)) for f in needs]
        [t.start() for t in threads]
        [t.join() for t in threads]
        stored = client.get(f"/api/documents/{doc['id']}").json()
        assert sum(1 for f in stored["fields"] if f["review"]) == len(needs)
