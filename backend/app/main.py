"""HTTP API. Uploaded originals are deleted after processing; only the page image and the authenticity evidence are kept."""

import base64
import hashlib
import json
import logging
import os
import re
import secrets
import threading
import time
import uuid
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path

from typing import Annotated, Literal

import httpx
from fastapi.exceptions import RequestValidationError
from fastapi import FastAPI, Form, Header, HTTPException, Query, Request, Response, UploadFile
from fastapi.responses import JSONResponse, RedirectResponse
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from app import assistant, business, business_export, direct, dossier, gst, insights, llm, products, profit, search, signin, spreadsheet
from app.embed import embed_names
from app.events import iso_utc
from app.currency import CODES
from app.audit import Trail
from app.db import DocumentSummary, StorageUnavailable, Store
from app.export import to_csv
from app.forensics.model import Authenticity, described
from app.forensics.report import render_authenticity
from app.forensics.run import Settings as AuthenticitySettings
from app.pdf_report import render_pdf
from app.report import build_report
from app.limits import (
    SlidingWindowLimiter,
    client_ip,
    ip_limit_from_env,
    limit_from_env,
    history_max_from_env,
    max_docs_from_env,
    max_docs_signed_in_from_env,
    max_ocr_jobs_from_env,
    trust_proxy_from_env,
)
from app.loader import SUPPORTED_SUFFIXES, UnsupportedDocument
from app.heal import HealLimits
from app.jobs import STALE_UPLOAD_SECONDS, JobRunner, new_stub
from app.loader import encode_page, load_first_page
from app.remote_ocr import config_from_env as remote_config, wake
from app.recovery import NullVisionProvider, VisionProvider
from app.samples import SAMPLE_NAMES, SAMPLES, render_sample
from app.rules import check_gstin
from app.schema import DocumentKind, DocumentResult
from app.review import Reviews
from app.storage import make_store
from app.team import Teams, allowed
from app.team_api import owner_of, settle_space, visible, who
from app.team_api import register as register_team
from app.vision import ErrorCollector, InvalidVisionSettings, make_provider, provider_from_request

log = logging.getLogger("verix.api")
MAX_UPLOAD_BYTES = 15 * 1024 * 1024
MAX_IMPORT_BYTES = 5 * 1024 * 1024
MAX_EXPENSES = 2000
UPLOAD_OVERHEAD_BYTES = 64 * 1024  # multipart framing around the file
EXPORT_FORMATS = {"json": "application/json", "csv": "text/csv; charset=utf-8", "pdf": "application/pdf"}
BUSY_MESSAGE = "The server is busy. Try again in a moment."
QUESTIONS_PER_10MIN = 40  # per workspace
SIGN_INS_PER_10MIN = 60  # per client address: each one makes this server ask Google
RATE_MESSAGE = "Too many uploads. Wait a few minutes and try again."
FULL_MESSAGE = "This workspace holds the maximum number of documents. Delete some documents and try again."
WORKSPACE_COOKIE = "verix_ws"
COOKIE_MAX_AGE = 31536000
_TOKEN = re.compile(r"^[A-Za-z0-9_-]{32,64}$")
_IMAGE_PATH = re.compile(r"^/api/documents/[^/]+/image$")


def _configure_logging() -> None:
    """Uvicorn only configures its own loggers: give ours a handler so startup notes reach the platform log."""
    logger = logging.getLogger("verix")
    if not logger.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter("%(levelname)s %(name)s: %(message)s"))
        logger.addHandler(handler)
    logger.setLevel(logging.INFO)


def _sweep_stale_uploads(uploads: Path) -> None:
    """A crash can leave a plaintext temp file behind: remove the ones nobody can still be using."""
    cutoff = time.time() - STALE_UPLOAD_SECONDS
    for path in uploads.glob("*"):
        try:
            if path.is_file() and path.stat().st_mtime < cutoff:
                path.unlink()
        except OSError:
            pass


def workspace_key(token: str) -> str:
    """The database only ever sees this hash, never the cookie token."""
    return hashlib.sha256(token.encode()).hexdigest()


Section = Literal["sale", "purchase"]
Currency = Literal["INR", *sorted(CODES)]


class ProfileIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
    gstin: Annotated[str, StringConstraints(strip_whitespace=True, to_upper=True, max_length=15)] | None = None
    currency: Currency = "INR"
    year_start_month: Annotated[int, Field(ge=1, le=12)] = 4


