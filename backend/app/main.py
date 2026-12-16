"""HTTP API. Uploaded originals are deleted after processing; only the page image is kept."""

import hashlib
import json
import logging
import os
import re
import secrets
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path

from typing import Annotated

import cv2
import httpx
import numpy as np
from fastapi.exceptions import RequestValidationError
from fastapi import FastAPI, Header, HTTPException, Request, Response, UploadFile
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from app.config import FIELDS
from app.events import build_events
from app.db import DocumentSummary, StorageUnavailable, Store
from app.export import to_csv
from app.pdf_report import render_pdf
from app.report import build_report
from app.limits import (
    SlidingWindowLimiter,
    client_ip,
    ip_limit_from_env,
    limit_from_env,
    max_docs_from_env,
    manual_recovery_attempts_from_env,
    manual_recovery_seconds_from_env,
    max_ocr_jobs_from_env,
    max_recovery_runs_from_env,
    recoveries_limit_from_env,
    trust_proxy_from_env,
)
from app.loader import SUPPORTED_SUFFIXES, UnsupportedDocument, load_first_page
from app.pipeline import OcrUnavailable, process_document
from app.recovery import RecoveryBudget, VisionProvider
from app.recovery_run import RecoveryConflict, apply_run, recover_document, recovery_targets
from app.review import ReviewBody, ReviewRejected, apply_review, remove_review
from app.samples import SAMPLE_NAMES, SAMPLES, render_sample
from app.schema import DocumentResult, FieldStatus
from app.storage import make_store
from app.vision import ErrorCollector, InvalidVisionSettings, make_provider, provider_from_request

log = logging.getLogger("verix.api")
MAX_UPLOAD_BYTES = 15 * 1024 * 1024
UPLOAD_OVERHEAD_BYTES = 64 * 1024  # multipart framing around the file
EXPORT_FORMATS = {"json": "application/json", "csv": "text/csv; charset=utf-8", "pdf": "application/pdf"}
BUSY_MESSAGE = "The server is busy. Try again in a moment."
OCR_UNAVAILABLE_MESSAGE = "Text recognition is unavailable on the server."
RATE_MESSAGE = "Too many uploads. Wait a few minutes and try again."
FULL_MESSAGE = "This workspace holds the maximum number of documents. Delete some documents and try again."
RECOVERY_RATE_MESSAGE = "Too many recovery requests. Wait a few minutes and try again."
RECOVERY_LIMIT_MESSAGE = "This document has reached its recovery limit."
RECOVERY_RUNNING_MESSAGE = "A recovery is already running for this document."
RECOVERY_CHANGED_MESSAGE = "The document changed while recovery was running. Reload it and try again."
RECOVERY_FAILED_MESSAGE = "Recovery failed. The document was not changed."
UNKNOWN_FIELD_MESSAGE = "Unknown field name."
WORKSPACE_COOKIE = "verix_ws"
COOKIE_MAX_AGE = 31536000
_TOKEN = re.compile(r"^[A-Za-z0-9_-]{32,64}$")
_IMAGE_PATH = re.compile(r"^/api/documents/[^/]+/image$")


class RecoverBody(BaseModel):
    """Which fields to retry; omitted or empty means every field that needs review."""

    model_config = ConfigDict(extra="forbid", strict=True)

    fields: Annotated[list[str], Field(max_length=len(FIELDS))] | None = None


class RecoverResponse(BaseModel):
    """The updated document plus what this run verified and what still needs a person."""

    result: DocumentResult
    recovered: list[str]
    still_needs_review: list[str]


def _configure_logging() -> None:
    """Uvicorn only configures its own loggers: give ours a handler so startup notes reach the platform log."""
    logger = logging.getLogger("verix")
    if not logger.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter("%(levelname)s %(name)s: %(message)s"))
        logger.addHandler(handler)
    logger.setLevel(logging.INFO)


def workspace_key(token: str) -> str:
    """The database only ever sees this hash, never the cookie token."""
    return hashlib.sha256(token.encode()).hexdigest()


