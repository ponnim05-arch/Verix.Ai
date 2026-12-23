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
                        status=FieldStatus.VERIFIED, method="ocr", checks_passed=["total matches"]),
            FieldRecord(field="date", original_value="01/01/2025", final_value="2025-01-01",
                        status=FieldStatus.VERIFIED, method="ocr", checks_passed=["valid date"]),
            FieldRecord(field="tax", original_value=None, final_value=None,
                        status=FieldStatus.NOT_RECOVERABLE, reason="Not found on the document"),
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
    assert store.stats(WS_A) == {"documents": 1, "verified": 2, "healed": 0, "filled": 0, "not_recoverable": 1}


def test_list_is_newest_first_and_summaries_match(store):
    first, second = make_result(filename="a.png"), make_result(filename="b.png")
    store.save(WS_A, first, b"1")
    store.save(WS_A, second, b"2")
    summaries = store.list(WS_A)
    assert {s.id for s in summaries} == {first.id, second.id}
    by_id = {s.id: s for s in summaries}
    assert by_id[second.id].filename == "b.png" and by_id[second.id].created_at
    assert (
        by_id[first.id].verified, by_id[first.id].healed, by_id[first.id].filled, by_id[first.id].not_recoverable,
        by_id[first.id].processing,
    ) == (2, 0, 0, 1, "done")
    keys = [(s.created_at, s.id) for s in summaries]
    assert keys == sorted(keys, reverse=True)


def test_update_recomputes_counts(store):
    r = make_result()
    store.save(WS_A, r, b"png")
    r.fields[2] = FieldRecord(field="tax", original_value="1", final_value="1",
                              status=FieldStatus.HEALED, method="vision_model",
                              recovery_history=[Attempt(attempt=1, method="vision_model", result="1", confidence=None)])
    assert store.update(WS_A, r) is True
    assert store.get(WS_A, r.id) == ensure_derived(r)
    assert store.stats(WS_A) == {"documents": 1, "verified": 2, "healed": 1, "filled": 0, "not_recoverable": 0}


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
def old_row(doc_id="c" * 32):
    """Exactly what the previous schema stored: verification note, review, suggestion, state, old summary."""
    return {
        "id": doc_id, "filename": "old.png",
        "fields": [
            {"field": "total", "original_value": "Rs. 118.00", "final_value": "Rs. 118.00", "status": "verified",
             "source": {"page": 1, "bbox": [1, 2, 3, 4]}, "recovery_history": [], "state": "verified",
             "verification": "ok", "reviewed_by": None, "review": None},
            {"field": "tax", "original_value": "3,B14", "final_value": "3,814", "status": "recovered_verified",
             "source": None, "state": "recovered", "verification": "totals ok", "reviewed_by": None, "review": None,
             "recovery_history": [
                 {"attempt": 1, "method": "ocr", "result": "3,B14", "confidence": 0.4},
                 {"attempt": 2, "method": "enhance_reocr", "result": "3,814", "confidence": 0.9}]},
            {"field": "date", "original_value": None, "final_value": None, "status": "needs_review",
             "source": None, "recovery_history": [], "verification": None, "reviewed_by": None, "state": "human_reviewed",
             "review": {"decision": "confirmed", "value": "x", "note": None, "at": "2025-01-01T00:00:00Z"},
             "suggestion": {"value": "01/01/2025", "method": "reread", "validation": "passed", "basis": "b",
                            "at": "2025-01-01T00:00:00Z"}},
        ],
        "rule_results": [], "warnings": [],
        "events": [{"at": "2025-01-01T00:00:00Z", "kind": "ocr", "field": "total", "message": "Read total: Rs. 118.00"},
                   {"at": "2025-01-01T00:00:00Z", "kind": "review", "field": "date", "message": "Review confirmed"}],
        "recovery_runs": 2,
        "outcome": "needs_review",
        "summary": {"fields": 3, "verified": 1, "recovered": 1, "pending_verification": 0, "needs_review": 0,
                    "human_reviewed": 1, "rejected": 0, "not_processed": 0, "validations_failed": 0,
                    "recovery_attempts": 1},
        "recovery_events": [
            {"id": "r0-date-1", "run": 0, "at": "2025-01-01T00:00:00Z", "field": "date", "attempt": 1,
             "original_value": None, "detected_error": "e", "error_category": "missing_value", "diagnosis": "d",
             "method": "alt_ocr", "recovered_value": None, "confidence_before": None, "confidence_after": None,
             "validation_result": "not_checked", "outcome": "human_review_required"},
            {"id": "r0-date-2", "run": 0, "at": "2025-01-01T00:00:00Z", "field": "date", "attempt": 2,
             "original_value": None, "detected_error": "e", "error_category": "missing_value", "diagnosis": "d",
             "method": "format_correction", "recovered_value": "01/01/2025", "confidence_before": None,
             "confidence_after": None, "validation_result": "passed", "outcome": "awaiting_verification"}],
    }


