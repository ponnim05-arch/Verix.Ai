"""The authenticity report as a PDF: the verdict, why, every check, and the page with the suspicious places marked."""

import io

import cv2
import numpy as np
from reportlab.lib import colors
from reportlab.lib.styles import ParagraphStyle
from reportlab.platypus import CondPageBreak, Image, KeepTogether, PageBreak, Spacer

from app.forensics.fusion import LABELS
from app.forensics.model import GROUPS, Authenticity, described
from app.pdf_report import BODY, H1, NOTE, WIDTH, _heading, _pairs, _table, build_pdf, para
from app.schema import DocumentResult

RESULT = {"passed": "Passed", "failed": "Failed", "suspicious": "Suspicious", "inconclusive": "Inconclusive", "not_available": "Not available"}
STRENGTH = {"strong": "Strong", "moderate": "Moderate", "weak": "Weak", "info": "For information"}
RELIABILITY = {"high": "High", "medium": "Medium", "low": "Low", None: ""}
COLOURS = {"potentially_forged": "#a4262c", "ai_generated": "#7a3d00", "suspicious": "#8a5a00", "likely_genuine": "#0b6f73", "unverified": "#3f4a5f"}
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


def _found(report: Authenticity) -> list:
    if not report.findings:
        return [para("Nothing that speaks against this invoice.", NOTE)]
    return [_table(["No.", "Severity", "Reliability", "Finding", "Evidence", "Before", "Now", "Page", "What to do"], [
        [para(n), para(STRENGTH[f.strength]), para(RELIABILITY[f.reliability]), para(f.title), para(f.detail), para(f.before), para(f.after), para(f.page), para(f.action)]
        for n, f in enumerate(report.findings, 1)], [22, 50, 52, 120, 230, 66, 66, 32, 130])]


def _every_check(report: Authenticity) -> list:
    story = _heading("Every check")
    for group, label in GROUPS.items():
        checks = [c for c in report.checks if c.group == group]
        if checks:
            story += [CondPageBreak(60), Spacer(1, 4), para(label, BODY), Spacer(1, 2), _table(["Check", "Result", "What it says", "What it cannot do"], [
                [para(c.label), para(RESULT[c.result]), para(c.summary), para(c.limitation)] for c in checks], [130, 70, 330, 210])]
    return story


def _details(result: DocumentResult) -> list:
    if not result.details:
        return []
    return [*_heading("Further details that were read"), _table(["Detail", "First read as", "Accepted value", "Why"], [
        [para(d.label), para(d.original_value), para(d.value or "Please check"), para(d.note)] for d in result.details], [110, 180, 180, 270])]


def _reviews(reviews: list[dict]) -> list:
    """What people decided, beside the automatic result and never in its place."""
    if not reviews:
        return []
    return [*_heading("Review by a person"), para("The automatic result above is not changed by a review.", NOTE), Spacer(1, 3), _table(
        ["When", "Who", "Decision", "Note"], [[para(r["at"]), para(r["by"]), para(r["label"]), para(r["note"])] for r in reviews], [120, 150, 150, 320])]


def render_authenticity(
    report: Authenticity, result: DocumentResult, page_png: bytes | None, pictures: dict[str, bytes], reviews: list[dict] | None = None,
) -> bytes:
    report = described(report)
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
            ("GSTIN", report.gstin.number or "(not read)"), ("GST registration", report.gstin.registry_note), *([("Registered name", report.gstin.legal_name or report.gstin.trade_name)] if report.gstin.legal_name or report.gstin.trade_name else []), ("QR code", report.qr.note),
        ]),
        *_heading("Key findings"),
    ]
    story += [*_found(report), *_reviews(reviews or []), *_every_check(report), *_details(result)]
    if report.timeline:
        story += [*_heading("What the file says happened to it"), para("Any program can set these dates, so they are not proof.", NOTE), Spacer(1, 3), _table(
            ["When", "What", "Where it says so"], [[para((m.at or "Not dated").replace("T", " ")), para(m.what), para(m.source)] for m in report.timeline], [150, 400, 190])]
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
