import os
import uuid

import pytest

from app.crypto import Vault
from app.db import Store
from app.derived import ensure_derived
from app.schema import Attempt, DocumentResult, FieldRecord, FieldStatus
from app.sqlite_backend import SqliteBackend

WS_A, WS_B = "a" * 64, "b" * 64


def make_result(doc_id=None, filename="inv.png") -> DocumentResult:
    return DocumentResult(
        id=doc_id or uuid.uuid4().hex,
        filename=filename,
        fields=[
            FieldRecord(field="total", original_value="10.00", final_value="10.00",
                        status=FieldStatus.VERIFIED, verification="total matches"),
            FieldRecord(field="date", original_value="01/01/2025", final_value="2025-01-01",
                        status=FieldStatus.VERIFIED, verification="valid date"),
            FieldRecord(field="tax", original_value=None, final_value=None,
                        status=FieldStatus.NEEDS_REVIEW),
        ],
        rule_results=[],
    )


@pytest.fixture
def store(tmp_path):
    return Store(SqliteBackend(tmp_path / "s.sqlite3", Vault(os.urandom(32))))


def test_save_then_get_round_trips(store):
    r = make_result()
    store.save(WS_A, r, b"png")
    assert store.get(WS_A, r.id) == ensure_derived(r)
    assert store.image_bytes(WS_A, r.id) == b"png"


def test_counts_are_computed_from_field_statuses(store):
    store.save(WS_A, make_result(), b"png")
    assert store.stats(WS_A) == {"documents": 1, "verified": 2, "recovered": 0, "needs_review": 1}


def test_list_is_newest_first_and_summaries_match(store):
    first, second = make_result(filename="a.png"), make_result(filename="b.png")
    store.save(WS_A, first, b"1")
    store.save(WS_A, second, b"2")
    summaries = store.list(WS_A)
    assert {s.id for s in summaries} == {first.id, second.id}
    by_id = {s.id: s for s in summaries}
    assert by_id[second.id].filename == "b.png" and by_id[second.id].created_at
    assert (by_id[first.id].verified, by_id[first.id].recovered, by_id[first.id].needs_review) == (2, 0, 1)
    keys = [(s.created_at, s.id) for s in summaries]
    assert keys == sorted(keys, reverse=True)


def test_update_recomputes_counts(store):
    r = make_result()
    store.save(WS_A, r, b"png")
    r.fields[2] = FieldRecord(field="tax", original_value="1", final_value="1",
                              status=FieldStatus.RECOVERED_VERIFIED, verification="x",
                              recovery_history=[Attempt(attempt=1, method="vision_model", result="1", confidence=None)])
    assert store.update(WS_A, r) is True
    assert store.get(WS_A, r.id) == ensure_derived(r)
    assert store.stats(WS_A) == {"documents": 1, "verified": 2, "recovered": 1, "needs_review": 0}


def test_update_unknown_or_foreign_document_is_false(store):
    r = make_result()
    assert store.update(WS_A, r) is False
    store.save(WS_A, r, b"png")
    assert store.update(WS_B, r) is False


def test_workspace_b_cannot_see_workspace_a(store):
    r = make_result()
    store.save(WS_A, r, b"png")
    assert store.get(WS_B, r.id) is None
    assert store.image_bytes(WS_B, r.id) is None
    assert store.list(WS_B) == []
    assert store.delete(WS_B, r.id) is False
    assert store.get(WS_A, r.id) == ensure_derived(r)


def test_delete_removes_only_that_document(store):
    a, b = make_result(), make_result()
    store.save(WS_A, a, b"1")
    store.save(WS_A, b, b"2")
    assert store.delete(WS_A, a.id) is True
    assert store.get(WS_A, a.id) is None and store.get(WS_A, b.id) == ensure_derived(b)
    assert store.delete(WS_A, a.id) is False


