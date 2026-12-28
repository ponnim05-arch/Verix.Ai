"""Traces of editing inside a PDF: earlier versions kept in the file, values painted over, notes on top, odd fonts, and data
that no longer agrees with the page.

A PDF that was saved more than once is NOT suspicious by itself (invoicing programs do it): only a printed value that
differs between two versions is. Boxes come out in PDF points; `Placer` moves them onto the stored page image.
"""

import re
from collections.abc import Iterable
from dataclasses import dataclass

import numpy as np
import pymupdf
from defusedxml import ElementTree

from app.forensics.model import Finding, Outcome, flagged
from app.forensics.text import as_date, core, digits, overlap, value_kind
from app.loader import LoadedPage, page_indices, pdf_render_scale

MAX_VERSIONS = 6  # the newest ones are compared
MAX_XML = 5_000_000
HIDDEN_SHARE = 0.6  # this much of a word's box must be covered
_IMPORTANT = ("amount", "date", "number")
_EDITORS = re.compile(
    r"photoshop|gimp|illustrator|inkscape|coreldraw|canva|ilovepdf|smallpdf|sejda|pdfescape|pdf-?xchange|foxit.*(?:editor|phantom)"
    r"|pdfelement|nitro|soda ?pdf|dochub|pdffiller|libreoffice draw|(?:^|\s)draw(?:$|\s)|acrobat pro", re.IGNORECASE,
)


@dataclass(frozen=True)
class Token:
    text: str
    box: tuple[float, float, float, float]
    seq: int  # when it was painted: a higher number lies on top
    font: str
    size: float
    invisible: bool = False


class Placer:
    """PDF points on page n -> pixels of the stored page image, for the pages that image holds."""

    def __init__(self, doc: pymupdf.Document, loaded: LoadedPage | None):
        self._pages = {}
        if loaded is not None:
            for number, top in zip(loaded.numbers, loaded.tops):
                rect = doc[number - 1].rect
                self._pages[number] = (pdf_render_scale(rect.width, rect.height), top)

    def __call__(self, number: int, box: Iterable[float]) -> dict:
        if number not in self._pages:
            return {"page": number}
        scale, top = self._pages[number]
        x0, y0, x1, y1 = (round(v * scale) for v in box)
        return {"page": number, "bbox": [max(0, x0), max(0, y0 + top), max(1, x1), max(1, y1 + top)]}


def tokens(page: pymupdf.Page) -> list[Token]:
    """The words of a page in painting order, each with its font. A space or a clear gap ends a word."""
    out: list[Token] = []
    for span in page.get_texttrace():
        text, box, last = "", None, None

        def close() -> None:
            nonlocal text, box
            if text and box:
                out.append(Token(text, tuple(box), span["seqno"], span["font"], span["size"], span["type"] == 3 or span["opacity"] == 0))
            text, box = "", None

        for code, _, _, (x0, y0, x1, y1) in span["chars"]:
            char = chr(code) if 32 < code < 0x110000 else ""
            if not char or char.isspace() or (last is not None and (x0 - last > span["size"] * 0.35 or x0 < last - span["size"] * 2)):
                close()
            if char and not char.isspace():
                text += char
                box = [x0, y0, x1, y1] if box is None else [min(box[0], x0), min(box[1], y0), max(box[2], x1), max(box[3], y1)]
                last = x1
            else:
                last = None
        close()
    return out


def _joined(items: list[Token]) -> list[Token]:
    """Words whose letters were painted one by one, put together (some programs place every letter on its own)."""
    out: list[Token] = []
    for t in items:
        p = out[-1] if out else None
        if p and p.font == t.font and p.invisible == t.invisible and abs(p.box[1] - t.box[1]) < 1 and -1 < t.box[0] - p.box[2] < t.size * 0.12:
            out[-1] = Token(p.text + t.text, (p.box[0], min(p.box[1], t.box[1]), t.box[2], max(p.box[3], t.box[3])), t.seq, t.font, t.size, t.invisible)
        else:
            out.append(t)
    return out


