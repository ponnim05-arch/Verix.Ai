"""Storage for results and the page image of each processed document.

`Store` keeps the methods the API uses and delegates the actual reads and writes to a `Backend`.
"""

import re
from typing import Protocol

from pydantic import BaseModel

from app.schema import DocumentResult, FieldStatus

_ID = re.compile(r"^[0-9a-f]{32}$")


class StorageUnavailable(Exception):
    """The storage service failed or could not be reached."""


class DocumentSummary(BaseModel):
    id: str
    filename: str
    verified: int
    recovered: int
    needs_review: int


class Backend(Protocol):
    def put_image(self, doc_id: str, png: bytes) -> None: ...

    def get_image(self, doc_id: str) -> bytes | None: ...

    def delete_image(self, doc_id: str) -> None: ...

    def insert_document(self, row: dict) -> None: ...

    def get_document(self, doc_id: str) -> dict | None:
        """Return the stored `result` dict, or None."""
        ...

    def list_documents(self) -> list[dict]:
        """Newest first; keys id, filename, verified, recovered, needs_review."""
        ...


class Store:
    def __init__(self, backend: Backend):
        self.backend = backend

    def save(self, result: DocumentResult, page_png: bytes) -> None:
        def count(status: FieldStatus) -> int:
            return sum(f.status == status for f in result.fields)

        self.backend.put_image(result.id, page_png)
        try:
            self.backend.insert_document(
                {
                    "id": result.id,
                    "filename": result.filename,
                    "result": result.model_dump(mode="json"),
                    "verified": count(FieldStatus.VERIFIED),
                    "recovered": count(FieldStatus.RECOVERED_VERIFIED),
                    "needs_review": count(FieldStatus.NEEDS_REVIEW),
                }
            )
        except Exception:
            try:
                self.backend.delete_image(result.id)
            except Exception:
                pass  # keep the original failure
            raise

    def get(self, doc_id: str) -> DocumentResult | None:
        if not _ID.fullmatch(doc_id):
            return None
        data = self.backend.get_document(doc_id)
        return DocumentResult.model_validate(data) if data is not None else None

    def image_bytes(self, doc_id: str) -> bytes | None:
        if not _ID.fullmatch(doc_id):
            return None
        return self.backend.get_image(doc_id)

    def list(self) -> list[DocumentSummary]:
        return [DocumentSummary(**row) for row in self.backend.list_documents()]
