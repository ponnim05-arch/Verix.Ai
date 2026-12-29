"""Background jobs: one upload = one job that reads and heals a stored stub document, and the retry that
follows when a related document arrives.

The request stores a stub (`processing="queued"`, no fields) and hands the job everything it needs in a closure:
the temporary file, the decoded page and the per-request vision provider, which is therefore never stored.
The job moves the document to `running`, writes progress events through `Store.mutate` (so a GET shows the steps
live), stores the healed result (keeping the live timeline and closing it with the rule lines) and ends `done`, or
`failed` with a fixed-string warning. A re-queued row that already has fields (stored by an older version)
is healed in place from its stored page: its readings, attempts, recovery events and timeline are kept and appended to. Nothing
the job does can leave a document `running`: every step is wrapped, including loading the history.

Jobs run on daemon threads (a stopped process leaves its documents `queued`/`running`; the next start resubmits
them from the stored page image, without a vision key). Threads and the in-process claim set only protect ONE
process: with several workers on one database two of them can pick up the same interrupted document.
"""

import base64
import logging
import threading
import time
import uuid
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path

import cv2
import numpy as np

from app.events import MAX_EVENTS, append_event, closing_events, iso_utc
from app.db import Store
from app.forensics import run as forensics
from app.forensics.fusion import LABELS as VERDICTS
from app.heal import HealLimits, heal_document
from app.history import FILLABLE, load_history
from app.loader import LoadedPage, load_first_page
from app.ocr import Word
from app.pipeline import OcrUnavailable, run_document
from app.recovery import VisionProvider
from app.schema import DocumentResult, Event, FieldStatus
from app.vision import ErrorCollector

log = logging.getLogger("verix.jobs")

FAILED_WARNING = "Processing failed. The document could not be read."
OCR_UNAVAILABLE_WARNING = "Text recognition is unavailable on the server."
HISTORY_WARNING = "Earlier documents could not be consulted, so nothing was filled from history."
# The parts of the check, written as each one really starts. The web page shows its stages from these lines (frontend/src/lib/progress.ts).
STAGES = {
    "structure": "Examining the PDF and image structure", "manipulation": "Looking for signs of editing", "consistency": "Checking that the invoice agrees with itself",
    "gst_qr": "Checking the GST number and QR code", "report": "Preparing the report",
}
AUTHENTICITY_WARNING = "The authenticity check could not be completed for this document."
RETRY_MESSAGE = "Retried automatically after a related document arrived"
RETRY_LIMIT = 20  # documents looked at per arrival
FLUSH_SECONDS = 0.3  # progress is written at most this often (and when this many events are waiting)
FLUSH_EVENTS = 20
STALE_UPLOAD_SECONDS = 3600


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def new_stub(
    doc_id: str, filename: str, now: datetime | None = None, *, section: str | None = None, content_hash: str | None = None,
) -> DocumentResult:
    """What the request stores before the job starts: the name, no fields yet."""
    event = Event(at=iso_utc(now or utcnow()), kind="upload", message="Document uploaded and queued for reading")
    return DocumentResult(
        id=doc_id, filename=filename, fields=[], rule_results=[], processing="queued", events=[event],
        section=section, content_hash=content_hash,
    )


class _Progress:
    """Buffers the healer's events and writes them to the stored document in small batches."""

    def __init__(self, store: Store, workspace: str, doc_id: str, clock: Callable[[], float] = time.monotonic):
        self._store, self._workspace, self._doc_id, self._clock = store, workspace, doc_id, clock
        self._buffer: list[Event] = []
        self._lock = threading.Lock()
        self._last = float("-inf")  # the first event is written at once

    def push(self, event: Event) -> None:
        with self._lock:
            self._buffer.append(event)
            due = len(self._buffer) >= FLUSH_EVENTS or self._clock() - self._last >= FLUSH_SECONDS
        if due:
            self.flush()

    def flush(self) -> None:
        with self._lock:
            batch, self._buffer = self._buffer, []
            self._last = self._clock()
        if not batch:
            return

        def add(result: DocumentResult) -> DocumentResult:
            for event in batch:
                if len(result.events) >= MAX_EVENTS:
                    break
                append_event(result, event)
            return result

        try:
            self._store.mutate(self._workspace, self._doc_id, add)
        except Exception as exc:  # a progress line is never worth failing the job
            log.warning("could not write job progress: %s", type(exc).__name__)


