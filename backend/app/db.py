"""Storage for the result and page image of each processed document, scoped by workspace.

`Store` keeps the methods the API uses and delegates to a backend. Every method takes the workspace
key (a hash of the visitor's cookie token), so one visitor can never reach another's documents.
"""

import re
from collections.abc import Callable
from typing import Protocol

from pydantic import BaseModel

from app.business import Entry
from app.derived import ensure_derived
from app.schema import DocumentResult, FieldStatus, ProcessingState

_ID = re.compile(r"^[0-9a-f]{32}$")


class StorageUnavailable(Exception):
    """The storage service failed or could not be reached."""


class DocumentSummary(BaseModel):
    id: str
    filename: str
    created_at: str
    verified: int
    healed: int
    filled: int
    not_recoverable: int
    processing: ProcessingState


class Backend(Protocol):
    def insert_document(self, workspace: str, row: dict) -> None: ...

    def get_document(self, workspace: str, doc_id: str) -> dict | None: ...

    def get_image(self, workspace: str, doc_id: str) -> bytes | None: ...

    def list_documents(self, workspace: str) -> list[dict]: ...

    def update_result(
        self, workspace: str, doc_id: str, result: dict,
        verified: int, healed: int, filled: int, not_recoverable: int, processing: str,
    ) -> bool: ...

    def mutate_result(
        self, workspace: str, doc_id: str, change: Callable[[dict], tuple[dict, int, int, int, int, str]]
    ) -> bool: ...

    def delete_document(self, workspace: str, doc_id: str) -> bool: ...

    def delete_workspace(self, workspace: str) -> int: ...

    def stats(self, workspace: str) -> dict: ...

    def iter_queued(self) -> list[tuple[str, str]]: ...

    def list_entries(self, workspace: str) -> list[Entry]: ...

    def get_profile(self, workspace: str) -> dict | None: ...

    def put_profile(self, workspace: str, profile: dict) -> None: ...

    def delete_profile(self, workspace: str) -> None: ...

    def move_documents(self, source: str, target: str) -> int: ...

    def insert_documents(self, workspace: str, rows: list[dict]) -> None: ...

    def list_records(self, workspace: str, kind: str) -> list[tuple[str, dict]]: ...

    def get_record(self, workspace: str, kind: str, record_id: str) -> dict | None: ...

    def put_records(self, workspace: str, kind: str, records: list[tuple[str, dict]]) -> None: ...

    def delete_record(self, workspace: str, kind: str, record_id: str) -> bool: ...

    def move_records(self, source: str, target: str) -> None: ...


REQUEUED = "Re-queued for automatic healing"
# Columns of the previous table layout and what they became (used by the SQLite migration).
LEGACY_COLUMN_RENAMES = (("recovered", "healed"), ("needs_review", "not_recoverable"))
LEGACY_REQUEUE_COLUMN = "needs_review"
_ATTEMPT_OUTCOMES = {"recovered": "recovered", "unsuccessful": "unsuccessful", "skipped": "skipped"}


_LEGACY_KEYS = ("review", "suggestion", "state", "reviewed_by", "verification")


def _upgrade_field(old: dict) -> tuple[dict, bool]:
    """A field stored by the human-review version, in the current shape. True when it was awaiting that review."""
    field = {k: v for k, v in old.items() if k not in _LEGACY_KEYS}
    status = old.get("status")
    note = old.get("verification")
    if status == "needs_review":
        field.update(status="not_recoverable", final_value=None, reason=REQUEUED)
        return field, True
    if status == "recovered_verified":
        history = old.get("recovery_history") or []
        field.update(status="healed", method=history[-1]["method"] if history else "ocr")
    elif status == "verified" and "verification" in old:
        field.setdefault("method", "ocr")
    if note and "checks_passed" not in field:
        field["checks_passed"] = [note]
    return field, False


def _upgrade(data: dict) -> dict:
    """Map a result stored by the human-review version onto the current contract (a no-op for current rows).

    a field awaiting review -> not_recoverable ("Re-queued for automatic healing") and the document is queued again;
    recovered_verified -> healed; review, suggestion, state, review events and the manual-run count are dropped. The old summary and outcome are
    derived values, so they are dropped and recomputed by ensure_derived.
    """
    if not isinstance(data, dict):
        return data
    fields = data.get("fields")
    out = dict(data)
    requeue = False
    if isinstance(fields, list):
        out["fields"] = []
        for field in fields:
            if isinstance(field, dict):
                field, was_review = _upgrade_field(field)
                requeue = requeue or was_review
            out["fields"].append(field)
    if requeue:
        out["processing"] = "queued"
    out.pop("recovery_runs", None)
    if isinstance(out.get("events"), list):
        out["events"] = [e for e in out["events"] if not (isinstance(e, dict) and e.get("kind") == "review")]
    if isinstance(out.get("summary"), dict) and "recovered" in out["summary"]:
        out["summary"] = None
    if out.get("outcome") in ("verified", "recovered", "needs_review", "not_processed"):
        out["outcome"] = None
    events = out.get("recovery_events")
    if isinstance(events, list):
        out["recovery_events"] = [
            {**e, "outcome": _ATTEMPT_OUTCOMES.get(e.get("outcome"), "unsuccessful")}
            for e in events
            if isinstance(e, dict) and e.get("method") not in ("format_correction", "arithmetic")
        ]
    return out


def _load(data: dict) -> DocumentResult:
    """A stored result that no longer fits the contract is a storage fault (fixed 503), never a traceback."""
    try:
        return DocumentResult.model_validate(_upgrade(data))
    except ValueError as exc:  # pydantic.ValidationError
        raise StorageUnavailable("Stored result could not be loaded") from exc


