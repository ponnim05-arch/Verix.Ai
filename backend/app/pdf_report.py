"""PDF rendering of a report dict (see app.report). Reads the dict only, so it can never disagree with JSON/CSV.

reportlab core fonts are used, so text is limited to the Windows-1252 (Latin-1 superset) characters: anything
else becomes "?" in the PDF only (JSON and CSV keep the full text). Control characters are removed and every
value is XML-escaped before it reaches a Paragraph, so a value can never inject markup.
"""

import io
import unicodedata
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfgen.canvas import Canvas
from reportlab.platypus import (
    BaseDocTemplate, CondPageBreak, Frame, PageBreak, PageTemplate, Paragraph, Spacer, Table, TableStyle,
)

PAGE = landscape(A4)
MARGIN_X, MARGIN_TOP, MARGIN_BOTTOM = 36, 52, 38
WIDTH = PAGE[0] - 2 * MARGIN_X
NAVY, GRID, ZEBRA, MUTED = colors.HexColor("#1f2a44"), colors.HexColor("#c9ced8"), colors.HexColor("#f3f5f9"), colors.HexColor("#5b6477")

_BASE = dict(fontName="Helvetica", fontSize=8, leading=10, splitLongWords=1, wordWrap="LTR")
BODY = ParagraphStyle("body", **_BASE)
CELL = ParagraphStyle("cell", **{**_BASE, "fontSize": 7.5, "leading": 9.5})
HEAD = ParagraphStyle("head", **{**_BASE, "fontName": "Helvetica-Bold", "fontSize": 7.5, "leading": 9.5, "textColor": colors.white})
H1 = ParagraphStyle("h1", **{**_BASE, "fontName": "Helvetica-Bold", "fontSize": 18, "leading": 22, "textColor": NAVY, "spaceAfter": 4})
DOC_H = ParagraphStyle("doch", **{**_BASE, "fontName": "Helvetica-Bold", "fontSize": 14, "leading": 18, "textColor": NAVY, "spaceBefore": 14, "spaceAfter": 6})
H2 = ParagraphStyle("h2", **{**_BASE, "fontName": "Helvetica-Bold", "fontSize": 12, "leading": 15, "textColor": NAVY, "spaceBefore": 10, "spaceAfter": 4})
NOTE = ParagraphStyle("note", **{**_BASE, "textColor": MUTED})


def clean(value: object) -> str:
    """Plain text safe for the core fonts: control characters out, anything outside Windows-1252 becomes '?'."""
    text = "" if value is None else str(value)
    out = []
    for ch in text:
        if ch in "\n\r\t":
            out.append(" ")
        elif unicodedata.category(ch) in ("Cc", "Cf", "Cs", "Co", "Cn", "Zl", "Zp"):
            continue
        else:
            try:
                ch.encode("cp1252")
                out.append(ch)
            except UnicodeEncodeError:
                out.append("?")
    return "".join(out)


def para(value: object, style: ParagraphStyle = CELL, empty: str = "") -> Paragraph:
    text = clean(value)
    return Paragraph(escape(text) if text else escape(empty), style)


def _canvas_class(generated: str):
    class NumberedCanvas(Canvas):
        """Two passes: pages are held back until the total is known, so the footer can say 'Page X of Y'."""

        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self._pages: list[dict] = []

        def showPage(self):
            self._pages.append(dict(self.__dict__))
            self._startPage()

        def save(self):
            total = len(self._pages)
            for state in self._pages:
                self.__dict__.update(state)
                self._decorate(total)
                super().showPage()
            super().save()

        def _decorate(self, total: int) -> None:
            width, height = PAGE
            self.setFillColor(NAVY)
            self.rect(0, height - 28, width, 28, stroke=0, fill=1)
            self.setFillColor(colors.white)
            self.setFont("Helvetica-Bold", 10)
            self.drawString(MARGIN_X, height - 18, "VERIX — Verification Report")
            self.setFont("Helvetica", 8)
            self.drawRightString(width - MARGIN_X, height - 18, clean(f"Generated {generated}"))
            self.setStrokeColor(GRID)
            self.line(MARGIN_X, 28, width - MARGIN_X, 28)
            self.setFillColor(MUTED)
            self.setFont("Helvetica", 8)
            self.drawString(MARGIN_X, 16, "VERIX: a person's review is never machine verification.")
            self.drawRightString(width - MARGIN_X, 16, f"Page {self._pageNumber} of {total}")

    return NumberedCanvas


