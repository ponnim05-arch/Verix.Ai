"""Storage for the result and page image of each processed document, scoped by workspace.

`Store` keeps the methods the API uses and delegates to a backend. Every method takes the workspace
key (a hash of the visitor's cookie token), so one visitor can never reach another's documents.
"""

import re
from collections.abc import Callable
from typing import Protocol

from pydantic import BaseModel

from app.derived import ensure_derived
from app.schema import DocumentResult, FieldStatus

_ID = re.compile(r"^[0-9a-f]{32}$")


class StorageUnavailable(Exception):
    """The storage service failed or could not be reached."""


class DocumentSummary(BaseModel):
    id: str
    filename: str
    created_at: str
    verified: int
    recovered: int
    needs_review: int


class Backend(Protocol):
    def insert_document(self, workspace: str, row: dict) -> None: ...

    def get_document(self, workspace: str, doc_id: str) -> dict | None: ...

    def get_image(self, workspace: str, doc_id: str) -> bytes | None: ...

    def list_documents(self, workspace: str) -> list[dict]: ...

    def update_result(
        self, workspace: str, doc_id: str, result: dict, verified: int, recovered: int, needs_review: int
    ) -> bool: ...

    def mutate_result(
        self, workspace: str, doc_id: str, change: Callable[[dict], tuple[dict, int, int, int]]
    ) -> bool: ...

    def delete_document(self, workspace: str, doc_id: str) -> bool: ...

    def delete_workspace(self, workspace: str) -> int: ...

    def stats(self, workspace: str) -> dict: ...


def _load(data: dict) -> DocumentResult:
    """A stored result that no longer fits the contract is a storage fault (fixed 503), never a traceback."""
    try:
        return DocumentResult.model_validate(data)
    except ValueError as exc:  # pydantic.ValidationError
        raise StorageUnavailable("Stored result could not be loaded") from exc


def _counts(result: DocumentResult) -> tuple[int, int, int]:
    def count(status: FieldStatus) -> int:
        return sum(f.status == status for f in result.fields)

    return count(FieldStatus.VERIFIED), count(FieldStatus.RECOVERED_VERIFIED), count(FieldStatus.NEEDS_REVIEW)


class Store:
    def __init__(self, backend: Backend):
        self.backend = backend

    def save(self, workspace: str, result: DocumentResult, page_png: bytes) -> None:
        result = ensure_derived(result)
        verified, recovered, needs_review = _counts(result)
        self.backend.insert_document(
            workspace,
            {
                "id": result.id,
                "filename": result.filename,
                "result": result.model_dump(mode="json"),
                "image": page_png,
                "verified": verified,
                "recovered": recovered,
                "needs_review": needs_review,
            },
        )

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
        verified, recovered, needs_review = _counts(result)
        return self.backend.update_result(
            workspace, result.id, result.model_dump(mode="json"), verified, recovered, needs_review
        )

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

        def transform(data: dict) -> tuple[dict, int, int, int]:
            result = ensure_derived(change(ensure_derived(_load(data))))
            changed.append(result)
            return (result.model_dump(mode="json"), *_counts(result))

        if not self.backend.mutate_result(workspace, doc_id, transform):
            return None
        return changed[0]

    def delete(self, workspace: str, doc_id: str) -> bool:
        if not _ID.fullmatch(doc_id):
            return False
        return self.backend.delete_document(workspace, doc_id)

    def delete_all(self, workspace: str) -> int:
        return self.backend.delete_workspace(workspace)

    def stats(self, workspace: str) -> dict:
        return self.backend.stats(workspace)