class BusinessIn(BaseModel):
    """The only things a person may set on a document: where it belongs and what it is. Never a value read from it."""

    model_config = ConfigDict(extra="forbid")

    section: Section | None = None
    kind: DocumentKind = "invoice"
    currency: Currency | None = None


Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]


class ProductIn(BaseModel):
    """These item names are one product."""

    model_config = ConfigDict(extra="forbid")

    keys: Annotated[list[Name], Field(min_length=1, max_length=500)]
    name: Name


class ExpenseIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    date: date
    category: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60)]
    amount: Annotated[Decimal, Field(gt=0, le=10**10, decimal_places=2)]
    note: Annotated[str, StringConstraints(strip_whitespace=True, max_length=200)] = ""


class ApartIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    keys: Annotated[list[Name], Field(min_length=2, max_length=2)]


class QuestionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    question: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=300)]
    year: Annotated[int, Field(ge=1900, le=2200)] | None = None


def _is_https(request: Request) -> bool:
    forwarded = request.headers.get("x-forwarded-proto", "").split(",")[0].strip().lower()
    return request.url.scheme == "https" or forwarded == "https"


def create_app(
    data_dir: Path | None = None,
    vision: VisionProvider | None = None,
    http_client: httpx.Client | None = None,
    store: Store | None = None,
    inline_jobs: bool = False,
) -> FastAPI:
    _configure_logging()
    # VERIX_INLINE_JOBS=1: run each job inside its request (hosts such as Vercel freeze background threads)
    inline_jobs = inline_jobs or os.environ.get("VERIX_INLINE_JOBS", "").strip().lower() in ("1", "true", "yes", "on")
    data_dir = Path(data_dir or os.environ.get("VERIX_DATA_DIR", "./data"))
    uploads = data_dir / "uploads"
    uploads.mkdir(parents=True, exist_ok=True)
    if store is None:
        store = make_store(os.environ, data_dir)
    server_default = vision or make_provider(os.environ, client=http_client)

    second_engine = remote_config(os.environ)
    if second_engine is not None:  # a free host sleeps: start waking it now, not when the first page needs it
        wake(second_engine)

    app = FastAPI(title="VERIX")
    app.state.store = store
    app.state.ocr_slots = threading.BoundedSemaphore(max_ocr_jobs_from_env(os.environ))
    app.state.max_docs = max_docs_from_env(os.environ)
    app.state.max_docs_signed_in = max_docs_signed_in_from_env(os.environ)
    google = signin.config_from_env(os.environ)
    vault = store.backend.vault
    app.state.save_lock = threading.Lock()  # one process; see Known limitations for several workers
    upload_limiter = SlidingWindowLimiter(limit_from_env(os.environ))
    ip_limiter = SlidingWindowLimiter(ip_limit_from_env(os.environ))
    signin_limiter = SlidingWindowLimiter(SIGN_INS_PER_10MIN)
    question_limiter = SlidingWindowLimiter(QUESTIONS_PER_10MIN)
    trust_proxy = trust_proxy_from_env(os.environ)
    runner = JobRunner(
        store, HealLimits.from_env(os.environ), inline=inline_jobs, slots=app.state.ocr_slots, uploads=uploads,
        history_max=history_max_from_env(os.environ), authenticity=AuthenticitySettings.from_env(os.environ),
    )
    app.state.jobs = runner
    teams, trail, reviews = Teams(store), Trail(store), Reviews(store)
    runner.trail = trail
    app.router.add_event_handler("shutdown", runner.shutdown)
    _sweep_stale_uploads(uploads)
    if inline_jobs:  # tests: deterministic, finished before create_app returns
        runner.resubmit_queued()
    else:
        threading.Thread(target=runner.resubmit_queued, daemon=True, name="verix-resubmit").start()

    @app.middleware("http")
    async def workspace_and_headers(request: Request, call_next):
        token = request.cookies.get(WORKSPACE_COOKIE, "")
        minted = not _TOKEN.fullmatch(token)
        if minted:
            token = secrets.token_urlsafe(32)
        request.state.browser_workspace = workspace_key(token)
        session = signin.read_session(vault, request.cookies.get(signin.SESSION_COOKIE, ""))
        request.state.session = session
        request.state.workspace = session["workspace"] if session else request.state.browser_workspace
        try:
            settle_space(request, teams)
            permitted = request.state.role is None or allowed(
                request.state.role, request.method, request.url.path,
                lambda doc_id: owner_of(store, request.state.workspace, doc_id) == who(request),
            )
        except StorageUnavailable:  # raised here it would pass the exception handlers by
            return JSONResponse({"detail": "Storage is unavailable. Try again shortly."}, status_code=503)
        declared = request.headers.get("content-length", "")
        if (
            request.method == "POST"
            and request.url.path == "/api/documents"
            and declared.isascii()
            and declared.isdigit()
            and int(declared) > MAX_UPLOAD_BYTES + UPLOAD_OVERHEAD_BYTES
        ):  # refused before the body is read or spooled
            response = JSONResponse({"detail": "File is larger than 15 MB."}, status_code=413)
        elif not permitted:
            response = JSONResponse({"detail": "Your role in this organization does not allow this."}, status_code=403)
        else:
            response = await call_next(request)
        if minted:
            response.set_cookie(
                WORKSPACE_COOKIE, token, max_age=COOKIE_MAX_AGE, path="/",
                httponly=True, samesite="lax", secure=_is_https(request),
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

    def address_of(request: Request) -> str:
        return client_ip(
            request.client.host if request.client else None, request.headers.get("x-forwarded-for"), trust_proxy,
        )

    def is_full(request: Request) -> bool:
        limit = app.state.max_docs_signed_in if request.state.session else app.state.max_docs
        return bool(limit) and store.stats(request.state.workspace)["documents"] >= limit

    def process_bytes(
        request: Request, data: bytes, filename: str, suffix: str, provider: VisionProvider, label: str,
        section: str | None = None,
    ) -> dict:
        """The one path for uploads and samples: limits, temp file, page decode, a stored stub, then the job.

        The OCR slot taken here belongs to the job from the moment it is handed over: the job frees it when it ends.
        """
        slots: threading.BoundedSemaphore = app.state.ocr_slots
        if not slots.acquire(blocking=False):
            raise HTTPException(429, BUSY_MESSAGE, headers={"Retry-After": "5"})
        handed_over = False
        try:
            # The per-IP limit comes first: a client that sends no cookie gets a new workspace each time.
            wait = ip_limiter.hit(address_of(request))
            if wait is None:
                wait = upload_limiter.hit(request.state.workspace)
            if wait is not None:
                raise HTTPException(429, RATE_MESSAGE, headers={"Retry-After": str(wait)})
            if is_full(request):
                raise HTTPException(409, FULL_MESSAGE)
            temp = uploads / f"{uuid.uuid4().hex}{suffix}"
            temp.write_bytes(data)
            try:
                if second_engine is not None:
                    wake(second_engine)
                loaded = load_first_page(temp)
                try:
                    png = encode_page(loaded)
                except ValueError as exc:
                    raise HTTPException(500, "Could not store the page image.") from exc
                doc_id = uuid.uuid4().hex
                with app.state.save_lock:  # count and insert as one step: two uploads cannot both take the last place
                    if is_full(request):
                        raise HTTPException(409, FULL_MESSAGE)
                    stub = new_stub(doc_id, filename, section=section, content_hash=hashlib.sha256(data).hexdigest())
                    store.save(request.state.workspace, stub, png)
                if request.state.role:
                    store.save_records(request.state.workspace, "submission", [(doc_id, {"by": who(request)})])
                trail.add(request.state.workspace, who(request), "uploaded", document=doc_id, sha256=stub.content_hash)
                collector = ErrorCollector(provider, label)
                vision = None if isinstance(provider, NullVisionProvider) else collector  # none: steps logged as skipped
                handed_over = True  # submit takes over the temp file and the slot, whatever happens next
                runner.submit(request.state.workspace, doc_id, temp, vision, loaded, holds_slot=True)
            except UnsupportedDocument as exc:
                log.info("unreadable document: %s", exc)
                raise HTTPException(422, exc.public) from exc
            finally:
                if not handed_over:
                    temp.unlink(missing_ok=True)
            return {"id": doc_id, "processing": "queued"}
        finally:
            if not handed_over:
                slots.release()

    @app.exception_handler(RequestValidationError)
    def invalid_request(request: Request, exc: RequestValidationError) -> JSONResponse:
        # The default body echoes the rejected input (a note, a value): send a fixed string instead.
        return JSONResponse({"detail": "The request is not valid."}, status_code=422)

    @app.get("/api/health")
    def health() -> dict:
        run = os.environ.get("VERIX_RUN_ID")  # start.py: is this the server that was just started, or an older one?
        return {"status": "ok", "run": run} if run else {"status": "ok"}

    @app.get("/api/session")
    def get_session(request: Request) -> dict:
        session = request.state.session
        return {
            "available": google is not None, "signed_in": session is not None,
            "email": session["email"] if session else None,
            # absolute: the answer comes back to this address, and so must the cookie that belongs to it
            "sign_in_url": f"{google.public_url}/api/session/google" if google else None,
        }

    @app.delete("/api/session", status_code=204)
    def sign_out() -> Response:
        response = Response(status_code=204)
        response.delete_cookie(signin.SESSION_COOKIE, path="/")
        return response

    @app.get("/api/session/google")
    def start_sign_in(request: Request) -> Response:
        if google is None:
            raise HTTPException(404, "Sign-in is not set up on this server.")
        where, flow = signin.start(google, vault)
        response = RedirectResponse(where, status_code=302)
        response.set_cookie(
            signin.FLOW_COOKIE, flow, max_age=signin.FLOW_SECONDS, path="/api/session", httponly=True, samesite="lax",
            secure=_is_https(request),
        )
        return response

    @app.get(signin.CALLBACK)
    def finish_sign_in(request: Request, code: str = "", state: str = "", error: str = "") -> Response:
        if google is None:
            raise HTTPException(404, "Sign-in is not set up on this server.")

        def back(outcome: str = "") -> RedirectResponse:
            response = RedirectResponse(f"{google.public_url}/{outcome}#/team", status_code=302)
            response.delete_cookie(signin.FLOW_COOKIE, path="/api/session")  # one answer per sign-in
            return response

        if error:
            return back("?signin=cancelled")
        if signin_limiter.hit(address_of(request)) is not None:
            return back("?signin=failed")
        try:
            sub, email = signin.finish(
                google, vault, request.cookies.get(signin.FLOW_COOKIE, ""), code, state, http_client,
            )
        except signin.SignInFailed as exc:
            log.warning("sign-in failed: %s", exc)
            return back("?signin=failed")
        store.move(request.state.browser_workspace, signin.workspace_of(sub))
        trail.absorb(request.state.browser_workspace, signin.workspace_of(sub))
        response = back()
        response.set_cookie(
            signin.SESSION_COOKIE, signin.session_cookie(vault, sub, email), max_age=signin.SESSION_SECONDS, path="/",
            httponly=True, samesite="lax", secure=_is_https(request),
        )
        return response

    @app.post("/api/documents", status_code=202)
    def upload_document(
        request: Request,
        file: UploadFile,
        section: Annotated[Section | None, Form()] = None,
        x_vision_provider: Annotated[str | None, Header()] = None,
        x_vision_key: Annotated[str | None, Header()] = None,
        x_vision_model: Annotated[str | None, Header()] = None,
    ) -> dict:
        provider, label = choose_vision(x_vision_provider, x_vision_key, x_vision_model)
        original = Path(file.filename or "upload").name
        suffix = Path(original).suffix.lower()
        if suffix not in SUPPORTED_SUFFIXES:
            raise HTTPException(415, "Unsupported file type. Use PDF, JPG, JPEG or PNG.")
        data = file.file.read(MAX_UPLOAD_BYTES + 1)
        if len(data) > MAX_UPLOAD_BYTES:
            raise HTTPException(413, "File is larger than 15 MB.")
        return process_bytes(request, data, original, suffix, provider, label, section)

    @app.get("/api/samples")
    def list_samples() -> list[dict]:
        return [{"name": s.name, "title": s.title, "description": s.description} for s in SAMPLES]

    @app.post("/api/samples/{name}", status_code=202)
    def create_sample(
        request: Request,
        name: str,
        x_vision_provider: Annotated[str | None, Header()] = None,
        x_vision_key: Annotated[str | None, Header()] = None,
        x_vision_model: Annotated[str | None, Header()] = None,
    ) -> dict:
        provider, label = choose_vision(x_vision_provider, x_vision_key, x_vision_model)
        if name not in SAMPLE_NAMES:
            raise HTTPException(404, "Sample not found.")
        # Same path as an upload: the PNG is rendered in memory and only touches the upload temp file.
        return process_bytes(request, render_sample(name), f"sample-{name}.png", ".png", provider, label)

    @app.get("/api/documents")
    def list_documents(request: Request) -> list[DocumentSummary]:
        shown = visible(request, store)
        return [s for s in store.list(request.state.workspace) if shown(s.id)]

    @app.delete("/api/documents")
    def delete_all_documents(request: Request) -> dict:
        deleted = store.delete_all(request.state.workspace)
        trail.add(request.state.workspace, who(request), "all_deleted", detail=f"{deleted} invoice(s)")
        return {"deleted": deleted}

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
        try:
            found = store.get(request.state.workspace, doc_id)
        except StorageUnavailable:  # a damaged row can still be deleted
            found = None
        if not store.delete(request.state.workspace, doc_id):
            raise HTTPException(404, "Document not found.")
        trail.add(request.state.workspace, who(request), "deleted", document=doc_id, sha256=found.content_hash if found else None)
        return Response(status_code=204)

    @app.put("/api/documents/{doc_id}/business", status_code=204)
    def set_business(request: Request, doc_id: str, body: BusinessIn) -> Response:
        def change(result: DocumentResult) -> DocumentResult:
            if result.processing in ("queued", "running"):
                raise HTTPException(409, "This document is still being read.")
            return result.model_copy(update=body.model_dump(exclude_unset=True))

        if store.mutate(request.state.workspace, doc_id, change) is None:
            raise HTTPException(404, "Document not found.")
        return Response(status_code=204)

    @app.get("/api/business/profile")
    def get_profile(request: Request) -> dict:
        return {"profile": store.profile(request.state.workspace)}

    @app.put("/api/business/profile")
    def put_profile(request: Request, body: ProfileIn) -> dict:
        profile = {**body.model_dump(), "gstin": body.gstin or None}
        if profile["gstin"] and not check_gstin(profile["gstin"]).passed:
            raise HTTPException(422, "That GSTIN is not valid. Check its 15 characters.")
        store.save_profile(request.state.workspace, profile)
        return {"profile": profile}

    @app.get("/api/business/entries")
    def business_entries(request: Request) -> list[dict]:
        workspace = request.state.workspace
        return business.as_rows(business.judge(store.entries(workspace), store.profile(workspace)))

    Year = Annotated[int | None, Query(ge=1900, le=2200)]

    def judged_of(workspace: str) -> list[business.Judged]:
        return business.judge(store.entries(workspace), store.profile(workspace))

    @app.put("/api/business/products", status_code=204)
    def save_product(request: Request, body: ProductIn) -> Response:
        workspace = request.state.workspace
        keys = [products.key(k) for k in body.keys]
        if not all(keys):
            raise HTTPException(422, "The request is not valid.")
        write, gone = products.save(store.records(workspace, "product"), keys, body.name)
        store.save_records(workspace, "product", write)
        for record_id in gone:
            store.delete_record(workspace, "product", record_id)
        return Response(status_code=204)

    @app.delete("/api/business/products/{product_id}", status_code=204)
    def separate_product(request: Request, product_id: str) -> Response:
        """Its item names are products of their own again."""
        if not store.delete_record(request.state.workspace, "product", product_id):
            raise HTTPException(404, "Product not found.")
        return Response(status_code=204)

    @app.post("/api/business/products/apart", status_code=204)
    def keep_apart(request: Request, body: ApartIn) -> Response:
        store.save_records(request.state.workspace, "apart", [(uuid.uuid4().hex, {"keys": [products.key(k) for k in body.keys]})])
        return Response(status_code=204)

    @app.post("/api/business/import")
    def import_spreadsheet(request: Request, file: UploadFile, section: Annotated[Section, Form()]) -> dict:
        """The invoices of an Excel or CSV file, stored as ordinary documents. Running the same file again adds nothing."""
        workspace = request.state.workspace
        original = Path(file.filename or "import").name[:120]
        suffix = Path(original).suffix.lower()
        if suffix not in spreadsheet.SUFFIXES:
            raise HTTPException(415, "Use an Excel file (.xlsx) or a CSV file.")
        data = file.file.read(MAX_IMPORT_BYTES + 1)
        if len(data) > MAX_IMPORT_BYTES:
            raise HTTPException(413, "A spreadsheet can be at most 5 MB.")
        wait = ip_limiter.hit(address_of(request)) or upload_limiter.hit(workspace)
        if wait is not None:
            raise HTTPException(429, RATE_MESSAGE, headers={"Retry-After": str(wait)})
        profile = {**business.DEFAULT_PROFILE, **(store.profile(workspace) or {})}
        now = datetime.now(timezone.utc)
        try:
            found, skipped = spreadsheet.read(
                data, original, suffix, section, profile["name"], profile["currency"], now.date(), iso_utc(now))
        except spreadsheet.SpreadsheetError as exc:
            raise HTTPException(422, str(exc)) from exc
        with app.state.save_lock:
            stored = store.entries(workspace)
            have = {e.content_hash for e in stored}
            new = [d for d in found if d.content_hash not in have]
            limit = app.state.max_docs_signed_in if request.state.session else app.state.max_docs
            if limit and len(stored) + len(new) > limit:
                raise HTTPException(409, FULL_MESSAGE)
            if new:
                store.save_many(workspace, [(d, b"") for d in new])
        return {"added": len(new), "already": len(found) - len(new), "skipped": skipped[:100], "skipped_count": len(skipped)}

    def profit_of(workspace: str, year: int | None) -> dict:
        return profit.build(
            judged_of(workspace), products.Catalogue(store.records(workspace, "product")), store.records(workspace, "expense"),
            store.profile(workspace), year, date.today())

    @app.get("/api/business/profit")
    def business_profit(request: Request, year: Year = None) -> dict:
        """The statement, with the names VERIX asks about (`same`) and the ones the person joined (`joined`)."""
        workspace = request.state.workspace
        judged, made = judged_of(workspace), profit_of(workspace, year)
        rows = products.overview(judged, products.Catalogue(store.records(workspace, "product")))
        apart = {frozenset(d["keys"]) for _, d in store.records(workspace, "apart")}
        return {
            **made, "left_out": sum(j.reason is not None for j in business.invoices_of(judged, store.profile(workspace), made["year"])),
            "same": products.pairs(rows, apart, embed_names),
            "joined": [{"id": r["id"], "name": r["name"], "names": [n["name"] for n in r["names"]]} for r in rows if r["id"] and len(r["names"]) > 1],
        }

    @app.get("/api/business/profit/export")
    def export_profit(request: Request, year: Year = None, format: str = "pdf") -> Response:
        if format not in ("pdf", "csv"):
            raise HTTPException(400, "Unknown format. Use pdf or csv.")
        made = profit_of(request.state.workspace, year)
        body: bytes | str = (business_export.profit_to_csv(made) if format == "csv"
                             else business_export.profit_to_pdf(made, datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")))
        name = f"verix-profit-and-loss-{made['label']}.{format}"
        return Response(body, media_type=EXPORT_FORMATS[format], headers={"Content-Disposition": f'attachment; filename="{name}"'})

    def insights_of(workspace: str, year: int | None) -> tuple[dict, dict, list[dict]]:
        entries, who, today = store.entries(workspace), store.profile(workspace), date.today()
        report = business.build_report(entries, who, year, today)
        made = profit_of(workspace, report["year"])
        return report, made, insights.explain(business.judge(entries, who), report, made)

    def year_of_question(judged: list[business.Judged], question: str, profile: dict) -> int | None:
        start = profile["year_start_month"]
        return dossier.year_asked(question, sorted({business._year_of(j.entry.date, start) for j in judged if j.reason is None}), start)

    def records_for(workspace: str, question: str, year: int | None) -> tuple[str, set[str], list[business.Judged]]:
        """Everything of this workspace the assistant reads for one question. Nothing here takes an id from outside."""
        profile = {**business.DEFAULT_PROFILE, **(store.profile(workspace) or {})}
        start = profile["year_start_month"]
        entries = store.entries(workspace)
        judged = business.judge(entries, profile)
        report, made, sentences = insights_of(workspace, year or year_of_question(judged, question, profile))
        before = business.build_report(entries, profile, report["year"] - 1, date.today())
        catalogue = products.Catalogue(store.records(workspace, "product"))
        ids = dossier.about(question, judged)
        details = [d for i in ids if (d := store.get(workspace, i)) is not None]
        found = search.find(store, workspace, entries, question)["ids"] if len(entries) > 200 else []
        text, names = dossier.write(
            judged, profile, made, products.overview(judged, catalogue), [e for _, e in store.records(workspace, "expense")],
            store.stats(workspace), {s.id: (s.healed + s.filled, s.not_recoverable) for s in store.list(workspace)}, details, [*ids, *found])
        customers = dossier.parties(judged, "sale", start).get(report["year"], [])
        given = assistant.figures(report, before, made, sentences, customers, dossier.months_asked(question))
        return f"{given}\n{text}", names, judged

    def writer(provider: VisionProvider) -> assistant.Ask | None:
        if not llm.usable(provider):
            return None
        return lambda system, user: llm.ask(provider, system, user, http_client)

    def count_question(request: Request) -> None:
        wait = question_limiter.hit(request.state.workspace) or ip_limiter.hit(address_of(request))
        if wait is not None:
            raise HTTPException(429, "Too many questions. Wait a few minutes and try again.", headers={"Retry-After": str(wait)})

    @app.get("/api/business/insights")
    def business_insights(request: Request, year: Year = None) -> dict:
        report, _, sentences = insights_of(request.state.workspace, year)
        return {"label": report["label"], "sentences": sentences}

    @app.post("/api/business/ask")
    def ask_about_business(
        request: Request, body: QuestionIn,
        x_vision_provider: Annotated[str | None, Header()] = None,
        x_vision_key: Annotated[str | None, Header()] = None,
        x_vision_model: Annotated[str | None, Header()] = None,
    ) -> dict:
        """`answer` by the AI when there is a key; otherwise, or when it fails, `facts` from the records by code."""
        ask = writer(choose_vision(x_vision_provider, x_vision_key, x_vision_model)[0])
        count_question(request)
        workspace = request.state.workspace
        result: dict = {"answer": None, "problem": None}
        if ask is not None:
            given, names, judged = records_for(workspace, body.question, body.year)
            result = assistant.about_business(body.question, given, ask, names)
        facts: list[str] = []
        if result["answer"] is None:
            profile = {**business.DEFAULT_PROFILE, **(store.profile(workspace) or {})}
            judged = judged_of(workspace)
            report, made, _ = insights_of(workspace, body.year or year_of_question(judged, body.question, profile))
            facts = direct.answer(body.question, judged, report, made, profile)
        spoken_of = dossier.named_in(result["answer"] or f"{body.question} {' '.join(facts)}", judged)
        return {**result, "needs_key": ask is None, "facts": facts, "entries": business.as_rows(spoken_of[:10])}

    @app.post("/api/gst/ask")
    def ask_about_gst(
        request: Request, body: QuestionIn,
        x_vision_provider: Annotated[str | None, Header()] = None,
        x_vision_key: Annotated[str | None, Header()] = None,
        x_vision_model: Annotated[str | None, Header()] = None,
    ) -> dict:
        ask = writer(choose_vision(x_vision_provider, x_vision_key, x_vision_model)[0])
        count_question(request)
        return {**assistant.about_gst(body.question, gst.search(body.question), ask), "needs_key": ask is None}

    @app.post("/api/business/search")
    def search_invoices(request: Request, body: QuestionIn) -> dict:
        count_question(request)
        workspace = request.state.workspace
        judged = judged_of(workspace)
        found = search.find(store, workspace, [j.entry for j in judged], body.question)
        rows = {r["id"]: r for r in business.as_rows(judged)}
        return {"entries": [rows[i] for i in found["ids"]], "by_meaning": found["by_meaning"], "pending": found["pending"]}

    @app.get("/api/business/expenses")
    def list_expenses(request: Request) -> list[dict]:
        found = [{"id": i, **d} for i, d in store.records(request.state.workspace, "expense")]
        return sorted(found, key=lambda e: (e["date"], e["id"]), reverse=True)

    @app.post("/api/business/expenses", status_code=201)
    def add_expense(request: Request, body: ExpenseIn) -> dict:
        workspace = request.state.workspace
        if len(store.records(workspace, "expense")) >= MAX_EXPENSES:
            raise HTTPException(409, "There is no room for more expenses. Delete some old ones.")
        record_id = uuid.uuid4().hex
        data = {**body.model_dump(mode="json"), "amount": f"{body.amount:.2f}"}
        store.save_records(workspace, "expense", [(record_id, data)])
        return {"id": record_id, **data}

    @app.delete("/api/business/expenses/{expense_id}", status_code=204)
    def delete_expense(request: Request, expense_id: str) -> Response:
        if not store.delete_record(request.state.workspace, "expense", expense_id):
            raise HTTPException(404, "Expense not found.")
        return Response(status_code=204)

    @app.get("/api/business/report")
    def business_report(request: Request, year: Year = None) -> dict:
        workspace = request.state.workspace
        return business.build_report(store.entries(workspace), store.profile(workspace), year, date.today())

    @app.get("/api/business/report/export")
    def export_business_report(request: Request, year: Year = None, format: str = "pdf") -> Response:
        if format not in ("pdf", "csv"):
            raise HTTPException(400, "Unknown format. Use pdf or csv.")
        workspace = request.state.workspace
        entries, profile = store.entries(workspace), store.profile(workspace)
        report = business.build_report(entries, profile, year, date.today())
        if format == "pdf":
            stem = "verix-business"
            body: bytes | str = business_export.to_pdf(report, datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"))
        else:
            stem = "verix-invoices"
            body = business_export.to_csv(business.judge(entries, profile), profile, report["year"])
        name = f"{stem}-{report['label']}.{format}"
        return Response(body, media_type=EXPORT_FORMATS[format], headers={"Content-Disposition": f'attachment; filename="{name}"'})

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

    def load_authenticity(workspace: str, doc_id: str) -> Authenticity:
        data = store.record(workspace, "authenticity", doc_id)
        if data is None:
            raise HTTPException(404, "This document has no authenticity check. Upload the original file again to have it checked.")
        try:
            return described(Authenticity.model_validate(data))
        except ValueError as exc:  # pydantic.ValidationError
            raise StorageUnavailable("Stored report could not be loaded") from exc

    @app.get("/api/authenticity")
    def list_authenticity(request: Request) -> list[dict]:
        """One line per checked invoice, for the history, the library and the dashboard: every figure there is counted from these."""
        workspace, shown = request.state.workspace, visible(request, store)
        keep = ("verdict", "headline", "risk_points", "analysed_at")
        entries, decided = {e.id: e for e in store.entries(workspace)}, reviews.statuses(workspace)
        sent = {i: d.get("by") for i, d in store.records(workspace, "submission")}
        rows = []
        for i, d in store.records(workspace, "authenticity"):
            entry = entries.get(i)
            if entry is None or not shown(i):
                continue
            rows.append({
                "id": i, **{k: d.get(k) for k in keep}, "filename": entry.filename, "created_at": entry.created_at, "number": entry.number,
                "seller": entry.seller, "total": entry.total, "currency": entry.currency, "review": decided.get(i, "none"), "sent_by": sent.get(i),
            })
        return rows

    @app.get("/api/documents/{doc_id}/authenticity")
    def get_authenticity(request: Request, doc_id: str) -> Authenticity:
        return load_authenticity(request.state.workspace, doc_id)

    def render_report(workspace: str, result: DocumentResult, report: Authenticity) -> tuple[bytes, dict[str, bytes]]:
        pictures = {k: base64.b64decode(v) for k, v in (store.record(workspace, "evidence", result.id) or {}).items()}
        entries = [e.model_dump() for e in reviews.get(workspace, result.id).entries]
        return render_authenticity(report, result, store.image_bytes(workspace, result.id), pictures, entries), pictures

    register_team(app, store, teams, trail, reviews, load_authenticity, render_report, _is_https)

    @app.get("/api/status")
    def service_status() -> dict:
        """Which optional parts this server has. A part that is missing shows as "Not available" in every result."""
        return {"parts": runner.authenticity.parts()}

    @app.get("/api/documents/{doc_id}/authenticity/report")
    def authenticity_report(request: Request, doc_id: str) -> Response:
        workspace = request.state.workspace
        report = load_authenticity(workspace, doc_id)
        result = store.get(workspace, doc_id)
        if result is None:
            raise HTTPException(404, "Document not found.")
        body, _ = render_report(workspace, result, report)
        trail.add(workspace, who(request), "report_downloaded", document=doc_id, sha256=result.content_hash)
        return Response(content=body, media_type="application/pdf", headers={
            "Content-Disposition": f'attachment; filename="verix-authenticity-{doc_id[:8]}.pdf"',
        })

    @app.get("/api/documents/{doc_id}/evidence/{name}")
    def get_evidence(request: Request, doc_id: str, name: Literal["earlier", "recompression", "detector"]) -> Response:
        raw = (store.record(request.state.workspace, "evidence", doc_id) or {}).get(name)
        if raw is None:
            raise HTTPException(404, "Picture not found.")
        return Response(content=base64.b64decode(raw), media_type="image/jpeg")

    @app.get("/api/documents/{doc_id}/image")
    def get_image(request: Request, doc_id: str) -> Response:
        png = store.image_bytes(request.state.workspace, doc_id)
        if not png:  # none, or an invoice that came from a spreadsheet
            raise HTTPException(404, "Image not found.")
        return Response(content=png, media_type="image/png")

    return app
