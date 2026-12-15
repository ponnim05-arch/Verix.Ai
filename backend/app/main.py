"""HTTP API. Uploaded originals are deleted after processing; only the page image is kept."""

import os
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
from app.supabase_backend import make_store
from app.vision import ErrorCollector, InvalidVisionSettings, make_provider, provider_from_request

MAX_UPLOAD_BYTES = 15 * 1024 * 1024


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
        store = make_store(os.environ)
    server_default = vision or make_provider(os.environ, client=http_client)

    app = FastAPI(title="VERIX")

    @app.exception_handler(StorageUnavailable)
    def storage_unavailable(request: Request, exc: StorageUnavailable) -> JSONResponse:
        return JSONResponse({"detail": "Storage is unavailable. Try again shortly."}, status_code=503)

    @app.post("/api/documents", status_code=201)
    def upload_document(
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
        store.save(result, png.tobytes())
        return result

    @app.get("/api/documents")
    def list_documents() -> list[DocumentSummary]:
        return store.list()

    @app.get("/api/documents/{doc_id}")
    def get_document(doc_id: str) -> DocumentResult:
        result = store.get(doc_id)
        if result is None:
            raise HTTPException(404, "Document not found.")
        return result

    @app.get("/api/documents/{doc_id}/image")
    def get_image(doc_id: str) -> Response:
        png = store.image_bytes(doc_id)
        if png is None:
            raise HTTPException(404, "Image not found.")
        return Response(content=png, media_type="image/png")

    return app