def insert_old(backend, doc_id="c" * 32):
    row = old_row(doc_id)
    backend.insert_document(WS_A, {"id": doc_id, "filename": "old.png", "result": row, "image": b"p",
                                   "verified": 1, "healed": 1, "filled": 0, "not_recoverable": 1})
    return row


def test_legacy_result_loads_with_the_new_statuses(store):
    insert_old(store.backend)
    got = store.get(WS_A, "c" * 32)
    by = {f.field: f for f in got.fields}
    assert by["total"].status == FieldStatus.VERIFIED and by["total"].method == "ocr"
    assert by["total"].checks_passed == ["ok"]
    assert by["tax"].status == FieldStatus.HEALED and by["tax"].final_value == "3,814"
    assert by["tax"].method == "enhance_reocr" and len(by["tax"].recovery_history) == 2
    assert by["date"].status == FieldStatus.NOT_RECOVERABLE and by["date"].final_value is None
    assert by["date"].reason == "Re-queued for automatic healing"
    assert not any(hasattr(f, n) for f in got.fields for n in ("review", "suggestion", "state", "reviewed_by"))


def test_legacy_needs_review_requeues_the_document(store):
    insert_old(store.backend)
    got = store.get(WS_A, "c" * 32)
    assert got.processing == "queued" and got.outcome == "processing"
    assert (got.summary.verified, got.summary.healed, got.summary.not_recoverable) == (1, 1, 1)
    assert [v.rule for v in got.validations] == ["totals", "gst_rate", "date", "gstin", "required", "invoice_number"]


def test_legacy_review_events_and_manual_run_count_are_dropped(store):
    insert_old(store.backend)
    got = store.get(WS_A, "c" * 32)
    assert [e.kind for e in got.events] == ["ocr"]
    assert not hasattr(got, "recovery_runs")


def test_legacy_recovery_events_map_to_the_new_outcomes(store):
    insert_old(store.backend)
    got = store.get(WS_A, "c" * 32)
    assert [e.outcome for e in got.recovery_events] == ["unsuccessful"]  # the suggestion event is dropped


def test_a_legacy_result_without_needs_review_stays_done(store):
    row = old_row()
    row["fields"] = row["fields"][:2]
    store.backend.insert_document(WS_A, {"id": row["id"], "filename": "old.png", "result": row, "image": b"p",
                                         "verified": 1, "healed": 1, "filled": 0, "not_recoverable": 0})
    got = store.get(WS_A, row["id"])
    assert got.processing == "done" and got.outcome == "complete"


def test_a_corrupted_row_is_still_a_storage_fault(store):
    from app.db import StorageUnavailable
    row = old_row()
    row["fields"][0]["status"] = "bogus"
    store.backend.insert_document(WS_A, {"id": row["id"], "filename": "o", "result": row, "image": b"p",
                                         "verified": 0, "healed": 0, "filled": 0, "not_recoverable": 0})
    with pytest.raises(StorageUnavailable):
        store.get(WS_A, row["id"])