class JobRunner:
    def __init__(
        self,
        store: Store,
        limits: HealLimits,
        *,
        inline: bool,
        slots: threading.BoundedSemaphore,
        uploads: Path,
        history_max: int,
        now: Callable[[], datetime] = utcnow,
        authenticity: forensics.Settings | None = None,
    ):
        self.authenticity = authenticity or forensics.Settings()
        self.store, self.limits, self.inline, self.slots = store, limits, inline, slots
        self.uploads, self.history_max, self.now = Path(uploads), history_max, now
        self.trail = None  # an app.audit.Trail, set by the server
        self._active: set[str] = set()
        self._lock = threading.Lock()
        self._stopping = threading.Event()

    # --- one document at a time

    def claim(self, doc_id: str) -> bool:
        """True when this thread may work on the document; False when another thread already is."""
        with self._lock:
            if doc_id in self._active:
                return False
            self._active.add(doc_id)
            return True

    def release(self, doc_id: str) -> None:
        with self._lock:
            self._active.discard(doc_id)

    def active(self, doc_id: str) -> bool:
        with self._lock:
            return doc_id in self._active

    def shutdown(self) -> None:
        """Stop starting new work (a running job is a daemon thread and ends with the process)."""
        self._stopping.set()

    # --- submitting

    def submit(
        self, workspace: str, doc_id: str, path: Path, vision: VisionProvider | None,
        loaded: LoadedPage | None = None, *, holds_slot: bool = False,
    ) -> None:
        """Run the job for the stored stub `doc_id`. Takes over `path` (deleted afterwards) and, when `holds_slot`,
        the OCR slot the request acquired. Never raises: a job that cannot start is marked `failed`."""
        args = (workspace, doc_id, path, vision, loaded, holds_slot)
        if self.inline:
            self._execute(*args)
            return
        try:
            threading.Thread(target=self._execute, args=args, daemon=True, name=f"verix-job-{doc_id[:8]}").start()
        except Exception as exc:  # e.g. no thread could be started
            log.error("could not start a job: %s", type(exc).__name__)
            if holds_slot:
                self.slots.release()
            path.unlink(missing_ok=True)
            self._fail(workspace, doc_id, FAILED_WARNING)

    def resubmit_queued(self) -> None:
        """Run the stored documents whose job never finished (interrupted jobs, documents migrated from the review
        version). One at a time, from the stored page image, without a vision key."""
        try:
            rows = self.store.iter_queued()
        except Exception as exc:
            log.error("could not list queued documents: %s", type(exc).__name__)
            return
        for workspace, doc_id in rows:
            if self._stopping.is_set():
                return
            if self.active(doc_id):
                continue
            try:
                png = self.store.image_bytes(workspace, doc_id)
                if png is None:  # nothing to read it from: it would stay queued for ever
                    self._fail(workspace, doc_id, FAILED_WARNING)
                    continue
                temp = self.uploads / f"{uuid.uuid4().hex}.png"
                temp.write_bytes(png)
            except Exception as exc:
                log.error("could not resubmit a queued document: %s", type(exc).__name__)
                self._fail(workspace, doc_id, FAILED_WARNING)
                continue
            self._execute(workspace, doc_id, temp, None, None, False, original=False)  # the stored page, not the upload

    # --- the job

    def _execute(
        self, workspace: str, doc_id: str, path: Path, vision: VisionProvider | None,
        loaded: LoadedPage | None, holds_slot: bool, original: bool = True,
    ) -> None:
        try:
            if not self.claim(doc_id):
                return
            try:
                if not holds_slot:
                    self.slots.acquire()
                    holds_slot = True
                self._run(workspace, doc_id, path, vision, loaded, original)
            finally:
                self.release(doc_id)
        except BaseException as exc:  # nothing may escape a job thread, and the document is not left running
            log.error("job crashed: %s", type(exc).__name__)
            try:
                self._fail(workspace, doc_id, FAILED_WARNING, unfinished_only=True)
            except BaseException:
                pass
        finally:
            if holds_slot:
                self.slots.release()
            path.unlink(missing_ok=True)

    def _run(
        self, workspace: str, doc_id: str, path: Path, vision: VisionProvider | None, loaded: LoadedPage | None, original: bool,
    ) -> None:
        extra_warnings: list[str] = []
        read: list[list[Word] | None] = [[], None]  # what OCR read, and the PDF's own text
        progress = _Progress(self.store, workspace, doc_id)
        try:
            def start(result: DocumentResult) -> DocumentResult:
                result.processing = "running"
                append_event(result, Event(at=iso_utc(self.now()), kind="ocr", message="Reading the page"))
                return result

            started = self.store.mutate(workspace, doc_id, start)
            if started is None:
                return  # deleted while queued
            try:
                history = load_history(self.store, workspace, doc_id, self.history_max) if self.history_max else []
            except Exception as exc:
                log.warning("history unavailable for a job: %s", type(exc).__name__)
                history = None
                extra_warnings.append(HISTORY_WARNING)
            if started.fields:
                # a result stored by an earlier version and re-queued: heal it IN PLACE. Its readings, attempts,
                # recovery events and timeline stay; this run only appends (a fresh read would replace them).
                image = (loaded or load_first_page(path)).image
                result = heal_document(
                    started, image, vision=vision, history=history, limits=self.limits, now=self.now,
                    progress=progress.push,
                )
            else:
                loaded = loaded or load_first_page(path)
                result, _ = run_document(
                    path, vision=vision, history=history, limits=self.limits, progress=progress.push, loaded=loaded,
                    on_words=lambda words, layer: read.__setitem__(slice(None), [words, layer]),
                )
                result.id, result.filename, result.content_hash = doc_id, started.filename, started.content_hash
                extra_warnings += self._authenticity(workspace, result, path if original else None, loaded, read, progress)
            progress.flush()
            extra_warnings += getattr(vision, "errors", []) if isinstance(vision, ErrorCollector) else []

            def finish(stored: DocumentResult) -> DocumentResult:
                result.id, result.filename, result.processing = doc_id, stored.filename, "done"
                result.section, result.content_hash = stored.section, stored.content_hash
                result.warnings = list(result.warnings) + extra_warnings
                # the live timeline (upload, page reading, every healing step in the healer's words) is kept and
                # closed with the rule lines and the counts; it is never rebuilt from the attempts
                closing = closing_events(result, self.now())
                result.events = list(stored.events)[: MAX_EVENTS - len(closing)] + closing
                return result

            if self.store.mutate(workspace, doc_id, finish) is None:  # deleted meanwhile: leave nothing of it behind
                for kind in ("authenticity", "evidence"):
                    self.store.delete_record(workspace, kind, doc_id)
                return
        except OcrUnavailable as exc:
            log.error("OCR unavailable: %s", exc)
            self._fail(workspace, doc_id, OCR_UNAVAILABLE_WARNING)
            return
        except Exception as exc:  # class only: a message can carry a path or, in principle, a key
            log.error("job failed: %s", type(exc).__name__)
            self._fail(workspace, doc_id, FAILED_WARNING)
            return
        try:
            retry_related(
                self.store, workspace, doc_id, limits=self.limits, history_max=self.history_max, now=self.now,
                claim=self.claim, release=self.release, stopping=self._stopping.is_set,
            )
        except Exception as exc:
            log.warning("related-document retry failed: %s", type(exc).__name__)

    def _authenticity(
        self, workspace: str, result: DocumentResult, path: Path | None, loaded: LoadedPage, read: list, progress: _Progress,
    ) -> list[str]:
        """Look for tampering on the original upload, before it is deleted, and store the report. Returns the warnings for the
        document: when this fails the invoice is still read, but never shown as checked."""
        words, layer = read

        def stage(name: str) -> None:
            progress.push(Event(at=iso_utc(self.now()), kind="rule", message=STAGES[name]))
            progress.flush()  # the web page moves on with this line

        try:
            try:
                others = self.store.entries(workspace)
            except Exception as exc:
                log.warning("earlier documents unavailable for the authenticity check: %s", type(exc).__name__)
                others = []
            report, pictures = forensics.analyse(
                path.read_bytes() if path else None, result.filename, result, loaded=loaded, words=words, layer=layer,
                others=others, settings=self.authenticity, now=self.now(), stage=stage,
            )
            stage("report")
            for check in report.checks:
                if check.summary == forensics.BROKEN:
                    progress.push(Event(at=iso_utc(self.now()), kind="rule", message=f"{check.label}: this check failed. The other checks went on."))
            if pictures:
                images = {name: base64.b64encode(raw).decode() for name, raw in pictures.items()}
                self.store.save_records(workspace, "evidence", [(result.id, images)])
            self.store.save_records(workspace, "authenticity", [(result.id, report.model_dump(mode="json"))])
        except Exception as exc:  # the class only: a message can carry text of the invoice
            log.error("authenticity check failed: %s", type(exc).__name__)
            self._note(workspace, "check_failed", result)
            return [AUTHENTICITY_WARNING]
        self._note(workspace, "checked", result, VERDICTS[report.verdict])
        progress.push(Event(at=iso_utc(self.now()), kind="rule", message=f"Authenticity check -> {VERDICTS[report.verdict]}"))
        return []

    def _note(self, workspace: str, action: str, result: DocumentResult, detail: str = "") -> None:
        """A line in the audit trail. A trail that cannot be written does not stop the check."""
        if self.trail is None:
            return
        try:
            self.trail.add(workspace, "VERIX", action, document=result.id, sha256=result.content_hash, detail=detail)
        except Exception as exc:
            log.warning("could not write the audit trail: %s", type(exc).__name__)

    def _fail(self, workspace: str, doc_id: str, warning: str, unfinished_only: bool = False) -> None:
        """Mark the document failed, even when its stored result can no longer be read. `unfinished_only`: leave a
        document that already finished as it is."""

        def mark(result: DocumentResult) -> DocumentResult:
            if unfinished_only and result.processing not in ("queued", "running"):
                return result
            result.processing, result.warnings = "failed", [warning]
            append_event(result, Event(at=iso_utc(self.now()), kind="rule", message=warning))
            return result

        try:
            if self.store.mutate(workspace, doc_id, mark) is not None:
                return
        except Exception:
            pass
        try:  # a corrupted row: replace it with a failed stub (its page image is kept)
            name = next((s.filename for s in self.store.list(workspace) if s.id == doc_id), "document")
            stub = DocumentResult(id=doc_id, filename=name, fields=[], rule_results=[], processing="failed", warnings=[warning])
            self.store.update(workspace, stub)
        except Exception as exc:
            log.error("could not mark a job failed: %s", type(exc).__name__)