def _counts(result: DocumentResult) -> tuple[int, int, int, int, str]:
    """(verified, healed, filled, not_recoverable, processing); `filled` = derived + from_history."""

    def count(*statuses: FieldStatus) -> int:
        return sum(f.status in statuses for f in result.fields)

    return (
        count(FieldStatus.VERIFIED), count(FieldStatus.HEALED),
        count(FieldStatus.DERIVED, FieldStatus.FROM_HISTORY), count(FieldStatus.NOT_RECOVERABLE),
        result.processing,
    )


class Store:
    def __init__(self, backend: Backend):
        self.backend = backend

    def save(self, workspace: str, result: DocumentResult, page_png: bytes) -> None:
        self.save_many(workspace, [(result, page_png)])

    def save_many(self, workspace: str, documents: "list[tuple[DocumentResult, bytes]]") -> None:
        rows = []
        for result, page_png in documents:
            result = ensure_derived(result)
            verified, healed, filled, not_recoverable, processing = _counts(result)
            rows.append({
                "id": result.id,
                "filename": result.filename,
                "result": result.model_dump(mode="json"),
                "image": page_png,
                "verified": verified,
                "healed": healed,
                "filled": filled,
                "not_recoverable": not_recoverable,
                "processing": processing,
            })
        self.backend.insert_documents(workspace, rows)

    def get(self, workspace: str, doc_id: str) -> DocumentResult | None:
        if not _ID.fullmatch(doc_id):
            return None
        data = self.backend.get_document(workspace, doc_id)
        if data is None:
            return None
        # Older rows lack the derived fields: complete them in memory. A read never writes.
        return ensure_derived(_load(data))

    def image_bytes(self, workspace: str, doc_id: str) -> bytes | None:
        if not _ID.fullmatch(doc_id):
            return None
        return self.backend.get_image(workspace, doc_id)

    def list(self, workspace: str) -> list[DocumentSummary]:
        return [DocumentSummary(**row) for row in self.backend.list_documents(workspace)]

    def update(self, workspace: str, result: DocumentResult) -> bool:
        if not _ID.fullmatch(result.id):
            return False
        result = ensure_derived(result)
        return self.backend.update_result(workspace, result.id, result.model_dump(mode="json"), *_counts(result))

    def mutate(
        self, workspace: str, doc_id: str, change: Callable[[DocumentResult], DocumentResult]
    ) -> DocumentResult | None:
        """Read, change and write one document as a single atomic step.

        `change` receives the stored result and returns the changed one. If it raises, nothing is written
        and the exception propagates. Returns None when the document does not exist in this workspace.
        """
        if not _ID.fullmatch(doc_id):
            return None
        changed: list[DocumentResult] = []

        def transform(data: dict) -> tuple[dict, int, int, int, int, str]:
            result = ensure_derived(change(ensure_derived(_load(data))))
            changed.append(result)
            return (result.model_dump(mode="json"), *_counts(result))

        if not self.backend.mutate_result(workspace, doc_id, transform):
            return None
        return changed[-1]  # a backend may retry `change`; the last call is the one that was written

    def mark_processing(self, workspace: str, doc_id: str, state: ProcessingState) -> bool:
        """Set a document's job state (the plaintext `processing` column follows the stored result)."""

        def set_state(result: DocumentResult) -> DocumentResult:
            result.processing = state
            return result

        return self.mutate(workspace, doc_id, set_state) is not None

    def iter_queued(self) -> "list[tuple[str, str]]":  # `list` is this class's own method below
        """(workspace key, document id) of every document whose job is queued or running, oldest first."""
        return self.backend.iter_queued()

    def delete(self, workspace: str, doc_id: str) -> bool:
        if not _ID.fullmatch(doc_id):
            return False
        return self.backend.delete_document(workspace, doc_id)

    def delete_all(self, workspace: str) -> int:
        return self.backend.delete_workspace(workspace)

    def stats(self, workspace: str) -> dict:
        return self.backend.stats(workspace)

    def entries(self, workspace: str) -> "list[Entry]":
        """Every document of the workspace as the business part sees it, oldest first."""
        return self.backend.list_entries(workspace)

    def profile(self, workspace: str) -> dict | None:
        return self.backend.get_profile(workspace)

    def save_profile(self, workspace: str, profile: dict) -> None:
        self.backend.put_profile(workspace, profile)

    def move(self, source: str, target: str) -> int:
        """At sign-in: the browser's finished documents, and its profile if the account has none, become the account's."""
        moved = self.backend.move_documents(source, target)
        self.backend.move_records(source, target)
        profile = self.backend.get_profile(source)
        if profile is not None:
            if self.backend.get_profile(target) is None:
                self.backend.put_profile(target, profile)
            self.backend.delete_profile(source)
        return moved

    def records(self, workspace: str, kind: str) -> "list[tuple[str, dict]]":
        return self.backend.list_records(workspace, kind)

    def record(self, workspace: str, kind: str, record_id: str) -> dict | None:
        return self.backend.get_record(workspace, kind, record_id) if _ID.fullmatch(record_id) else None

    def save_records(self, workspace: str, kind: str, records: "list[tuple[str, dict]]") -> None:
        if records:
            self.backend.put_records(workspace, kind, records)

    def delete_record(self, workspace: str, kind: str, record_id: str) -> bool:
        return self.backend.delete_record(workspace, kind, record_id)