def _covers(page: pymupdf.Page) -> list[tuple[int, tuple]]:
    """Opaque filled shapes and pictures: (when painted, box)."""
    out = [
        (d["seqno"], tuple(d["rect"])) for d in page.get_drawings()
        if d.get("fill") is not None and (d.get("fill_opacity") if d.get("fill_opacity") is not None else 1) > 0.9
    ]
    return out + [(i, tuple(box)) for i, (kind, box) in enumerate(page.get_bboxlog()) if kind == "fill-image"]


@dataclass(frozen=True)
class PageView:
    number: int
    visible: list[Token]
    hidden: list[tuple[Token, int]]  # a word and when it was covered


def view(page: pymupdf.Page) -> PageView:
    covers = _covers(page)
    when = np.array([s for s, _ in covers], np.int64)  # arrays: a drawing-heavy page has tens of thousands of shapes
    boxes = np.array([box for _, box in covers], np.float64).reshape(-1, 4)
    visible, hidden = [], []
    for token in _joined(tokens(page)):
        if token.invisible:
            continue  # the text layer of a scan: it was never meant to be seen
        later = when[(when > token.seq) & (_share(token.box, boxes) >= HIDDEN_SHARE)]
        if later.size:
            hidden.append((token, int(later.min())))
        else:
            visible.append(token)
    return PageView(page.number + 1, visible, hidden)


def _share(inner: tuple, outer: np.ndarray) -> np.ndarray:
    """How much of the box lies inside each of the others."""
    w = np.minimum(inner[2], outer[:, 2]) - np.maximum(inner[0], outer[:, 0])
    h = np.minimum(inner[3], outer[:, 3]) - np.maximum(inner[1], outer[:, 1])
    area = (inner[2] - inner[0]) * (inner[3] - inner[1])
    return np.clip(w, 0, None) * np.clip(h, 0, None) / area if area > 0 else np.zeros(len(outer))


# --- the checks ------------------------------------------------------------------------------------------------------

def overlays(views: list[PageView], place: Placer, annotated: list[tuple[int, tuple]]) -> Outcome:
    findings = []
    for page in views:
        for token, when in page.hidden:
            kind = value_kind(token.text)
            if kind is None or any(n == page.number and overlap(token.box, box) > 0.3 for n, box in annotated):
                continue  # words under a logo are common; notes are reported by their own check
            over = [t for t in page.visible if t.seq > when and overlap(t.box, token.box) > 0.3]
            new = " ".join(core(t.text) for t in sorted(over, key=lambda t: t.box[0]))
            if over and digits(new) != digits(token.text):
                findings.append(Finding(
                    check="pdf_overlay", strength="strong", title="A printed value was covered and another written over it",
                    detail=f"“{core(token.text)}” is still in the file under a filled shape, and “{new}” was painted on top of it.",
                    before=core(token.text), after=new, **place(page.number, token.box),
                ))
            elif not over:
                findings.append(Finding(
                    check="pdf_overlay", strength="weak", title="A value is hidden under a shape",
                    detail=f"“{core(token.text)}” is in the file but covered, so it cannot be seen on the page.",
                    before=core(token.text), **place(page.number, token.box),
                ))
    if findings:
        return flagged("pdf_overlay", f"{len(findings)} covered value(s) found.", findings[:12])
    return Outcome("pdf_overlay", "passed", "No amount, date or number is hidden under another object.")


