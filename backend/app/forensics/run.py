"""Run every check on one upload and put the report together. Called by the job, while the original file still exists."""

import logging
import os
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timezone

import cv2
import numpy as np
import pymupdf

from app.business import Entry
from app.events import iso_utc
from app.forensics import codes, content, fusion, gstin, image_forensics, intake, pdf_forensics, signature
from app.forensics import detector as tamper
from app.forensics.model import Authenticity, FileFacts, Outcome, Picture
from app.loader import LoadedPage
from app.ocr import Word
from app.schema import DocumentResult, FieldStatus

log = logging.getLogger("verix.forensics")
GONE = "The original file was no longer available, so this could not be checked."
BROKEN = "This check failed while running, so it says nothing about the invoice."
LIMITS = [
    "This is evidence for a person to weigh, not proof and not legal advice.",
    "An invoice made from scratch with correct sums leaves no trace of editing. Only a signature or an official register can expose it.",
    "Pictures sent through chat apps are shrunk and recompressed, which removes most traces. Ask for the original file.",
    "VERIX cannot tell reliably whether a picture was made by an AI, and does not claim to.",
]
PDF_CHECKS = ("pdf_history", "pdf_overlay", "pdf_annotations", "pdf_fonts", "pdf_signature", "pdf_embedded_data")
PIXEL_CHECKS = ("image_ink", "image_paper", "image_copy")
IMAGE_CHECKS = (*PIXEL_CHECKS, "image_detector")
MAX_SCANNED_PAGES = 2
MAX_SCAN_PIXELS = 36_000_000  # an A4 page at 600 dpi


@dataclass
class Settings:
    irp_keys: list = field(default_factory=list)
    registry: gstin.Registry | None = None
    detector: tamper.Detector | None = None

    @classmethod
    def from_env(cls, env=os.environ) -> "Settings":
        model = env.get("VERIX_TAMPER_MODEL")
        return cls(irp_keys=codes.load_keys(env.get("VERIX_IRP_CERTS") or None), detector=tamper.Detector(model) if model else None)


class _Checks:
    """Collects outcomes. A check that raises is reported as not run, never as passed, and does not stop the others."""

    def __init__(self) -> None:
        self.outcomes: list[Outcome] = []

    def add(self, *outcomes: Outcome) -> None:
        self.outcomes += outcomes

    def run(self, ids: tuple[str, ...], work: Callable[[], object]) -> None:
        try:
            made = work()
            self.add(*(made if isinstance(made, (list, tuple)) else [made]))
        except Exception as exc:  # the class only: a message can carry text of the invoice
            log.warning("authenticity check %s failed: %s", ids[0], type(exc).__name__)
            self.add(*(Outcome(i, "not_run", BROKEN) for i in ids))