def _table(header: list[str], rows: list[list], widths: list[float]) -> Table:
    scale = WIDTH / sum(widths)
    data = [[para(h, HEAD) for h in header]] + rows
    table = Table(data, colWidths=[w * scale for w in widths], repeatRows=1, splitByRow=1)
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), NAVY),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, ZEBRA]),
        ("GRID", (0, 0), (-1, -1), 0.4, GRID),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 4), ("RIGHTPADDING", (0, 0), (-1, -1), 4),
        ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
    ]))
    return table


def _pairs(rows: list[tuple[str, object]], columns: int = 1) -> Table:
    """Label/value rows; with columns=2 the rows run down two label/value column pairs (saves page height)."""
    per = -(-len(rows) // columns)
    lines = []
    for i in range(per):
        line: list = []
        for c in range(columns):
            k, v = rows[c * per + i] if c * per + i < len(rows) else ("", "")
            line += [para(k, BODY), para(v, BODY)]
        lines.append(line)
    table = Table(lines, colWidths=[130, 160] * columns, hAlign="LEFT")
    style = [("GRID", (0, 0), (-1, -1), 0.4, GRID), ("VALIGN", (0, 0), (-1, -1), "TOP")]
    style += [("BACKGROUND", (c * 2, 0), (c * 2, -1), ZEBRA) for c in range(columns)]
    table.setStyle(TableStyle(style))
    return table


def _heading(text: str, need: float = 80) -> list:
    """A heading that starts a new page only when less than `need` points are left (never leaves it stranded)."""
    return [CondPageBreak(need), para(text, H2)]


def _summary_rows(summary: dict) -> list[tuple[str, object]]:
    return [
        ("Total fields", summary["fields"]), ("Verified", summary["verified"]), ("Recovered", summary["recovered"]),
        ("Pending verification", summary["pending_verification"]), ("Needs human review", summary["needs_review"]),
        ("Reviewed by a person", summary["human_reviewed"]), ("Rejected", summary["rejected"]),
        ("Not processed", summary["not_processed"]), ("Validations failed", summary["validations_failed"]),
        ("Recovery attempts", summary["recovery_attempts"]), ("Overall outcome", summary.get("outcome_label", "")),
    ]


VALIDATION_LABELS = {"passed": "passed", "failed": "failed", "not_checked": "—"}


def _confidence(row: dict) -> str:
    if row["confidence_score"] is None:
        return "Not estimated"
    return f"{row['confidence_score']:.2f} ({row['confidence_level']}, estimated)"


def _field_table(doc: dict) -> Table:
    rows = [
        [
            para(r["field"]), para(r["extracted_value"], empty="(not read)"), para(r["final_value"], empty="(none)"),
            para(_confidence(r)), para(r["verification_status"]), para(r["recovery_status_label"]),
            para(VALIDATION_LABELS.get(r["validation_result"], r["validation_result"])),
            para("" if r["source_page"] is None else r["source_page"]),
        ]
        for r in doc["fields"]
    ]
    return _table(
        ["Field", "Extracted value", "Final value", "Confidence", "Verification status", "Recovery", "Validation", "Source page"],
        rows, [80, 140, 140, 90, 130, 90, 60, 40],
    )


def _actual(v: dict) -> str:
    return "; ".join(f"{k}: {x if x else '(not read)'}" for k, x in v["actual"].items())


def _section(doc: dict) -> list:
    out: list = [CondPageBreak(160), para(f"Document: {doc['filename']}", DOC_H)]
    out.append(_pairs([
        ("Document ID", doc["id"]), ("Pages processed", "Page 1 only"), ("Outcome", doc["outcome_label"]),
    ]))
    out += [*_heading("Summary", 120), _pairs(_summary_rows({**doc["summary"], "outcome_label": doc["outcome_label"]}), 2)]

    out += _heading("Fields")
    out.append(_field_table(doc) if doc["fields"] else para("No fields were extracted.", NOTE))

    failed = [v for v in doc["validations"] if v["status"] == "failed"]
    out += _heading("Validation failures")
    if failed:
        out.append(_table(
            ["Rule", "Severity", "What was read", "Expected", "Why it failed", "What to do"],
            [[para(v["label"]), para(v["severity"]), para(_actual(v)), para(v["expected"]), para(v["reason"]),
              para(v["suggestion"])] for v in failed],
            [80, 50, 120, 150, 170, 170],
        ))
    else:
        out.append(para("No validation failed.", NOTE))

    out += _heading("Recovery history")
    if doc["recovery_events"]:
        out.append(_table(
            ["Run", "Field", "Attempt", "Method", "Diagnosis", "Original", "Recovered", "Check", "Outcome"],
            [[para(e["run"]), para(e["field"]), para(e["attempt"]), para(e["method"]), para(e["diagnosis"]),
              para(e["original_value"], empty="(not read)"), para(e["recovered_value"], empty="(none)"),
              para(e["validation_result"]), para(e["outcome"])] for e in doc["recovery_events"]],
            [28, 60, 36, 80, 170, 90, 90, 50, 90],
        ))
    else:
        out.append(para("No recovery attempts were recorded.", NOTE))

    out += _heading("Original and recovered values")
    if doc["recoveries"]:
        out.append(_table(
            ["Field", "Original", "Recovered or suggested", "Kind", "Method", "Basis"],
            [[para(r["field"]), para(r["original_value"], empty="(not read)"), para(r["recovered_value"]),
              para("Verified by rule" if r["kind"] == "verified" else "Suggestion, not verified"),
              para(r["method"]), para(r["basis"])] for r in doc["recoveries"]],
            [70, 110, 110, 100, 80, 220],
        ))
    else:
        out.append(para("No value was recovered or suggested.", NOTE))

    out += _heading("Human corrections")
    if doc["human_corrections"]:
        out.append(_table(
            ["Field", "Original", "Updated", "Decision", "Validation", "Time", "Note"],
            [[para(c["field"]), para(c["original_value"], empty="(not read)"), para("Rejected" if c["decision"] == "rejected" else c["updated_value"]),
              para(c["decision"]), para(c["validation"]), para(c["at"]), para(c["note"])]
             for c in doc["human_corrections"]],
            [70, 100, 100, 70, 60, 90, 200],
        ))
    else:
        out.append(para("No human review was recorded.", NOTE))

    s = doc["summary"]
    out += [
        *_heading("Final outcome", 60),
        para(f"{doc['outcome_label']}. {s['verified']} verified, {s['recovered']} recovered and verified by rule, "
             f"{s['pending_verification']} awaiting verification, {s['needs_review']} needing human review, "
             f"{s['human_reviewed']} reviewed by a person (not machine-verified), {s['rejected']} rejected, "
             f"{s['not_processed']} not processed.", BODY),
    ]
    return out


def _library_page(report: dict) -> list:
    n = report["document_count"]
    out: list = [
        para("Library report", H2),
        _pairs([("Documents", f"{n} documents"), ("Generated", report["generated_at"])]),
        para("Summary", H2), _pairs(_summary_rows(report["summary"]), 2),
    ]
    if n:
        out += _heading("Documents")
        out.append(_table(
            ["Filename", "Document ID", "Outcome", "Fields", "Verified", "Recovered", "Not machine-verified"],
            [[para(d["filename"]), para(d["id"]), para(d["outcome_label"]), para(d["summary"]["fields"]),
              para(d["summary"]["verified"]), para(d["summary"]["recovered"]),
              para(d["summary"]["needs_review"] + d["summary"]["pending_verification"] + d["summary"]["human_reviewed"]
                   + d["summary"]["rejected"] + d["summary"]["not_processed"])] for d in report["documents"]],
            [150, 190, 100, 40, 50, 55, 90],
        ))
    return out


def render_pdf(report: dict) -> bytes:
    """A multi-page PDF for a report built by app.report.build_report."""
    buffer = io.BytesIO()
    doc = BaseDocTemplate(
        buffer, pagesize=PAGE, title=clean(report["title"]), author="VERIX", subject="Verification report",
        leftMargin=MARGIN_X, rightMargin=MARGIN_X, topMargin=MARGIN_TOP, bottomMargin=MARGIN_BOTTOM,
    )
    frame = Frame(MARGIN_X, MARGIN_BOTTOM, WIDTH, PAGE[1] - MARGIN_TOP - MARGIN_BOTTOM, id="body",
                  leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0)
    doc.addPageTemplates([PageTemplate(id="page", frames=[frame])])

    story: list = [para(report["title"], H1), para(f"Generated {report['generated_at']}", NOTE)]
    if report["scope"] == "library":
        story += _library_page(report)
        for d in report["documents"]:
            story += [PageBreak(), *_section(d)]
    else:
        story += _section(report["documents"][0])
    doc.build(story, canvasmaker=_canvas_class(report["generated_at"]))
    return buffer.getvalue()