def annotations(doc: pymupdf.Document, pages: list[int], views: list[PageView], place: Placer) -> tuple[Outcome, list[tuple[int, tuple]]]:
    findings, boxes = [], []
    for index, page_view in zip(pages, views):
        for annot in doc[index].annots() or []:
            name, box, text = annot.type[1], tuple(annot.rect), (annot.info.get("content") or "").strip()
            if name in ("Link", "Popup", "Widget", "FileAttachment"):
                continue
            boxes.append((index + 1, box))
            under = [
                t for t in [*page_view.visible, *(h for h, _ in page_view.hidden)]
                if value_kind(t.text) and overlap(t.box, box) > 0.3 and digits(t.text) != digits(text)
            ]
            covering = name in ("FreeText", "Square", "Stamp", "Redact", "Ink", "Polygon")
            if name == "FreeText" and any(value_kind(w) for w in text.split()):
                before = core(under[0].text) if under else None
                findings.append(Finding(
                    check="pdf_annotations", strength="strong" if under else "moderate",
                    title="A value is a note laid over the page, not part of the invoice",
                    detail=f"“{text[:60]}” was added as a text note" + (f" on top of the printed “{before}”." if before else "."),
                    before=before, after=text[:60], **place(index + 1, box),
                ))
            elif covering and under:
                findings.append(Finding(
                    check="pdf_annotations", strength="moderate", title="A drawing covers a printed value",
                    detail=f"A {name} note lies over “{core(under[0].text)}”.", before=core(under[0].text), **place(index + 1, box),
                ))
            elif covering:
                findings.append(Finding(
                    check="pdf_annotations", strength="info", title="The page carries a note",
                    detail=f"A {name} note was added" + (f": “{text[:60]}”." if text else ". It covers no value."), **place(index + 1, box),
                ))
    if not findings:
        return Outcome("pdf_annotations", "passed", "No notes lie over the page."), boxes
    return flagged("pdf_annotations", f"{len(findings)} note(s) on the page.", findings[:12]), boxes


def _base(font: str) -> str:
    name = re.sub(r"^[A-Z]{6}\+", "", font)
    return re.sub(r"[-,\s]?(?:bold|italic|oblique|regular|roman|medium|light|semibold|mt|psmt|ps)+", "", name, flags=re.IGNORECASE).lower().strip("-, ")


def fonts(doc: pymupdf.Document, pages: list[int], views: list[PageView], place: Placer) -> Outcome:
    """A value typed in later usually comes in a font the rest of the page does not use."""
    findings, seen = [], False
    for index, page in zip(pages, views):
        embedded = {re.sub(r"^[A-Z]{6}\+", "", f[3]): f[1] != "n/a" for f in doc[index].get_fonts(full=True)}
        by_font: dict[str, list[Token]] = {}
        for token in page.visible:
            by_font.setdefault(_base(token.font), []).append(token)
        if len(page.visible) < 15:
            continue
        seen = True
        for base, used in by_font.items():
            values = [t for t in used if value_kind(t.text)]
            others = [t for name, group in by_font.items() if name != base for t in group]
            if not values or len(values) < len(used) or len(used) > 2 or len(others) < 15:
                continue  # a font that also prints words belongs to the design
            loose = not embedded.get(re.sub(r"^[A-Z]{6}\+", "", used[0].font), True)
            rest = {embedded.get(re.sub(r"^[A-Z]{6}\+", "", t.font), True) for t in others}
            last = max(t.seq for t in used) >= max(t.seq for t in page.visible)
            for token in values:
                findings.append(Finding(
                    check="pdf_fonts", strength="moderate" if loose and (last or rest == {True}) else "weak",
                    title="A value is printed in a font nothing else uses",
                    detail=f"“{core(token.text)}” is set in {token.font}; the other {len(others)} words of the page are not."
                    + (" It was also added to the page last." if last else "")
                    + (" That font is not stored in the file although the others are." if loose and rest == {True} else ""),
                    after=core(token.text), **place(page.number, token.box),
                ))
    if not seen:
        return Outcome("pdf_fonts", "not_applicable", "There is too little text on the page to compare fonts.")
    if findings:
        return flagged("pdf_fonts", f"{len(findings)} value(s) in a font of their own.", findings[:12])
    return Outcome("pdf_fonts", "passed", "Amounts, dates and numbers use the same fonts as the rest of the page.")


def versions(data: bytes) -> list[int]:
    """Where each complete earlier version of the file ends, oldest first (the current one is not included)."""
    ends = [m.end() for m in re.finditer(rb"%%EOF[\r\n]{0,2}", data)]
    if b"/Linearized" in data[:2048] and ends:
        ends = ends[1:]  # a web-optimised file has one of these markers near its start: it is not a version
    return [e for e in ends if e < len(data) - 32][-MAX_VERSIONS:]