def create_app(
    data_dir: Path | None = None,
    vision: VisionProvider | None = None,
    http_client: httpx.Client | None = None,
    store: Store | None = None,
) -> FastAPI:
    _configure_logging()
    data_dir = Path(data_dir or os.environ.get("VERIX_DATA_DIR", "./data"))
    uploads = data_dir / "uploads"
    uploads.mkdir(parents=True, exist_ok=True)
    if store is None:
        store = make_store(os.environ, data_dir)
    server_default = vision or make_provider(os.environ, client=http_client)

    app = FastAPI(title="VERIX")
    app.state.store = store
    app.state.ocr_slots = threading.BoundedSemaphore(max_ocr_jobs_from_env(os.environ))
    app.state.max_docs = max_docs_from_env(os.environ)
    upload_limiter = SlidingWindowLimiter(limit_from_env(os.environ))
    ip_limiter = SlidingWindowLimiter(ip_limit_from_env(os.environ))
    trust_proxy = trust_proxy_from_env(os.environ)
    recover_limiter = SlidingWindowLimiter(recoveries_limit_from_env(os.environ))
    max_recovery_runs = max_recovery_runs_from_env(os.environ)
    manual_attempts = manual_recovery_attempts_from_env(os.environ)
    manual_seconds = manual_recovery_seconds_from_env(os.environ)
    recovering: set[tuple[str, str]] = set()  # (workspace, document) with a recovery in flight
    recovering_lock = threading.Lock()

    @app.middleware("http")
    async def workspace_and_headers(request: Request, call_next):
        token = request.cookies.get(WORKSPACE_COOKIE, "")
        minted = not _TOKEN.fullmatch(token)
        if minted:
            token = secrets.token_urlsafe(32)
        request.state.workspace = workspace_key(token)
        declared = request.headers.get("content-length", "")
        if (
            request.method == "POST"
            and request.url.path == "/api/documents"
            and declared.isascii()
            and declared.isdigit()
            and int(declared) > MAX_UPLOAD_BYTES + UPLOAD_OVERHEAD_BYTES
        ):  # refused before the body is read or spooled
            response = JSONResponse({"detail": "File is larger than 15 MB."}, status_code=413)
        else:
            response = await call_next(request)
        if minted:
            secure = (
                request.url.scheme == "https"
                or request.headers.get("x-forwarded-proto", "").split(",")[0].strip().lower() == "https"
            )
            response.set_cookie(
                WORKSPACE_COOKIE, token, max_age=COOKIE_MAX_AGE, path="/",
                httponly=True, samesite="lax", secure=secure,
            )
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Frame-Options"] = "DENY"
        path = request.url.path
        if _IMAGE_PATH.fullmatch(path):
            response.headers["Cache-Control"] = "private, max-age=0, must-revalidate"
        elif path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.exception_handler(StorageUnavailable)
    def storage_unavailable(request: Request, exc: StorageUnavailable) -> JSONResponse:
        return JSONResponse({"detail": "Storage is unavailable. Try again shortly."}, status_code=503)

    def choose_vision(
        provider_header: str | None, key_header: str | None, model_header: str | None
    ) -> tuple[VisionProvider, str]:
        """The server default, or the caller's own provider and key for this request only (never stored or logged)."""
        if provider_header is None and key_header is None and model_header is None:
            return server_default, "server setting"
        try:
            provider = provider_from_request(provider_header, key_header, model_header, client=http_client)
        except InvalidVisionSettings as exc:
            raise HTTPException(422, str(exc)) from exc
        return provider, (provider_header or "").strip().lower()

    def process_bytes(
        request: Request, data: bytes, filename: str, suffix: str, provider: VisionProvider, label: str
    ) -> DocumentResult:
        """The one processing path for uploads and samples: limits, temp file, pipeline, storage."""
        slots: threading.BoundedSemaphore = app.state.ocr_slots
        if not slots.acquire(blocking=False):
            raise HTTPException(429, BUSY_MESSAGE, headers={"Retry-After": "5"})
        try:
            # The per-IP limit comes first: a client that sends no cookie gets a new workspace each time.
            address = client_ip(
                request.client.host if request.client else None,
                request.headers.get("x-forwarded-for"),
                trust_proxy,
            )
            wait = ip_limiter.hit(address)
            if wait is None:
                wait = upload_limiter.hit(request.state.workspace)
            if wait is not None:
                raise HTTPException(429, RATE_MESSAGE, headers={"Retry-After": str(wait)})
            if app.state.max_docs and store.stats(request.state.workspace)["documents"] >= app.state.max_docs:
                raise HTTPException(409, FULL_MESSAGE)
            temp = uploads / f"{uuid.uuid4().hex}{suffix}"
            temp.write_bytes(data)
            try:
                loaded = load_first_page(temp)
                page = loaded.image
                collector = ErrorCollector(provider, label)
                result = process_document(temp, vision=collector, loaded=loaded)
                result.warnings.extend(collector.errors)
            except UnsupportedDocument as exc:
                log.info("unreadable document: %s", exc)
                raise HTTPException(422, exc.public) from exc
            except OcrUnavailable as exc:
                log.error("OCR unavailable: %s", exc)
                raise HTTPException(503, OCR_UNAVAILABLE_MESSAGE) from exc
            finally:
                temp.unlink(missing_ok=True)
            result.filename = filename
            result.events = build_events(result, datetime.now(timezone.utc))
            ok, png = cv2.imencode(".png", page)
            if not ok:
                raise HTTPException(500, "Could not store the page image.")
            store.save(request.state.workspace, result, png.tobytes())
            return result
        finally:
            slots.release()

    @app.exception_handler(RequestValidationError)
    def invalid_request(request: Request, exc: RequestValidationError) -> JSONResponse:
        # The default body echoes the rejected input (a note, a value): send a fixed string instead.
        return JSONResponse({"detail": "The request is not valid."}, status_code=422)

    @app.get("/api/health")
    def health() -> dict:
        return {"status": "ok"}

    @app.post("/api/documents", status_code=201)
    def upload_document(
        request: Request,
        file: UploadFile,
        x_vision_provider: Annotated[str | None, Header()] = None,
        x_vision_key: Annotated[str | None, Header()] = None,
        x_vision_model: Annotated[str | None, Header()] = None,
    ) -> DocumentResult:
        provider, label = choose_vision(x_vision_provider, x_vision_key, x_vision_model)
        original = Path(file.filename or "upload").name
        suffix = Path(original).suffix.lower()
        if suffix not in SUPPORTED_SUFFIXES:
            raise HTTPException(415, "Unsupported file type. Use PDF, JPG, JPEG or PNG.")
        data = file.file.read(MAX_UPLOAD_BYTES + 1)
        if len(data) > MAX_UPLOAD_BYTES:
            raise HTTPException(413, "File is larger than 15 MB.")
        return process_bytes(request, data, original, suffix, provider, label)

    @app.get("/api/samples")
    def list_samples() -> list[dict]:
        return [{"name": s.name, "title": s.title, "description": s.description} for s in SAMPLES]

    @app.post("/api/samples/{name}", status_code=201)
    def create_sample(
        request: Request,
        name: str,
        x_vision_provider: Annotated[str | None, Header()] = None,
        x_vision_key: Annotated[str | None, Header()] = None,
        x_vision_model: Annotated[str | None, Header()] = None,
    ) -> DocumentResult:
        provider, label = choose_vision(x_vision_provider, x_vision_key, x_vision_model)
        if name not in SAMPLE_NAMES:
            raise HTTPException(404, "Sample not found.")
        # Same path as an upload: the PNG is rendered in memory and only touches the upload temp file.
        return process_bytes(request, render_sample(name), f"sample-{name}.png", ".png", provider, label)

    @app.get("/api/documents")
    def list_documents(request: Request) -> list[DocumentSummary]:
        return store.list(request.state.workspace)

    @app.delete("/api/documents")
    def delete_all_documents(request: Request) -> dict:
        return {"deleted": store.delete_all(request.state.workspace)}

    @app.get("/api/stats")
    def stats(request: Request) -> dict:
        return store.stats(request.state.workspace)

    @app.get("/api/documents/{doc_id}")
    def get_document(request: Request, doc_id: str) -> DocumentResult:
        result = store.get(request.state.workspace, doc_id)
        if result is None:
            raise HTTPException(404, "Document not found.")
        return result

    @app.delete("/api/documents/{doc_id}", status_code=204)
    def delete_document(request: Request, doc_id: str) -> Response:
        if not store.delete(request.state.workspace, doc_id):
            raise HTTPException(404, "Document not found.")
        return Response(status_code=204)

    def edit_review(request: Request, doc_id: str, change) -> DocumentResult:
        def apply(result: DocumentResult) -> DocumentResult:
            try:
                change(result)
            except ReviewRejected as exc:
                raise HTTPException(exc.status, exc.message) from exc
            if result.validated_on is None:  # an old row: pin the date its checks are judged on from now on
                result.validated_on = datetime.now(timezone.utc).date().isoformat()
            return result

        result = store.mutate(request.state.workspace, doc_id, apply)
        if result is None:
            raise HTTPException(404, "Document not found.")
        return result

    @app.put("/api/documents/{doc_id}/fields/{field_name}/review")
    def put_review(request: Request, doc_id: str, field_name: str, body: ReviewBody) -> DocumentResult:
        now = datetime.now(timezone.utc)
        return edit_review(request, doc_id, lambda r: apply_review(r, field_name, body, now))

    @app.delete("/api/documents/{doc_id}/fields/{field_name}/review")
    def delete_review(request: Request, doc_id: str, field_name: str) -> DocumentResult:
        now = datetime.now(timezone.utc)
        return edit_review(request, doc_id, lambda r: remove_review(r, field_name, now))

    def recover_response(result: DocumentResult, recovered: list[str]) -> RecoverResponse:
        still = [f.field for f in result.fields if f.status == FieldStatus.NEEDS_REVIEW]
        return RecoverResponse(result=result, recovered=recovered, still_needs_review=still)

    @app.post("/api/documents/{doc_id}/recover")
    def recover(
        request: Request,
        doc_id: str,
        body: RecoverBody | None = None,
        x_vision_provider: Annotated[str | None, Header()] = None,
        x_vision_key: Annotated[str | None, Header()] = None,
        x_vision_model: Annotated[str | None, Header()] = None,
    ) -> RecoverResponse:
        """Retry the fields that still need review. The heavy work runs outside the database; the result is applied atomically."""
        provider, label = choose_vision(x_vision_provider, x_vision_key, x_vision_model)
        names = list(dict.fromkeys(body.fields)) if body and body.fields else None
        if names is not None and not set(names) <= set(FIELDS):
            raise HTTPException(422, UNKNOWN_FIELD_MESSAGE)
        workspace = request.state.workspace
        current = store.get(workspace, doc_id)
        if current is None:
            raise HTTPException(404, "Document not found.")
        if not recovery_targets(current, names):  # nothing a re-read could settle: no run is used
            return recover_response(current, [])
        if current.recovery_runs >= max_recovery_runs:
            raise HTTPException(409, RECOVERY_LIMIT_MESSAGE)
        key = (workspace, doc_id)
        with recovering_lock:
            if key in recovering:
                raise HTTPException(409, RECOVERY_RUNNING_MESSAGE)
            recovering.add(key)
        try:
            slots: threading.BoundedSemaphore = app.state.ocr_slots
            if not slots.acquire(blocking=False):
                raise HTTPException(429, BUSY_MESSAGE, headers={"Retry-After": "5"})
            try:
                wait = recover_limiter.hit(workspace)
                if wait is not None:
                    raise HTTPException(429, RECOVERY_RATE_MESSAGE, headers={"Retry-After": str(wait)})
                png = store.image_bytes(workspace, doc_id)
                page = cv2.imdecode(np.frombuffer(png, np.uint8), cv2.IMREAD_COLOR) if png else None
                if page is None:
                    log.error("recovery: the stored page image could not be read")
                    raise HTTPException(500, RECOVERY_FAILED_MESSAGE)
                collector = ErrorCollector(provider, label)
                try:
                    outcome = recover_document(
                        current, page, collector, fields=names, budget=RecoveryBudget(max_attempts=manual_attempts),
                        max_seconds=manual_seconds,
                    )
                except OcrUnavailable as exc:
                    log.error("OCR unavailable: %s", exc)
                    raise HTTPException(503, OCR_UNAVAILABLE_MESSAGE) from exc
                except Exception as exc:  # the stored result stays as it was; say so without details
                    log.error("recovery failed: %s", type(exc).__name__)
                    raise HTTPException(500, RECOVERY_FAILED_MESSAGE) from exc
                if not outcome.ran:
                    return recover_response(current, [])

                def apply(result: DocumentResult) -> DocumentResult:
                    try:
                        apply_run(result, outcome)
                    except RecoveryConflict as exc:
                        raise HTTPException(409, RECOVERY_CHANGED_MESSAGE) from exc
                    result.warnings.extend(w for w in collector.errors if w not in result.warnings)
                    return result

                updated = store.mutate(workspace, doc_id, apply)
                if updated is None:
                    raise HTTPException(404, "Document not found.")
                return recover_response(updated, outcome.recovered)
            finally:
                slots.release()
        finally:
            with recovering_lock:
                recovering.discard(key)

    def export_response(results: list[DocumentResult] | DocumentResult, fmt: str) -> Response:
        """The same report feeds JSON, CSV and PDF. The filename is ours; a document's name never reaches a header."""
        single = isinstance(results, DocumentResult)
        now = datetime.now(timezone.utc)
        if fmt == "pdf":
            stem = f"verix-report-{results.id}" if single else "verix-report"
            body: bytes | str = render_pdf(build_report(results, now))
        elif fmt == "json":
            # The full DocumentResult stays at the top level (existing consumers); the report is added under "report".
            def entry(result: DocumentResult) -> dict:
                return {**result.model_dump(mode="json"), "report": build_report(result, now)}

            body = json.dumps(entry(results) if single else [entry(r) for r in results], indent=2)
            stem = "verix-export"
        else:
            body = to_csv(results if isinstance(results, list) else [results])
            stem = "verix-export"
        return Response(
            content=body,
            media_type=EXPORT_FORMATS[fmt],
            headers={"Content-Disposition": f'attachment; filename="{stem}.{fmt}"'},
        )

    def check_format(fmt: str) -> None:
        if fmt not in EXPORT_FORMATS:
            raise HTTPException(400, "Unknown format. Use json, csv or pdf.")

    def load_for_export(workspace: str, doc_id: str) -> DocumentResult | None:
        """A stored row that cannot be loaded is the fixed storage error, never a traceback."""
        try:
            return store.get(workspace, doc_id)
        except ValueError as exc:  # pydantic.ValidationError: the stored result is corrupted
            log.error("export: a stored result could not be loaded")
            raise StorageUnavailable("Stored result could not be loaded") from exc

    @app.get("/api/documents/{doc_id}/export")
    def export_document(request: Request, doc_id: str, format: str = "json") -> Response:
        check_format(format)
        # Read-only: a GET never writes (the `export` event kind stays in the schema but is not recorded).
        result = load_for_export(request.state.workspace, doc_id)
        if result is None:
            raise HTTPException(404, "Document not found.")
        return export_response(result, format)

    @app.get("/api/export")
    def export_library(request: Request, format: str = "json") -> Response:
        check_format(format)
        workspace = request.state.workspace
        results = []
        for summary in store.list(workspace):
            result = load_for_export(workspace, summary.id)
            if result is not None:
                results.append(result)
        return export_response(results, format)

    @app.get("/api/documents/{doc_id}/image")
    def get_image(request: Request, doc_id: str) -> Response:
        png = store.image_bytes(request.state.workspace, doc_id)
        if png is None:
            raise HTTPException(404, "Image not found.")
        return Response(content=png, media_type="image/png")

    return app