def _jpeg(image: np.ndarray, side: int = 1200) -> bytes:
    scale = min(1.0, side / max(image.shape[:2]))
    if scale < 1:
        image = cv2.resize(image, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    ok, out = cv2.imencode(".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, 82])
    if not ok:
        raise ValueError("cannot encode a picture")
    return out.tobytes()


def _earlier_page(data: bytes, end: int, index: int) -> bytes:
    with pymupdf.open(stream=data[:end], filetype="pdf") as doc:
        pix = doc[index].get_pixmap(dpi=110, colorspace=pymupdf.csRGB, alpha=False)
        return _jpeg(np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.width, 3)[:, :, ::-1])


def _scan_of(doc: pymupdf.Document, page: pymupdf.Page) -> np.ndarray | None:
    """The picture that fills a scanned page, as it is stored in the PDF (not a new rendering of it)."""
    best = max(page.get_image_info(xrefs=True), key=lambda i: pymupdf.Rect(i["bbox"]).get_area(), default=None)
    if best is None or not best.get("xref") or pymupdf.Rect(best["bbox"]).get_area() < 0.5 * page.rect.get_area():
        return None
    if best["width"] * best["height"] > MAX_SCAN_PIXELS:  # a small file can hold a picture that fills the memory
        raise ValueError("the scan inside the PDF is too large")
    return cv2.imdecode(np.frombuffer(doc.extract_image(best["xref"])["image"], np.uint8), cv2.IMREAD_COLOR)


def _pdf(
    data: bytes, loaded: LoadedPage | None, words: list[Word], checks: _Checks, facts: FileFacts, pictures: dict, settings: Settings,
) -> bool:
    """The PDF checks. Returns True when the page's text comes from the file itself and not from OCR."""
    with pymupdf.open(stream=data, filetype="pdf") as doc:
        facts.pages = doc.page_count
        place = pdf_forensics.Placer(doc, loaded)
        pages = pdf_forensics.pages_to_check(doc)
        views = [pdf_forensics.view(doc[i]) for i in pages]
        digital = sum(len(v.visible) for v in views) >= 15
        facts.kind = "digital_pdf" if digital else "scanned_pdf"

        def maker() -> Outcome:
            found, outcome = pdf_forensics.producer(doc)
            facts.facts.update(found)
            return outcome

        def notes_and_covers() -> list[Outcome]:
            notes, boxes = pdf_forensics.annotations(doc, pages, views, place)
            return [notes, pdf_forensics.overlays(views, place, boxes)]

        def past() -> Outcome:
            outcome, changed = pdf_forensics.history(data, place)
            if changed:
                pictures["earlier"] = (
                    Picture(name="earlier", title=f"Page {changed[1] + 1} as an earlier version of the file shows it",
                            note="Taken from the uploaded file itself: the older version was still stored inside it."),
                    _earlier_page(data, *changed),
                )
            return outcome

        checks.run(("pdf_history",), past)
        checks.run(("pdf_annotations", "pdf_overlay"), notes_and_covers)
        checks.run(("pdf_fonts",), lambda: pdf_forensics.fonts(doc, pages, views, place))
        checks.run(("pdf_signature",), lambda: signature.check(data))
        checks.run(("pdf_embedded_data",), lambda: pdf_forensics.embedded_data(doc, views, len(pages) == doc.page_count, place))
        checks.run(("image_editor",), maker)
        if digital:
            why = "The page is drawn text, not a photo or scan."
            checks.add(*(Outcome(i, "not_applicable", why) for i in IMAGE_CHECKS))
        else:
            scans = _scans_in(doc, loaded)
            checks.run(PIXEL_CHECKS, lambda: _scans(scans, words))
            checks.run(("image_detector",), lambda: _detect(scans[:1], words, settings, pictures))
        return digital


def _scans_in(doc: pymupdf.Document, loaded: LoadedPage | None) -> list[tuple[np.ndarray, np.ndarray, int, int]]:
    """(the scan as stored in the PDF, the stored page, its number, where it starts), for the first pages."""
    pages = loaded.pages()[:MAX_SCANNED_PAGES] if loaded else []
    return [(scan, page, number, top) for number, top, page in pages if (scan := _scan_of(doc, doc[number - 1])) is not None]


def _detect(scans: list, words: list[Word], settings: Settings, pictures: dict) -> Outcome:
    if not scans:
        return Outcome("image_detector", "not_run", tamper.ABSENT if settings.detector is None else "There is no picture to look at.")
    original, page, number, top = scans[0]
    outcome, heat = tamper.check(settings.detector, original, words, page, number, top)
    if heat is not None:
        pictures["detector"] = (
            Picture(name="detector", title="What the pretrained detector marks",
                    note="Red areas look edited to TruFor. It also reacts to stamps, handwriting and shadows, so only the amounts are judged."),
            tamper.picture(heat, original),
        )
    return outcome


def _scans(scans: list, words: list[Word]) -> list[Outcome]:
    merged: dict[str, Outcome] = {}
    for original, page, number, top in scans:
        for outcome in image_forensics.examine(original, words, page, number, top):
            known = merged.get(outcome.check.id)
            rank = ("flagged", "not_run", "passed", "not_applicable")
            if known is None or rank.index(outcome.check.status) < rank.index(known.check.status):
                merged[outcome.check.id] = Outcome(outcome.check.id, outcome.check.status, outcome.check.summary,
                                                   [*(known.findings if known else []), *outcome.findings])
            else:
                known.findings += outcome.findings
    return [merged.get(i) or Outcome(i, "not_run", "The scan inside the PDF could not be taken out of it.") for i in PIXEL_CHECKS]


def _image(
    data: bytes, loaded: LoadedPage | None, words: list[Word], checks: _Checks, facts: FileFacts, pictures: dict, settings: Settings,
) -> None:
    facts.kind = "image"

    def maker() -> Outcome:
        found, outcome = image_forensics.editor(data)
        facts.facts.update(found)
        return outcome

    checks.add(*(Outcome(i, "not_applicable", "The file is a picture, not a PDF.") for i in PDF_CHECKS))
    checks.run(("image_editor",), maker)
    original = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
    if original is None or loaded is None:
        checks.add(*(Outcome(i, "not_run", "The picture could not be opened for these checks.") for i in IMAGE_CHECKS))
        return
    checks.run(PIXEL_CHECKS, lambda: image_forensics.examine(original, words, loaded.image))
    checks.run(("image_detector",), lambda: _detect([(original, loaded.image, 1, 0)], words, settings, pictures))
    try:
        level = image_forensics.recompression_picture(data, original)
    except cv2.error:
        level = None
    if level:
        pictures["recompression"] = (
            Picture(name="recompression", title="Recompression picture",
                    note="Bright areas change most when the picture is saved again. All print lights up here, on genuine invoices too, so this is for looking only and is not used in the verdict."),
            level,
        )


def _qr(loaded: LoadedPage | None, values: dict, page_text: str, settings: Settings) -> tuple[Outcome, object]:
    if loaded is None:
        found, damaged = [], False
    else:
        image = loaded.image
        larger = [cv2.resize(image, None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)] if max(image.shape[:2]) <= 2500 else []
        found, damaged = codes.read_codes([image, *larger])

    def place(box: tuple) -> dict:
        return {"page": loaded.page_of(box[1]), "bbox": [round(v) for v in box]}

    texts = {k: v.text for k, v in values.items()}
    return codes.check(found, damaged, texts, page_text, settings.irp_keys, place)


def analyse(
    data: bytes | None, filename: str, result: DocumentResult, *, loaded: LoadedPage | None, words: list[Word],
    layer: list[Word] | None = None, others: list[Entry] | None = None, settings: Settings | None = None, now: datetime | None = None,
) -> tuple[Authenticity, dict[str, bytes]]:
    """The report and its evidence pictures (JPEG bytes by name). `words` is what OCR read, `layer` the PDF's own text. `data` None: only the stored page is left (a job that was
    interrupted), so the checks on the file are reported as not run."""
    settings, now = settings or Settings(), now or datetime.now(timezone.utc)
    checks, pictures = _Checks(), {}
    own_text = False
    if data is None:
        facts = FileFacts(sha256=result.content_hash or "", size=0, type="unknown", kind="unknown", pages=loaded.page_count if loaded else 1)
        checks.add(*(Outcome(i, "not_run", GONE) for i in ("file", *PDF_CHECKS, "image_editor", *IMAGE_CHECKS)))
    else:
        facts, first = intake.examine(data, filename)
        checks.add(first)
        if facts.type == "pdf":
            try:
                own_text = _pdf(data, loaded, words, checks, facts, pictures, settings)
            except Exception as exc:  # opened for reading before, so this is unusual: report every missing check as not run
                log.warning("the PDF could not be examined: %s", type(exc).__name__)
                done = {o.check.id for o in checks.outcomes}
                checks.add(*(Outcome(i, "not_run", BROKEN) for i in (*PDF_CHECKS, "image_editor", *IMAGE_CHECKS) if i not in done))
        else:
            _image(data, loaded, words, checks, facts, pictures, settings)
    values = content.printed(result, own_text)
    page_text = " ".join(w.text for w in (layer if own_text and layer else words))
    checks.run(("arithmetic",), lambda: content.arithmetic(values, result.tax_inclusive))
    checks.run(("words",), lambda: content.in_words(values, page_text))
    checks.run(("dates",), lambda: content.dates(values, now.date()))
    seller = values.get("gstin")
    try:
        outcome, gstin_facts = gstin.check(seller.text if seller else None, bool(seller and seller.sure), settings.registry)
    except Exception as exc:
        log.warning("authenticity check gstin failed: %s", type(exc).__name__)
        outcome, gstin_facts = Outcome("gstin", "not_run", BROKEN), gstin.check(None, False)[1]
    checks.add(outcome)
    try:
        outcome, qr_facts = _qr(loaded, values, page_text, settings)
    except Exception as exc:
        log.warning("authenticity check qr failed: %s", type(exc).__name__)
        outcome, qr_facts = Outcome("qr", "not_run", BROKEN), codes.check([], True, {}, "", [], None)[1]
    checks.add(outcome)
    checks.run(("duplicate",), lambda: content.duplicates(values, facts.sha256, result.id, others or []))

    accepted = {f.field for f in result.fields if f.status in (FieldStatus.VERIFIED, FieldStatus.HEALED)}
    main_read = "total" in accepted and bool({"invoice_number", "date"} & accepted)
    e_invoice = qr_facts.kind == "e_invoice" and outcome_status(checks.outcomes, "qr") == "passed"
    verdict, headline, reasons = fusion.decide(checks.outcomes, facts.kind, main_read, e_invoice)
    order = {"strong": 0, "moderate": 1, "weak": 2, "info": 3}
    findings = sorted((f for o in checks.outcomes for f in o.findings), key=lambda f: order[f.strength])
    report = Authenticity(
        verdict=verdict, headline=headline, reasons=reasons, risk_points=fusion.risk_points(findings), findings=findings,
        checks=[o.check for o in checks.outcomes], file=facts, gstin=gstin_facts, qr=qr_facts,
        pictures=[p for p, _ in pictures.values()], limits=LIMITS, analysed_at=iso_utc(now),
    )
    return report, {name: raw for name, (_, raw) in pictures.items()}


def outcome_status(outcomes: list[Outcome], check: str) -> str | None:
    return next((o.check.status for o in outcomes if o.check.id == check), None)
