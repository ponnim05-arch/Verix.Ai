"""Supabase implementation of the storage Backend: results in Postgres, page images in a private bucket.

Every failure is re-raised as `StorageUnavailable` with fixed text and no cause, so a key, URL
or response body from the service can never reach a log line or an HTTP response.
"""

import logging
from collections.abc import Callable, Mapping
from typing import TypeVar
from urllib.parse import urlsplit

from storage3.exceptions import StorageApiError
from supabase import ClientOptions, create_client

from app.db import Store, StorageUnavailable

logger = logging.getLogger("verix.storage")

TABLE = "verix_documents"
BUCKET = "verix-documents"

# Library defaults are 120 s (postgrest) and 20 s (storage); every route is sync, so a slow
# Supabase would pin the threadpool. Fail fast instead and let the API answer 503.
POSTGREST_TIMEOUT_SECONDS = 10
STORAGE_TIMEOUT_SECONDS = 10
# PostgREST caps a response at max-rows (1000 on Supabase), so list in pages of that size.
PAGE_SIZE = 1000

_SUMMARY_COLUMNS = "id,filename,verified,recovered,needs_review"
_MISSING_CODES = {"not_found", "NoSuchKey"}

T = TypeVar("T")


class StorageNotConfigured(RuntimeError):
    """SUPABASE_URL or SUPABASE_SERVICE_KEY is missing or unusable. Never carries a value."""


def _is_missing_object(error: StorageApiError) -> bool:
    return str(error.status) == "404" or error.code in _MISSING_CODES


class SupabaseBackend:
    def __init__(self, client):
        self.client = client

    def _run(self, operation: str, call: Callable[[], T]) -> T:
        try:
            return call()
        except StorageUnavailable:
            raise
        except Exception as error:
            # Operation and class name only: the message, URL and key must never be logged.
            logger.error("storage %s failed: %s", operation, type(error).__name__)
            raise StorageUnavailable(f"Storage request failed: {operation}") from None

    def _bucket(self):
        return self.client.storage.from_(BUCKET)

    def put_image(self, doc_id: str, png: bytes) -> None:
        self._run(
            "put_image",
            lambda: self._bucket().upload(f"{doc_id}.png", png, {"content-type": "image/png"}),
        )

    def get_image(self, doc_id: str) -> bytes | None:
        def download() -> bytes | None:
            try:
                return self._bucket().download(f"{doc_id}.png")
            except StorageApiError as error:
                if _is_missing_object(error):
                    return None
                raise

        return self._run("get_image", download)

    def delete_image(self, doc_id: str) -> None:
        self._run("delete_image", lambda: self._bucket().remove([f"{doc_id}.png"]))

    def insert_document(self, row: dict) -> None:
        self._run("insert_document", lambda: self.client.table(TABLE).insert(row).execute())

    def get_document(self, doc_id: str) -> dict | None:
        response = self._run(
            "get_document",
            lambda: self.client.table(TABLE).select("result").eq("id", doc_id).limit(1).execute(),
        )
        return response.data[0]["result"] if response.data else None

    def list_documents(self) -> list[dict]:
        rows: list[dict] = []
        start = 0
        while True:
            end = start + PAGE_SIZE - 1
            response = self._run(
                "list_documents",
                lambda: self.client.table(TABLE)
                .select(_SUMMARY_COLUMNS)
                .order("created_at", desc=True)
                .order("id", desc=True)
                .range(start, end)
                .execute(),
            )
            rows.extend(response.data)
            if len(response.data) < PAGE_SIZE:
                return rows
            start += PAGE_SIZE


def make_store(env: Mapping[str, str]) -> Store:
    url = (env.get("SUPABASE_URL") or "").strip()
    key = (env.get("SUPABASE_SERVICE_KEY") or "").strip()

    missing = [
        name for name, value in (("SUPABASE_URL", url), ("SUPABASE_SERVICE_KEY", key)) if not value
    ]
    if missing:
        raise StorageNotConfigured(f"{' and '.join(missing)} must be set and not blank")

    parts = urlsplit(url)
    if parts.scheme != "https" or not parts.netloc:
        raise StorageNotConfigured("SUPABASE_URL must be an https:// URL")

    try:
        options = ClientOptions(
            postgrest_client_timeout=POSTGREST_TIMEOUT_SECONDS,
            storage_client_timeout=STORAGE_TIMEOUT_SECONDS,
        )
        client = create_client(url, key, options=options)
    except Exception:
        raise StorageNotConfigured(
            "SUPABASE_URL or SUPABASE_SERVICE_KEY was rejected by the Supabase client"
        ) from None
    return Store(SupabaseBackend(client))