def retry_related(
    store: Store,
    workspace: str,
    new_doc_id: str,
    *,
    limits: HealLimits,
    history_max: int,
    now: Callable[[], datetime] = utcnow,
    claim: Callable[[str], bool] = lambda doc_id: True,
    release: Callable[[str], None] = lambda doc_id: None,
    stopping: Callable[[], bool] = lambda: False,
) -> int:
    """After `new_doc_id` finished, give the OTHER finished documents of the SAME workspace that still have a
    `not_recoverable` vendor/customer detail another chance with the derive and history strategies only (nothing
    is re-read). At most RETRY_LIMIT (the newest) documents are looked at, so older ones wait for a later arrival; a document is saved only when a field really
    changed, so a repeat changes nothing. A retry never starts another retry. Returns how many documents changed."""
    candidates = [
        s for s in store.list(workspace)
        if s.id != new_doc_id and s.processing == "done" and s.not_recoverable > 0
    ][:RETRY_LIMIT]
    changed = 0
    for summary in candidates:
        if stopping():
            break
        if not claim(summary.id):
            continue  # its own job is running
        try:
            changed += _retry_one(store, workspace, summary.id, limits, history_max, now)
        except Exception as exc:
            log.warning("could not retry a document: %s", type(exc).__name__)
        finally:
            release(summary.id)
    return changed