def _words(page: pymupdf.Page) -> list[tuple[str, tuple]]:
    return [(w[4], tuple(w[:4])) for w in page.get_text("words")]


def _new_words(old: list, new: list) -> tuple[list, list]:
    def key(item: tuple) -> tuple:
        return item[0], round(item[1][0]), round(item[1][1])

    before, after = {key(w) for w in old}, {key(w) for w in new}
    return [w for w in old if key(w) not in after], [w for w in new if key(w) not in before]


def history(data: bytes, place: Placer) -> tuple[Outcome, tuple[int, int] | None]:
    """Compare every earlier version with the one after it. Also returns (end of a changed version, page index) so that the
    earlier page can be shown."""
    ends = versions(data)
    if not ends:
        return Outcome("pdf_history", "passed", "The file holds one version only."), None
    findings: list[Finding] = []
    changed = None
    stages = [*ends, len(data)]
    readable = 0
    for old_end, new_end in zip(stages, stages[1:]):
        try:
            with pymupdf.open(stream=data[:old_end], filetype="pdf") as old, pymupdf.open(stream=data[:new_end], filetype="pdf") as new:
                if old.is_repaired or old.page_count == 0 or old.needs_pass:
                    continue
                readable += 1
                for index in range(min(old.page_count, new.page_count, 10)):
                    gone, added = _new_words(_words(old[index]), _words(new[index]))
                    here = _words(old[index])
                    for text, box in added:
                        if value_kind(text) is None:
                            continue
                        under = [t for t, b in here if value_kind(t) and overlap(b, box) > 0.3 and digits(t) != digits(text)]
                        if under:
                            changed = changed or (old_end, index)
                            findings.append(Finding(
                                check="pdf_history", strength="strong", title="A value was changed after the invoice was made",
                                detail=f"An earlier version inside this file shows “{core(under[0])}” where the page now shows “{core(text)}”.",
                                before=core(under[0]), after=core(text), **place(index + 1, box),
                            ))
                    lost = [t for t, b in gone if value_kind(t) and not any(overlap(b, box) > 0.3 for _, box in added)]
                    if lost and not findings:
                        changed = changed or (old_end, index)
                        findings.append(Finding(
                            check="pdf_history", strength="moderate", title="Values were removed after the invoice was made",
                            detail="An earlier version inside this file also showed " + ", ".join(f"“{core(t)}”" for t in lost[:5]) + ".",
                            before=core(lost[0]), page=index + 1,
                        ))
        except Exception:  # an earlier part that is no whole file on its own proves nothing
            continue
    if findings:
        return flagged("pdf_history", f"The file holds {len(stages)} versions and a printed value differs between them.", findings[:12]), changed
    if not readable:
        return Outcome("pdf_history", "not_run", "The file was saved more than once, but its earlier versions cannot be opened."), None
    return Outcome("pdf_history", "passed", f"The file was saved {len(stages)} times and no printed value changed. Many programs save this way."), None


def producer(doc: pymupdf.Document) -> tuple[dict[str, str], Outcome]:
    meta = doc.metadata or {}
    facts = {name: str(meta[key])[:120] for name, key in (
        ("Created with", "creator"), ("PDF made by", "producer"), ("Created", "creationDate"), ("Changed", "modDate"),
    ) if meta.get(key)}
    maker = f"{meta.get('creator') or ''} {meta.get('producer') or ''}".strip()
    found = _EDITORS.search(maker)
    if found:
        return facts, flagged("image_editor", f"The file names an editing program ({found.group().strip()}).", [Finding(
            check="image_editor", strength="moderate", title="The file was saved by an editing program",
            detail=f"It says it was made with “{maker[:100]}”, which is used to change pages rather than to issue invoices.",
        )])
    return facts, Outcome("image_editor", "passed", "The file does not name an editing program." if maker else "The file does not say which program made it.")


