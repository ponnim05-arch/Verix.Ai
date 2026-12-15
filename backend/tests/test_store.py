import uuid

import pytest
from memory_backend import MemoryBackend

from app.db import StorageUnavailable, Store
from app.schema import DocumentResult, FieldRecord, FieldStatus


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
def backend():
    return MemoryBackend()


@pytest.fixture
def store(backend):
    return Store(backend)


def test_save_then_get_round_trips(store):
    r = make_result()
    store.save(r, b"png")
    assert store.get(r.id) == r
    assert store.image_bytes(r.id) == b"png"


def test_save_stores_counts_computed_from_field_statuses(store, backend):
    r = make_result()
    store.save(r, b"png")
    (row,) = backend.rows
    assert row["id"] == r.id and row["filename"] == r.filename
    assert row["result"] == r.model_dump(mode="json")
    assert (row["verified"], row["recovered"], row["needs_review"]) == (2, 0, 1)


def test_list_is_newest_first_and_summaries_match(store):
    first, second = make_result(filename="a.png"), make_result(filename="b.png")
    store.save(first, b"1")
    store.save(second, b"2")
    summaries = store.list()
    assert [s.id for s in summaries] == [second.id, first.id]
    assert summaries[0].filename == "b.png"
    assert (summaries[0].verified, summaries[0].recovered, summaries[0].needs_review) == (2, 0, 1)


def test_failed_row_insert_deletes_the_uploaded_image(backend):
    backend.fail_insert = StorageUnavailable("storage unavailable")
    with pytest.raises(StorageUnavailable):
        Store(backend).save(make_result(), b"png")
    assert backend.images == {}


def test_failed_row_insert_survives_a_failing_image_delete(backend):
    backend.fail_insert = StorageUnavailable("insert failed")
    backend.fail_delete = StorageUnavailable("delete failed")
    with pytest.raises(StorageUnavailable, match="insert failed"):
        Store(backend).save(make_result(), b"png")


def test_failed_image_upload_inserts_no_row(backend):
    backend.fail_put = StorageUnavailable("storage unavailable")
    with pytest.raises(StorageUnavailable):
        Store(backend).save(make_result(), b"png")
    assert backend.rows == []


@pytest.mark.parametrize("bad", ["../secret", "A" * 32, "0" * 31, "0" * 33, "%2e%2e%2fx", "", "0" * 32 + "\n"])
def test_unsafe_ids_never_reach_the_backend(store, backend, bad):
    assert store.image_bytes(bad) is None
    assert store.get(bad) is None
    assert backend.calls == []


def test_get_unknown_valid_id_is_none(store):
    assert store.get("0" * 32) is None
    assert store.image_bytes("0" * 32) is None


def test_image_missing_but_row_present(store, backend):
    r = make_result()
    store.save(r, b"png")
    del backend.images[r.id]
    assert store.get(r.id) == r
    assert store.image_bytes(r.id) is None
