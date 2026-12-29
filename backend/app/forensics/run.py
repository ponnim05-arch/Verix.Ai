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
from app.forensics import codes, content, fusion, gstin, image_forensics, intake, pdf_forensics, provenance, signature
from app.forensics import detector as tamper
from app.forensics.model import Authenticity, FileFacts, Moment, Outcome, Picture, described
from app.loader import LoadedPage, decode_picture
from app.ocr import Word
from app.schema import DocumentResult, FieldStatus

log = logging.getLogger("verix.forensics")
GONE = "The original file was no longer available, so this could not be checked."
BROKEN = "This check failed while running, so it says nothing about the invoice."
LIMITS = [
    "This is evidence for a person to weigh, not proof and not legal advice.",
    "An invoice made from scratch with correct sums leaves no trace of editing. Only a signature or an official register can expose it.",
    "Pictures sent through chat apps are shrunk and recompressed, which removes most traces. Ask for the original file.",
    "VERIX recognises an AI-made picture only by the label or details its tool left in the file. Without them it cannot tell, and does not claim to.",
]
PDF_CHECKS = ("pdf_history", "pdf_overlay", "pdf_annotations", "pdf_fonts", "pdf_layers", "pdf_signature", "pdf_signer", "pdf_embedded_data")
PIXEL_CHECKS = ("image_ink", "image_paper", "image_copy")
IMAGE_CHECKS = (*PIXEL_CHECKS, "image_detector")
MAX_SCANNED_PAGES = 2
LOOKED_AT = ("invoice_number", "date", "gstin", "vendor_name", "subtotal", "tax", "total")  # what the AI model looks at besides the amounts it can read
# The parts of the check in the order they run; the web page shows them as they start (frontend/src/lib/progress.ts).
STAGES = ("structure", "manipulation", "consistency", "gst_qr")


@dataclass
class Settings:
    irp_keys: list = field(default_factory=list)
    registry: gstin.Registry | None = None
    detector: tamper.Detector | None = None
    sign_roots: list = field(default_factory=list)

    @classmethod
    def from_env(cls, env=os.environ) -> "Settings":
        model = env.get("VERIX_TAMPER_MODEL")
        return cls(
            irp_keys=codes.load_keys(env.get("VERIX_IRP_CERTS") or None), registry=gstin.registry_from_env(env),
            detector=tamper.Detector(model) if model else None, sign_roots=signature.load_roots(env.get("VERIX_SIGN_ROOTS") or None),
        )

    def parts(self) -> dict[str, bool]:
        """Which optional parts this server has: for the status page, never a promise about one invoice."""
        return {"ai_model": self.detector is not None, "gst_register": self.registry is not None,
                "portal_key": bool(self.irp_keys), "signer_roots": bool(self.sign_roots)}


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


def _scan_of(doc: pymupdf.Document, page: pymupdf.Page) -> tuple[np.ndarray, bytes] | None:
    """The picture that fills a scanned page, as it is stored in the PDF (not a new rendering of it), and its bytes."""
    best = max(page.get_image_info(xrefs=True), key=lambda i: pymupdf.Rect(i["bbox"]).get_area(), default=None)
    if best is None or not best.get("xref") or pymupdf.Rect(best["bbox"]).get_area() < 0.5 * page.rect.get_area():
        return None
    raw = doc.extract_image(best["xref"])["image"]
    image = decode_picture(raw)  # refuses, before unpacking, a picture that would fill the memory
    return None if image is None else (image, raw)


