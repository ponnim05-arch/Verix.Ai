"""POST /ocr: raw image bytes in, JSON words out. Authenticated with a shared secret; one read at a time (others wait their turn); nothing is stored
or logged about the image. Error bodies are fixed strings."""

import hmac
import os
import threading

import cv2
import numpy as np
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

from ocr_service.words import lines_to_words

MAX_BYTES = 15 * 1024 * 1024
MAX_PIXELS = 16_000_000
BUSY_WAIT_SECONDS = 25  # a second page waits its turn (a read takes about 5 s) before 429; VERIX then uses Tesseract alone
CAP_SIDE = 1500  # PaddleOCR garbled a 2339 px page and tried a 20 GB allocation; at 1500 px it read the same page perfectly


def _error(status: int, message: str) -> JSONResponse:
    return JSONResponse({"error": message}, status_code=status)


def create_app(engine=None, token: str | None = None) -> FastAPI:
    token = token if token is not None else os.environ.get("OCR_SERVICE_TOKEN", "")
    if len(token) < 16:
        raise RuntimeError("OCR_SERVICE_TOKEN must be set (at least 16 characters)")
    if engine is None:
        from ocr_service.engine import PaddleEngine

        engine = PaddleEngine()
    expected = token.encode()
    busy = threading.Lock()  # one read at a time: the engine is heavy and not meant for parallel use
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

    @app.get("/health")
    def health() -> dict:
        return {"status": "ok"}

    def read(image: np.ndarray) -> dict:
        height, width = image.shape[:2]
        scale = min(1.0, CAP_SIDE / max(height, width))
        shown = cv2.resize(image, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA) if scale < 1 else image
        return {"width": width, "height": height, "words": lines_to_words(engine(shown), scale, width, height)}

    @app.post("/ocr")
    async def ocr(request: Request):
        given = request.headers.get("authorization", "")
        if not given.startswith("Bearer ") or not hmac.compare_digest(given[7:].encode(), expected):
            return _error(401, "Unauthorized.")
        try:
            declared = int(request.headers.get("content-length") or 0)
        except ValueError:
            return _error(400, "Bad request.")
        if declared > MAX_BYTES:
            return _error(413, "The image is too large.")
        body = await request.body()
        if not body or len(body) > MAX_BYTES:
            return _error(413 if body else 400, "The image is too large." if body else "No image was sent.")
        image = cv2.imdecode(np.frombuffer(body, np.uint8), cv2.IMREAD_COLOR)
        if image is None:
            return _error(400, "The image could not be read.")
        if image.shape[0] * image.shape[1] > MAX_PIXELS:
            return _error(413, "The image is too large.")
        # waited for in a worker thread so health checks keep answering; refused only when its turn does not come in time
        if not await run_in_threadpool(busy.acquire, True, BUSY_WAIT_SECONDS):
            return _error(429, "The service is busy.")
        try:
            return await run_in_threadpool(read, image)
        except Exception:  # an engine failure must not leak a path or a traceback
            return _error(500, "The image could not be read.")
        finally:
            busy.release()

    return app