# --- the data inside a hybrid e-invoice (Factur-X, ZUGFeRD, UBL) ------------------------------------------------------

_TOTAL = ("GrandTotalAmount", "TaxInclusiveAmount", "PayableAmount")


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _xml_values(raw: bytes) -> dict[str, str]:
    root = ElementTree.fromstring(raw)
    parent = {child: node for node in root.iter() for child in node}
    values: dict[str, str] = {}
    for node in root.iter():
        name, text = _local(node.tag), (node.text or "").strip()
        if not text:
            continue
        if name in _TOTAL:
            values.setdefault("total:" + name, text)
        above = [_local(p.tag) for p in _ancestors(node, parent)]
        if name == "DateTimeString" and "IssueDateTime" in above and "ReferencedDocument" not in "".join(above):
            values.setdefault("date", text)
        if name == "IssueDate" and len(above) == 1:
            values.setdefault("date", text)
        if name == "ID" and (above[:1] in (["ExchangedDocument"], ["HeaderExchangedDocument"]) or len(above) == 1):
            values.setdefault("number", text)
    return values


def _ancestors(node, parent: dict) -> Iterable:
    while node in parent:
        node = parent[node]
        yield node


def _amount_digits(text: str) -> str:
    whole, _, cents = text.partition(".")
    return (digits(whole).lstrip("0") or "0") + (cents + "00")[:2]


def embedded_data(doc: pymupdf.Document, views: list[PageView], all_shown: bool, place: Placer) -> Outcome:
    """The total, date and number of the data file inside the PDF must be printed on the page."""
    found: dict[str, str] = {}
    for name in doc.embfile_names()[:10]:
        if not name.lower().endswith(".xml"):
            continue
        try:
            raw = doc.embfile_get(name)
            found = _xml_values(raw) if len(raw) <= MAX_XML else {}
        except Exception:  # not an invoice, or not readable
            continue
        if any(k.startswith("total:") for k in found):
            break
        found = {}
    if not found:
        return Outcome("pdf_embedded_data", "not_applicable", "The PDF carries no invoice data to compare with the page.")
    if not all_shown:
        return Outcome("pdf_embedded_data", "not_run", "Not every page was examined, so the data inside the PDF was not compared.")
    shown = [core(t.text) for v in views for t in v.visible]
    if len(shown) < 15:
        return Outcome("pdf_embedded_data", "not_run", "The page has too little text to compare with the data inside the PDF.")
    amounts = {(digits(t).lstrip("0") or "0") for t in shown if value_kind(t) == "amount"}
    totals = {k[6:]: v for k, v in found.items() if k.startswith("total:")}
    findings = []
    if not any(_amount_digits(v) in amounts for v in totals.values()):
        value = next(totals[k] for k in _TOTAL if k in totals)
        findings.append(Finding(
            check="pdf_embedded_data", strength="moderate", field="total", title="The page and the data inside the PDF disagree on the total",
            detail=f"The invoice data stored in this PDF gives a total of {value}, and that amount is printed nowhere on the page.", before=value,
        ))
    dates = {d for t in shown if (d := as_date(t))}
    raw_date = found.get("date", "")
    issued = as_date(f"{raw_date[:4]}-{raw_date[4:6]}-{raw_date[6:8]}" if re.fullmatch(r"\d{8}", raw_date) else raw_date[:10])
    if issued and dates and issued not in dates:
        findings.append(Finding(
            check="pdf_embedded_data", strength="weak", field="date", title="The page and the data inside the PDF disagree on the date",
            detail=f"The invoice data stored in this PDF is dated {issued.isoformat()}, and that date is printed nowhere on the page.", before=issued.isoformat(),
        ))
    if findings:
        return flagged("pdf_embedded_data", "The invoice data inside the PDF does not match the page.", findings)
    return Outcome("pdf_embedded_data", "passed", "The total in the invoice data inside the PDF is the one printed on the page.")


def pages_to_check(doc: pymupdf.Document) -> list[int]:
    return page_indices(doc.page_count)