def test_delete_all_only_deletes_own(store):
    store.save(WS_A, make_result(), b"1")
    store.save(WS_A, make_result(), b"2")
    store.save(WS_B, make_result(), b"3")
    assert store.delete_all(WS_A) == 2
    assert store.list(WS_A) == [] and len(store.list(WS_B)) == 1
    assert store.delete_all(WS_A) == 0


@pytest.mark.parametrize("bad", ["../secret", "A" * 32, "0" * 31, "0" * 33, "%2e%2e%2fx", "", "0" * 32 + "\n"])
def test_unsafe_ids_never_reach_the_backend(store, bad):
    def boom(*args, **kwargs):
        raise AssertionError("reached the backend")

    for name in ("get_document", "get_image", "delete_document", "update_result"):
        setattr(store.backend, name, boom)
    assert store.image_bytes(WS_A, bad) is None
    assert store.get(WS_A, bad) is None
    assert store.delete(WS_A, bad) is False
    unsafe = make_result()
    unsafe.id = bad
    assert store.update(WS_A, unsafe) is False


def test_get_unknown_valid_id_is_none(store):
    assert store.get(WS_A, "0" * 32) is None
    assert store.image_bytes(WS_A, "0" * 32) is None


# ----------------------------------------------------------------------------- derived fields on read
OLD_ROW = {  # exactly what the previous schema stored: no confidence, suggestion, state, validations, summary, outcome
    "id": "c" * 32, "filename": "old.png",
    "fields": [
        {"field": "total", "original_value": "Rs. 118.00", "final_value": "Rs. 118.00", "status": "verified",
         "source": {"page": 1, "bbox": [1, 2, 3, 4]}, "recovery_history": [],
         "verification": "ok", "reviewed_by": None, "review": None},
        {"field": "tax", "original_value": None, "final_value": None, "status": "needs_review",
         "source": None, "recovery_history": [], "verification": None, "reviewed_by": None,
         "review": {"decision": "confirmed", "value": "x", "note": None, "at": "2025-01-01T00:00:00Z"}},
    ],
    "rule_results": [], "warnings": [], "events": [],
}


def insert_old(backend, doc_id=OLD_ROW["id"]):
    row = {**OLD_ROW, "id": doc_id}
    backend.insert_document(WS_A, {"id": doc_id, "filename": "old.png", "result": row, "image": b"p",
                                   "verified": 1, "recovered": 0, "needs_review": 1})
    return row


def test_old_format_result_loads_and_gets_derived_fields(store):
    insert_old(store.backend)
    got = store.get(WS_A, OLD_ROW["id"])
    assert [f.state for f in got.fields] == ["verified", "human_reviewed"]
    assert got.summary.fields == 2 and got.summary.verified == 1 and got.summary.human_reviewed == 1
    assert got.outcome == "needs_review"
    assert [v.rule for v in got.validations] == [
        "totals", "gst_rate", "date", "gstin", "required", "invoice_number"]
    assert got.recovery_events == [] and got.recovery_runs == 0
    assert all(f.confidence is None and f.suggestion is None for f in got.fields)


def test_get_never_writes(store):
    row = insert_old(store.backend)
    calls = []
    for name in ("update_result", "mutate_result", "insert_document"):
        setattr(store.backend, name, lambda *a, _n=name, **k: calls.append(_n))
    before = store.backend.get_document(WS_A, row["id"])
    store.get(WS_A, row["id"])
    store.get(WS_A, row["id"])
    assert calls == []
    assert store.backend.get_document(WS_A, row["id"]) == before  # stored JSON still the old shape
    assert "summary" not in before


def test_get_equals_ensure_derived_of_what_was_saved(store):
    r = make_result()
    store.save(WS_A, r, b"png")
    assert store.get(WS_A, r.id) == ensure_derived(r)


def test_mutate_stores_and_returns_derived_values(store):
    row = insert_old(store.backend)
    out = store.mutate(WS_A, row["id"], lambda r: r)
    assert out.summary is not None and out.fields[0].state == "verified"
    assert "summary" in store.backend.get_document(WS_A, row["id"])
