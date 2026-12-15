"""HTTP API. Uploaded originals are deleted after processing; only the page image is kept."""

import hashlib
import os
import re
import secrets
import uuid
from pathlib import Path

from typing import Annotated

import cv2
import httpx
from fastapi import FastAPI, Header, HTTPException, Request, Response, UploadFile
from fastapi.responses import JSONResponse

from app.db import DocumentSummary, StorageUnavailable, Store
from app.loader import SUPPORTED_SUFFIXES, UnsupportedDocument, load_first_page
from app.pipeline import OcrUnavailable, process_document
from app.recovery import VisionProvider
from app.schema import DocumentResult
from app.storage import make_store
from app.vision import ErrorCollector, InvalidVisionSettings, make_provider, provider_from_request

MAX_UPLOAD_BYTES = 15 * 1024 * 1024
WORKSPACE_COOKIE = "verix_ws"
COOKIE_MAX_AGE = 31536000
_TOKEN = re.compile(r"^[A-Za-z0-9_-]{32,64}$")
_IMAGE_PATH = re.compile(r"^/api/documents/[^/]+/image$")


def workspace_key(token: str) -> str:
    """The database only ever sees this hash, never the cookie token."""
    return hashlib.sha256(token.encode()).hexdigest()


def create_app(
    data_dir: Path | None = None,
    vision: VisionProvider | None = None,
    http_client: httpx.Client | None = None,
    store: Store | None = None,
) -> FastAPI:
    data_dir = Path(data_dir or os.environ.get("VERIX_DATA_DIR", "./data"))
    uploads = data_dir / "uploads"
    uploads.mkdir(parents=True, exist_ok=True)
    if store is None:
        store = make_store(os.environ, data_dir)
    server_default = vision or make_provider(os.environ, client=http_client)

    app = FastAPI(title="VERIX")

    @app.middleware("http")
    async def workspace_and_headers(request: Request, call_next):
        token = request.cookies.get(WORKSPACE_COOKIE, "")
        minted = not _TOKEN.fullmatch(token)
        if minted:
            token = secrets.token_urlsafe(32)
        request.state.workspace = workspace_key(token)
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

    @app.post("/api/documents", status_code=201)
    def upload_document(
        request: Request,
        file: UploadFile,
        x_vision_provider: Annotated[str | None, Header()] = None,
        x_vision_key: Annotated[str | None, Header()] = None,
        x_vision_model: Annotated[str | None, Header()] = None,
    ) -> DocumentResult:
        # A user's own provider and key travel with this request only: never stored or logged.
        provider, label = server_default, "server setting"
        if x_vision_provider is not None:
            label = x_vision_provider.strip().lower()
            try:
                provider = provider_from_request(
                    x_vision_provider, x_vision_key, x_vision_model, client=http_client
                )
            except InvalidVisionSettings as exc:
                raise HTTPException(422, str(exc)) from exc
        original = Path(file.filename or "upload").name
        suffix = Path(original).suffix.lower()
        if suffix not in SUPPORTED_SUFFIXES:
            raise HTTPException(415, "Unsupported file type. Use PDF, JPG, JPEG or PNG.")
        data = file.file.read(MAX_UPLOAD_BYTES + 1)
        if len(data) > MAX_UPLOAD_BYTES:
            raise HTTPException(413, "File is larger than 15 MB.")
        temp = uploads / f"{uuid.uuid4().hex}{suffix}"
        temp.write_bytes(data)
        try:
            loaded = load_first_page(temp)
            page = loaded.image
            collector = ErrorCollector(provider, label)
            result = process_document(temp, vision=collector, loaded=loaded)
            result.warnings.extend(collector.errors)
        except UnsupportedDocument as exc:
            raise HTTPException(422, f"Cannot read this document: {exc}") from exc
        except OcrUnavailable as exc:
            raise HTTPException(503, f"Text recognition is unavailable on the server: {exc}") from exc
        finally:
            temp.unlink(missing_ok=True)
        result.filename = original
        ok, png = cv2.imencode(".png", page)
        if not ok:
            raise HTTPException(500, "Could not store the page image.")
        store.save(request.state.workspace, result, png.tobytes())
        return result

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

    @app.get("/api/documents/{doc_id}/image")
    def get_image(request: Request, doc_id: str) -> Response:
        png = store.image_bytes(request.state.workspace, doc_id)
        if png is None:
            raise HTTPException(404, "Image not found.")
        return Response(content=png, media_type="image/png")

    return app