def _retry_one(store: Store, workspace: str, doc_id: str, limits: HealLimits, history_max: int, now: Callable[[], datetime]) -> int:
    stored = store.get(workspace, doc_id)
    if stored is None or stored.processing != "done":
        return 0
    if not any(f.status == FieldStatus.NOT_RECOVERABLE and f.field in FILLABLE for f in stored.fields):
        return 0
    history = load_history(store, workspace, doc_id, history_max) if history_max else []
    png = store.image_bytes(workspace, doc_id)
    if not history or not png:
        return 0
    image = cv2.imdecode(np.frombuffer(png, np.uint8), cv2.IMREAD_COLOR)
    if image is None:
        return 0
    steps: list[Event] = []
    healed = heal_document(
        stored, image, vision=None, history=history, limits=limits, now=now, progress=steps.append, rereads=False,
    )
    if {f.field: f.status for f in healed.fields} == {f.field: f.status for f in stored.fields}:
        return 0  # nothing changed: leave the document exactly as it is
    applied = [False]

    def apply(current: DocumentResult) -> DocumentResult:
        if current.processing != "done" or current.fields != stored.fields:
            return current  # it changed since it was read: the next arrival retries it
        healed.events = list(current.events)
        healed.section, healed.kind, healed.currency = current.section, current.kind, current.currency
        for event in [Event(at=iso_utc(now()), kind="recovery", message=RETRY_MESSAGE), *steps]:
            if len(healed.events) < MAX_EVENTS:
                append_event(healed, event)
        applied[0] = True
        return healed

    store.mutate(workspace, doc_id, apply)
    return int(applied[0])
