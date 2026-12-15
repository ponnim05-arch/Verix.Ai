"""In-memory Backend for tests: keeps the suite offline and lets tests inspect what was stored."""


class MemoryBackend:
    def __init__(self):
        self.images: dict[str, bytes] = {}
        self.rows: list[dict] = []
        self.calls: list[str] = []
        # Set any of these to an exception to make that operation fail.
        self.fail_put: Exception | None = None
        self.fail_insert: Exception | None = None
        self.fail_delete: Exception | None = None

    def put_image(self, doc_id: str, png: bytes) -> None:
        self.calls.append("put_image")
        if self.fail_put:
            raise self.fail_put
        self.images[doc_id] = png

    def get_image(self, doc_id: str) -> bytes | None:
        self.calls.append("get_image")
        return self.images.get(doc_id)

    def delete_image(self, doc_id: str) -> None:
        self.calls.append("delete_image")
        if self.fail_delete:
            raise self.fail_delete
        self.images.pop(doc_id, None)

    def insert_document(self, row: dict) -> None:
        self.calls.append("insert_document")
        if self.fail_insert:
            raise self.fail_insert
        self.rows.append(row)

    def get_document(self, doc_id: str) -> dict | None:
        self.calls.append("get_document")
        for row in self.rows:
            if row["id"] == doc_id:
                return row["result"]
        return None

    def list_documents(self) -> list[dict]:
        self.calls.append("list_documents")
        keys = ("id", "filename", "verified", "recovered", "needs_review")
        return [{k: row[k] for k in keys} for row in reversed(self.rows)]
