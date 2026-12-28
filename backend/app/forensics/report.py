"""The authenticity report as a PDF: the verdict, why, every check, and the page with the suspicious places marked."""

import io

import cv2
import numpy as np
from reportlab.lib import colors
from reportlab.lib.styles import ParagraphStyle
from reportlab.platypus import CondPageBreak, Image, KeepTogether, PageBreak, Spacer

from app.forensics.fusion import LABELS
from app.forensics.model import Authenticity
from app.pdf_report import BODY, H1, NOTE, WIDTH, _heading, _pairs, _table, build_pdf, para
from app.schema import DocumentResult

STATUS = {"passed": "Passed", "flagged": "Flagged", "not_applicable": "Does not apply", "not_run": "Not run"}
STRENGTH = {"strong": "Strong", "moderate": "Moderate", "weak": "Weak", "info": "For information"}
COLOURS = {"potentially_forged": "#a4262c", "suspicious": "#8a5a00", "likely_genuine": "#1d6b3f", "unverified": "#3f4a5f"}
MARKS = {"strong": (44, 38, 164), "moderate": (0, 120, 220), "weak": (150, 150, 60)}
FOOTER = "VERIX: evidence for a person to weigh. Not proof, not legal advice."


def marked_page(png: bytes, report: Authenticity) -> bytes | None:
    """The page with a numbered frame round every place a finding points to."""
    image = cv2.imdecode(np.frombuffer(png, np.uint8), cv2.IMREAD_COLOR)
    if image is None:
        return None
    line = max(2, image.shape[1] // 500)
    for number, f in enumerate(report.findings, 1):
        if f.bbox and f.strength in MARKS:
            x0, y0, x1, y1 = f.bbox
            pad = line * 3
            cv2.rectangle(image, (x0 - pad, y0 - pad), (x1 + pad, y1 + pad), MARKS[f.strength], line)
            cv2.putText(image, str(number), (x1 + pad + 4, y0 + line * 4), cv2.FONT_HERSHEY_SIMPLEX, image.shape[1] / 1700, MARKS[f.strength], line)
    ok, out = cv2.imencode(".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, 80])
    return out.tobytes() if ok else None


def _picture(raw: bytes, height: float) -> Image:
    image = cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_COLOR)
    h, w = image.shape[:2]
    scale = min(WIDTH / w, height / h)
    return Image(io.BytesIO(raw), width=w * scale, height=h * scale)


def render_authenticity(report: Authenticity, result: DocumentResult, page_png: bytes | None, pictures: dict[str, bytes]) -> bytes:
    verdict = ParagraphStyle("verdict", parent=H1, fontSize=15, leading=20, textColor=colors.HexColor(COLOURS[report.verdict]))
    values = {f.field: f for f in result.fields}
    story: list = [
        para("VERIX — Authenticity report", H1), para(f"Checked {report.analysed_at}", NOTE), Spacer(1, 6),
        para(LABELS[report.verdict], verdict), para(report.headline, BODY), Spacer(1, 4),
        *(para(f"• {r}".replace("→", "->"), BODY) for r in report.reasons), Spacer(1, 8),
        _pairs([
            ("Document", result.filename), ("Fingerprint (SHA-256)", report.file.sha256), ("File", f"{report.file.type.upper()}, {report.file.pages} page(s)"),
            ("Risk points", f"{report.risk_points} of 100 (added up by fixed rules, not a probability)"),
            *((label, values[k].final_value or values[k].original_value or "(not read)") for k, label in (
                ("vendor_name", "Seller"), ("invoice_number", "Invoice number"), ("date", "Date"), ("total", "Total")) if k in values),
            ("GSTIN", report.gstin.number or "(not read)"), ("GSTIN register", report.gstin.registry_note), ("QR code", report.qr.note),
        ]),
        *_heading("What was found"),
    ]
    if report.findings:
        story.append(_table(["No.", "Weight", "Finding", "Details", "Before", "Now", "Page"], [
            [para(n), para(STRENGTH[f.strength]), para(f.title), para(f.detail), para(f.before), para(f.after), para(f.page)]
            for n, f in enumerate(report.findings, 1)], [22, 60, 150, 300, 80, 80, 34]))
    else:
        story.append(para("Nothing that speaks against this invoice.", NOTE))
    story += [*_heading("Every check"), _table(["Check", "Result", "What it says"], [
        [para(c.label), para(STATUS[c.status]), para(c.summary)] for c in report.checks], [160, 80, 480])]
    if report.file.facts:
        story += [*_heading("What the file says about itself"), _pairs(list(report.file.facts.items()))]
    story += [CondPageBreak(120), *_heading("What this check cannot do"), *(para(f"• {text}", BODY) for text in report.limits)]
    marked = marked_page(page_png, report) if page_png else None
    if marked:
        story += [PageBreak(), KeepTogether([para("The page, with the numbered findings", NOTE), Spacer(1, 4), _picture(marked, 440)])]
    for shown in report.pictures:
        if shown.name in pictures:
            story += [PageBreak(), KeepTogether([para(shown.title, BODY), para(shown.note, NOTE), Spacer(1, 4), _picture(pictures[shown.name], 420)])]
    return build_pdf(story, "VERIX — Authenticity report", report.analysed_at, header="VERIX — Authenticity report", footer=FOOTER)