def test_get_never_writes(store):
    row = insert_old(store.backend)
    calls = []
    for name in ("update_result", "mutate_result", "insert_documents"):
        setattr(store.backend, name, lambda *a, _n=name, **k: calls.append(_n))
    before = store.backend.get_document(WS_A, row["id"])
    store.get(WS_A, row["id"])
    store.get(WS_A, row["id"])
    assert calls == []
    assert store.backend.get_document(WS_A, row["id"]) == before  # stored JSON still the old shape


def test_get_equals_ensure_derived_of_what_was_saved(store):
    r = make_result()
    store.save(WS_A, r, b"png")
    assert store.get(WS_A, r.id) == ensure_derived(r)


def test_mutate_stores_and_returns_the_new_shape_and_syncs_columns(store):
    row = insert_old(store.backend)
    out = store.mutate(WS_A, row["id"], lambda r: r)
    assert out.summary is not None and out.fields[0].status == FieldStatus.VERIFIED
    stored = store.backend.get_document(WS_A, row["id"])
    assert "summary" in stored and stored["fields"][2]["status"] == "not_recoverable"
    assert "review" not in stored["fields"][2]
    assert stored["processing"] == "queued"
    [listed] = store.list(WS_A)
    assert (listed.verified, listed.healed, listed.filled, listed.not_recoverable, listed.processing) == (1, 1, 0, 1, "queued")


def test_filled_counts_derived_and_history_values(store):
    from app.schema import Evidence
    r = make_result()
    r.fields[2] = FieldRecord(field="tax", original_value=None, final_value="1.00", status=FieldStatus.DERIVED,
                              method="derive", evidence=Evidence(kind="formula", formula="f", inputs={"a": "1"}))
    r.fields.append(FieldRecord(field="vendor_name", original_value=None, final_value="Acme",
                                status=FieldStatus.FROM_HISTORY, method="history",
                                evidence=Evidence(kind="history", source_documents=["a" * 32])))
    store.save(WS_A, r, b"png")
    assert store.stats(WS_A) == {"documents": 1, "verified": 2, "healed": 0, "filled": 2, "not_recoverable": 0}


def test_processing_column_follows_save_update_and_mutate(store):
    r = make_result()
    r.processing = "queued"
    store.save(WS_A, r, b"png")
    assert store.list(WS_A)[0].processing == "queued"
    r.processing = "running"
    assert store.update(WS_A, r) is True
    assert store.list(WS_A)[0].processing == "running"
    assert store.mark_processing(WS_A, r.id, "done") is True
    assert store.list(WS_A)[0].processing == "done" and store.get(WS_A, r.id).processing == "done"
    assert store.mark_processing(WS_A, "0" * 32, "done") is False


def test_iter_queued_lists_queued_and_running_with_their_workspace(store):
    queued, running, done, other = make_result(), make_result(), make_result(), make_result()
    queued.processing, running.processing, other.processing = "queued", "running", "queued"
    store.save(WS_A, queued, b"1")
    store.save(WS_A, running, b"2")
    store.save(WS_A, done, b"3")
    store.save(WS_B, other, b"4")
    assert sorted(store.iter_queued()) == sorted([(WS_A, queued.id), (WS_A, running.id), (WS_B, other.id)])


def test_mutate_returns_the_result_of_the_attempt_that_was_written():
    """A backend may call the change again after losing a race (Turso does); the caller gets the last one."""
    first, second = make_result(filename="stale.png"), make_result(filename="fresh.png")

    class RetryingBackend:
        def mutate_result(self, workspace, doc_id, change):
            change(first.model_dump(mode="json"))
            change(second.model_dump(mode="json"))
            return True

    out = Store(RetryingBackend()).mutate(WS_A, uuid.uuid4().hex, lambda r: r)
    assert out.filename == "fresh.png"