def _pdf(
    data: bytes, loaded: LoadedPage | None, words: list[Word], checks: _Checks, facts: FileFacts, pictures: dict, settings: Settings,
    places: list, moments: list[Moment], stage: Callable[[str], None],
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
        checks.run(("pdf_layers",), lambda: pdf_forensics.layers(data, doc, views, digital, place))
        checks.run(("pdf_signature",), lambda: signature.check(data))
        checks.run(("pdf_signer",), lambda: signature.signer(data, settings.sign_roots))
        checks.run(("pdf_embedded_data",), lambda: pdf_forensics.embedded_data(doc, views, len(pages) == doc.page_count, place))
        checks.run(("image_editor",), maker)
        checks.run(("provenance",), lambda: _label(data, "pdf", moments, scanned=not digital))
        try:
            moments += pdf_forensics.timeline(data, doc)
        except Exception as exc:  # an extra: the checks do not depend on it
            log.warning("no timeline: %s", type(exc).__name__)
        stage("manipulation")
        if digital:
            why = "The page is drawn text, not a photo or scan."
            checks.add(*(Outcome(i, "not_applicable", why) for i in IMAGE_CHECKS))
        else:
            scans = _scans_in(doc, loaded)
            checks.run(PIXEL_CHECKS, lambda: _scans(scans, words))
            checks.run(("image_detector",), lambda: _detect(scans[:1], words, settings, pictures, places))
        return digital


def _label(data: bytes, kind: str, moments: list[Moment], scanned: bool = True) -> Outcome:
    outcome, signed = provenance.check(data, kind, scanned)
    if signed is not None and signed.at:
        moments.append(Moment(at=signed.at, what=f"It was labelled by {', '.join(signed.tools[:2]) or 'a tool'}.", source="Content Credentials"))
    return outcome


def _scans_in(doc: pymupdf.Document, loaded: LoadedPage | None) -> list[tuple[np.ndarray, bytes, np.ndarray, int, int]]:
    """(the scan as stored in the PDF, its bytes, the stored page, its number, where it starts), for the first pages."""
    pages = loaded.pages()[:MAX_SCANNED_PAGES] if loaded else []
    return [(*scan, page, number, top) for number, top, page in pages if (scan := _scan_of(doc, doc[number - 1])) is not None]


def _detect(scans: list, words: list[Word], settings: Settings, pictures: dict, places: list) -> Outcome:
    if settings.detector is None:
        return Outcome("image_detector", "unavailable", tamper.ABSENT)
    if not scans:
        return Outcome("image_detector", "not_run", "There is no picture to look at.")
    original, raw, page, number, top = scans[0]
    outcome, heat = tamper.check(settings.detector, original, raw, words, page, number, top, places)
    if heat is not None:
        pictures["detector"] = (
            Picture(name="detector", title="What the AI model marks",
                    note="Red areas look edited to the AI model (DiffNet). It looks only around the amounts and main details, and stamps or handwriting can mislead it."),
            tamper.picture(heat, original),
        )
    return outcome


def _scans(scans: list, words: list[Word]) -> list[Outcome]:
    merged: dict[str, Outcome] = {}
    for original, _, page, number, top in scans:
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
    places: list, moments: list[Moment], stage: Callable[[str], None],
) -> None:
    facts.kind = "image"

    def maker() -> Outcome:
        found, outcome = image_forensics.editor(data)
        facts.facts.update(found)
        return outcome

    checks.add(*(Outcome(i, "not_applicable", "The file is a picture, not a PDF.") for i in PDF_CHECKS))
    checks.run(("image_editor",), maker)
    checks.run(("provenance",), lambda: _label(data, facts.type, moments))
    moments += image_forensics.timeline(data)
    stage("manipulation")
    original = decode_picture(data)
    if original is None or loaded is None:
        checks.add(*(Outcome(i, "not_run", "The picture could not be opened for these checks.") for i in IMAGE_CHECKS))
        return
    checks.run(PIXEL_CHECKS, lambda: image_forensics.examine(original, words, loaded.image))
    checks.run(("image_detector",), lambda: _detect([(original, data, loaded.image, 1, 0)], words, settings, pictures, places))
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
    stage: Callable[[str], None] = lambda name: None,
) -> tuple[Authenticity, dict[str, bytes]]:
    """The report and its evidence pictures (JPEG bytes by name). `words` is what OCR read, `layer` the PDF's own text. `data` None: only the
    stored page is left (a job that was interrupted), so the checks on the file are reported as not run. `stage` hears each of STAGES as it starts."""
    settings, now = settings or Settings(), now or datetime.now(timezone.utc)
    checks, pictures, moments = _Checks(), {}, []
    places = [tuple(f.source.bbox) for f in result.fields if f.field in LOOKED_AT and f.source]
    stage("structure")
    own_text = False
    if data is None:
        facts = FileFacts(sha256=result.content_hash or "", size=0, type="unknown", kind="unknown", pages=loaded.page_count if loaded else 1)
        checks.add(*(Outcome(i, "not_run", GONE) for i in ("file", *PDF_CHECKS, "image_editor", "provenance", *IMAGE_CHECKS)))
    else:
        facts, first = intake.examine(data, filename)
        checks.add(first)
        if facts.type == "pdf":
            try:
                own_text = _pdf(data, loaded, words, checks, facts, pictures, settings, places, moments, stage)
            except Exception as exc:  # opened for reading before, so this is unusual: report every missing check as not run
                log.warning("the PDF could not be examined: %s", type(exc).__name__)
                done = {o.check.id for o in checks.outcomes}
                checks.add(*(Outcome(i, "not_run", BROKEN) for i in (*PDF_CHECKS, "image_editor", "provenance", *IMAGE_CHECKS) if i not in done))
        else:
            _image(data, loaded, words, checks, facts, pictures, settings, places, moments, stage)
    values = content.printed(result, own_text)
    page_text = " ".join(w.text for w in (layer if own_text and layer else words))
    stage("consistency")
    checks.add(_read_outcome(result))
    checks.run(("arithmetic",), lambda: content.arithmetic(values, result.tax_inclusive))
    checks.run(("words",), lambda: content.in_words(values, page_text))
    checks.run(("dates",), lambda: content.dates(values, now.date()))
    stage("gst_qr")
    number, seller = values.get("gstin"), values.get("vendor_name")
    try:
        outcomes, gstin_facts = gstin.check(
            number.text if number else None, bool(number and number.sure), settings.registry,
            seller=seller.text if seller and seller.sure else None, exact=own_text,
        )
    except Exception as exc:
        log.warning("authenticity check gstin failed: %s", type(exc).__name__)
        outcomes, gstin_facts = [Outcome("gstin", "not_run", BROKEN), Outcome("gst_register", "not_run", BROKEN)], gstin.check(None, False)[1]
    checks.add(*outcomes)
    try:
        outcome, qr_facts = _qr(loaded, values, page_text, settings)
    except Exception as exc:
        log.warning("authenticity check qr failed: %s", type(exc).__name__)
        outcome, qr_facts = Outcome("qr", "not_run", BROKEN), codes.check([], True, {}, "", [], None)[1]
    checks.add(outcome, codes.signature_check(qr_facts))
    checks.run(("duplicate",), lambda: content.duplicates(values, facts.sha256, result.id, others or []))

    main_read = outcome_status(checks.outcomes, "reading") == "passed"
    e_invoice = qr_facts.kind == "e_invoice" and outcome_status(checks.outcomes, "qr") == "passed"
    verdict, headline, reasons = fusion.decide(checks.outcomes, facts.kind, main_read, e_invoice, qr_facts.signature == "valid")
    order = {"strong": 0, "moderate": 1, "weak": 2, "info": 3}
    findings = sorted((f for o in checks.outcomes for f in o.findings), key=lambda f: order[f.strength])
    report = Authenticity(
        verdict=verdict, headline=headline, reasons=reasons, risk_points=fusion.risk_points(findings), findings=findings,
        checks=[o.check for o in checks.outcomes], file=facts, gstin=gstin_facts, qr=qr_facts,
        pictures=[p for p, _ in pictures.values()], limits=LIMITS, analysed_at=iso_utc(now),
        timeline=sorted(moments, key=lambda m: (m.at is None, (m.at or "")[:19])),
    )
    return described(report), {name: raw for name, (_, raw) in pictures.items()}


def _read_outcome(result: DocumentResult) -> Outcome:
    accepted = {f.field for f in result.fields if f.status in (FieldStatus.VERIFIED, FieldStatus.HEALED)}
    if "total" in accepted and {"invoice_number", "date"} & accepted:
        return Outcome("reading", "passed", "The total and the invoice number or date were read and confirmed.")
    lost = [name for field, name in (("total", "total"), ("invoice_number", "invoice number"), ("date", "date")) if field not in accepted]
    return Outcome("reading", "inconclusive", f"Not read reliably: {', '.join(lost)}. What cannot be read cannot be checked.")


def outcome_status(outcomes: list[Outcome], check: str) -> str | None:
    return next((o.check.status for o in outcomes if o.check.id == check), None)
