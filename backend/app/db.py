"""SQLite storage for results, plus the page image of each processed document."""

import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from pydantic import BaseModel

from app.schema import DocumentResult, FieldStatus

_ID = re.compile(r"^[0-9a-f]{32}$")


class DocumentSummary(BaseModel):
    id: str
    filename: str
    verified: int
    recovered: int
    needs_review: int


class Store:
    def __init__(self, db_path: str, files_dir: Path):
        self.db_path = db_path
        self.files_dir = Path(files_dir)
        self.files_dir.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
            conn.execute(
                "CREATE TABLE IF NOT EXISTS documents ("
                "id TEXT PRIMARY KEY, filename TEXT NOT NULL, "
                "created_at TEXT NOT NULL, result_json TEXT NOT NULL)"
            )

    def _connect(self) -> sqlite3.Connection:
        return sqlite3.connect(self.db_path)

    def save(self, result: DocumentResult, page_png: bytes) -> None:
        (self.files_dir / f"{result.id}.png").write_bytes(page_png)
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO documents (id, filename, created_at, result_json) VALUES (?,?,?,?)",
                (
                    result.id,
                    result.filename,
                    datetime.now(timezone.utc).isoformat(),
                    result.model_dump_json(),
                ),
            )

    def get(self, doc_id: str) -> DocumentResult | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT result_json FROM documents WHERE id = ?", (doc_id,)
            ).fetchone()
        return DocumentResult.model_validate_json(row[0]) if row else None

    def image_path(self, doc_id: str) -> Path | None:
        if not _ID.match(doc_id):
            return None
        path = self.files_dir / f"{doc_id}.png"
        return path if path.is_file() else None

    def list(self) -> list[DocumentSummary]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT result_json FROM documents ORDER BY created_at DESC"
            ).fetchall()
        summaries = []
        for (raw,) in rows:
            result = DocumentResult.model_validate_json(raw)
            count = lambda status: sum(f.status == status for f in result.fields)  # noqa: E731
            summaries.append(
                DocumentSummary(
                    id=result.id,
                    filename=result.filename,
                    verified=count(FieldStatus.VERIFIED),
                    recovered=count(FieldStatus.RECOVERED_VERIFIED),
                    needs_review=count(FieldStatus.NEEDS_REVIEW),
                )
            )
        return summaries
