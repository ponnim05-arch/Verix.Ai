"""Make forged copies of invoices with a known answer, to test the authenticity check. For testing only.

Written before the detectors and never adjusted to them. Each function changes ONE printed value the way a person with an
ordinary editor would and returns what was changed, so the label is true by construction.

Image edits: copy_move, retype, splice, soft_retype (a careful edit, then shrunk and recompressed as a chat app does).
PDF edits: overlay (white box and new text), overlay_flat (the same, saved as a new file), replace (old text removed, new
text typed), annotate (a text note laid over the value), raster (edited, then flattened to a picture).
"""

import csv
import json
import random
import re
from dataclasses import asdict, dataclass
from itertools import pairwise
from pathlib import Path

import cv2
import numpy as np
import pymupdf
from PIL import Image, ImageDraw, ImageFont

AMOUNT = re.compile(r"\d{1,3}(?:[.,]\d{3})*[.,]\d{2}|\d+[.,]\d{2}")
FONTS = ["DejaVuSans.ttf", "DejaVuSansMono.ttf", "LiberationSans-Regular.ttf", "LiberationMono-Regular.ttf"]
FONT_DIRS = [Path("/usr/share/fonts/truetype/dejavu"), Path("/usr/share/fonts/truetype/liberation")]


@dataclass
class Edit:
    method: str
    before: str
    after: str
    page: int
    box: list[int]  # pixels of an image, or points of a PDF page

    def as_dict(self) -> dict:
        return asdict(self)


def changed_value(text: str, rng: random.Random) -> str:
    """The same text with its first digit raised (or its last changed when that is impossible): 420.00 -> 720.00."""
    spots = [i for i, c in enumerate(text) if c.isdigit()]
    if re.fullmatch(r"\d{1,2}[./-]\d{1,2}[./-]\d{2,4}", text):  # a date: another year, so that it stays a real date
        return text[:-1] + str((int(text[-1]) + rng.choice([1, 2, 3])) % 10)
    first = spots[0]
    choices = [d for d in "123456789" if d > text[first]] or [d for d in "123456789" if d != text[first]]
    return text[:first] + rng.choice(choices) + text[first + 1:]


# --- images ----------------------------------------------------------------------------------------------------------

def read_boxes(path: Path) -> list[tuple[list[int], str]]:
    """The text boxes that come with a SROIE receipt: x0, y0, x1, y1 and what is printed there."""
    out = []
    for row in csv.reader(path.read_text(encoding="utf-8", errors="replace").splitlines()):
        if len(row) >= 9:
            xs, ys = [int(v) for v in row[0:8:2]], [int(v) for v in row[1:8:2]]
            out.append(([min(xs), min(ys), max(xs), max(ys)], ",".join(row[8:]).strip()))
    return out


def image_target(boxes: list, total: str, rng: random.Random) -> tuple[list[int], str]:
    amounts = [(b, t) for b, t in boxes if AMOUNT.fullmatch(t.strip())]
    exact = [(b, t) for b, t in amounts if t.strip() == total.strip()]
    if not (exact or amounts):
        raise ValueError("no amount on its own in this receipt")
    return rng.choice(exact or amounts)


def _font(height: int, text: str, width: int, rng: random.Random) -> ImageFont.FreeTypeFont:
    path = next(p for name in rng.sample(FONTS, len(FONTS)) for d in FONT_DIRS if (p := d / name).exists())
    size = max(8, height)
    while size > 6 and ImageFont.truetype(str(path), size).getlength(text) > width * 1.05:
        size -= 1
    return ImageFont.truetype(str(path), size)


def _ink_and_paper(crop: np.ndarray) -> tuple[tuple, tuple]:
    grey = crop.mean(axis=2)
    dark, light = grey <= np.percentile(grey, 8), grey >= np.percentile(grey, 60)
    return tuple(int(v) for v in np.median(crop[dark], axis=0)), tuple(int(v) for v in np.median(crop[light], axis=0))


def retype(image: np.ndarray, box: list[int], text: str, rng: random.Random) -> np.ndarray:
    x0, y0, x1, y1 = box
    ink, paper = _ink_and_paper(image[y0:y1, x0:x1])
    pil = Image.fromarray(image[:, :, ::-1].copy())
    draw = ImageDraw.Draw(pil)
    draw.rectangle([x0 - 2, y0 - 1, x1 + 2, y1 + 1], fill=paper[::-1])
    font = _font(int((y1 - y0) * 0.85), text, x1 - x0, rng)
    draw.text((x0, (y0 + y1) // 2), text, fill=ink[::-1], font=font, anchor="lm")
    return np.asarray(pil)[:, :, ::-1].copy()


def soft_retype(image: np.ndarray, box: list[int], text: str, rng: random.Random) -> np.ndarray:
    """A careful forger: the paper is rebuilt from its surroundings, the text softened and given the page's own noise."""
    x0, y0, x1, y1 = box
    out = image.copy()
    pad = 6
    top, left = max(0, y0 - pad), max(0, x0 - pad)
    region = out[top:y1 + pad, left:x1 + pad]
    grey = cv2.cvtColor(region, cv2.COLOR_BGR2GRAY)
    _, paper = _ink_and_paper(image[y0:y1, x0:x1])
    mask = cv2.dilate((grey < sum(paper) / 3 - 25).astype(np.uint8), np.ones((3, 3), np.uint8), iterations=2)
    clean = cv2.inpaint(region, mask, 3, cv2.INPAINT_TELEA)
    noise = np.random.default_rng(rng.randrange(2**32)).normal(0, max(1.0, float(np.std(grey[mask == 0]) * 0.5)), clean.shape)
    out[top:y1 + pad, left:x1 + pad] = np.clip(clean + noise, 0, 255).astype(np.uint8)
    ink, _ = _ink_and_paper(image[y0:y1, x0:x1])
    layer = Image.new("L", (image.shape[1], image.shape[0]), 0)
    font = _font(int((y1 - y0) * 0.85), text, x1 - x0, rng)
    ImageDraw.Draw(layer).text((x0, (y0 + y1) // 2), text, fill=235, font=font, anchor="lm")
    alpha = cv2.GaussianBlur(np.asarray(layer), (3, 3), 0.8).astype(np.float32)[:, :, None] / 255
    return np.clip(out * (1 - alpha) + np.array(ink, np.float32) * alpha, 0, 255).astype(np.uint8)


def paste(image: np.ndarray, box: list[int], crop: np.ndarray) -> np.ndarray:
    """Lay another amount over this one: scaled to the height, paper brightness matched, the rest blanked."""
    x0, y0, x1, y1 = box
    height = y1 - y0
    crop = cv2.resize(crop, (max(1, round(crop.shape[1] * height / crop.shape[0])), height), interpolation=cv2.INTER_LINEAR) \
        if crop.shape[0] != height else crop
    _, paper = _ink_and_paper(image[y0:y1, x0:x1])
    _, theirs = _ink_and_paper(crop)
    crop = np.clip(crop.astype(np.int16) + (np.array(paper) - np.array(theirs)), 0, 255).astype(np.uint8)
    out = image.copy()
    out[y0:y1, x0:x1] = paper
    left = max(0, x1 - crop.shape[1])  # amounts are aligned on the right
    out[y0:y1, left:x1] = crop[:, -(x1 - left):]
    return out


def save_image(image: np.ndarray, path: Path, quality: int) -> None:
    Image.fromarray(image[:, :, ::-1]).save(path, quality=quality) if path.suffix == ".jpg" else cv2.imwrite(str(path), image)


def forge_image(source: Path, boxes: list, total: str, donor: tuple, method: str, target: Path, seed: int) -> Edit:
    """`donor` = (image, boxes) of another receipt, for a splice."""
    rng = random.Random(seed)
    image = cv2.imread(str(source))
    box, before = image_target(boxes, total, rng)
    after = changed_value(before, rng)
    quality = rng.choice([85, 90, 95])
    if method == "copy_move":
        others = [(b, t) for b, t in boxes if AMOUNT.fullmatch(t.strip()) and t.strip() != before.strip()]
        if not others:
            raise ValueError("nothing to copy")
        (a0, b0, a1, b1), after = max(others, key=lambda o: float(re.sub(r"[^\d.]", "", o[1]) or 0))
        image = paste(image, box, image[b0:b1, a0:a1].copy())
    elif method == "splice":
        theirs, their_boxes = donor
        (a0, b0, a1, b1), after = rng.choice([(b, t) for b, t in their_boxes if AMOUNT.fullmatch(t.strip()) and t != before])
        image = paste(image, box, theirs[b0:b1, a0:a1].copy())
    elif method == "retype":
        image = retype(image, box, after, rng)
    elif method == "soft_retype":
        image = soft_retype(image, box, after, rng)
        scale = rng.choice([0.8, 0.9])
        image = cv2.resize(image, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
        box, quality = [round(v * scale) for v in box], 75
    else:
        raise ValueError(method)
    save_image(image, target, quality)
    return Edit(method, before.strip(), after.strip(), 1, box)


# --- PDFs ------------------------------------------------------------------------------------------------------------

def _number(text: str) -> float:
    digits = re.sub(r"\D", "", text)
    return int(digits) / 100


def pdf_target(doc: pymupdf.Document, kind: str, rng: random.Random) -> tuple[int, pymupdf.Rect, str]:
    found = []
    for page in doc:
        for x0, y0, x1, y1, word, *_ in page.get_text("words"):
            core = word.strip("€$£:;()")
            if kind == "amount" and AMOUNT.fullmatch(core):
                found.append((page.number, pymupdf.Rect(x0, y0, x1, y1), core))
            elif kind == "date" and re.fullmatch(r"\d{1,2}[./-]\d{1,2}[./-]\d{2,4}", core):
                found.append((page.number, pymupdf.Rect(x0, y0, x1, y1), core))
            elif kind == "number" and re.fullmatch(r"(?=.*\d{4})[A-Z]{0,4}[\w/-]{5,18}", core) and not AMOUNT.fullmatch(core):
                found.append((page.number, pymupdf.Rect(x0, y0, x1, y1), core))
    if not found and kind == "amount":  # whole rupees: 'Rs 1939'
        found = [
            (page.number, pymupdf.Rect(x0, y0, x1, y1), word) for page in doc
            for (*_, sign, _a, _b, _c), (x0, y0, x1, y1, word, *_) in pairwise(page.get_text("words"))
            if re.fullmatch(r"\d{3,6}", word) and sign in ("Rs", "Rs.", "INR")
        ]
        return found[-1] if found else pdf_target(doc, "number", rng)
    if not found:
        raise ValueError(f"no {kind} in this PDF")
    if kind == "amount":
        top = max(_number(t) for _, _, t in found)
        return rng.choice([f for f in found if _number(f[2]) == top])
    return found[0]


def _span(page: pymupdf.Page, rect: pymupdf.Rect) -> dict:
    spans = [s for b in page.get_text("dict")["blocks"] for line in b.get("lines", []) for s in line["spans"]]
    return max(spans, key=lambda s: (pymupdf.Rect(s["bbox"]) & rect).get_area())


def _colour(span: dict) -> tuple:
    return tuple(((span["color"] >> shift) & 255) / 255 for shift in (16, 8, 0))


def _base_font(span: dict) -> str:
    bold = bool(span["flags"] & 16) or "bold" in span["font"].lower()
    if span["flags"] & 4 or "times" in span["font"].lower():
        return "tibo" if bold else "tiro"
    return "hebo" if bold else "helv"


def _type(page: pymupdf.Page, rect: pymupdf.Rect, text: str, span: dict) -> None:
    font, size = _base_font(span), span["size"]
    width = pymupdf.get_text_length(text, font, size)
    page.insert_text((rect.x1 - width, span["origin"][1]), text, fontname=font, fontsize=size, color=_colour(span))


def forge_pdf(source: Path, method: str, kind: str, target: Path, seed: int) -> Edit:
    rng = random.Random(seed)
    update = method in ("overlay", "annotate")  # the change is added to the end of the file, as most editors do
    if update:
        target.write_bytes(source.read_bytes())
    doc = pymupdf.open(target if update else source)
    number, rect, before = pdf_target(doc, kind, rng)
    after = changed_value(before, rng)
    page = doc[number]
    span = _span(page, rect)
    if method in ("overlay", "overlay_flat", "raster"):
        page.draw_rect(rect + (-1, 0, 1, 0), color=None, fill=(1, 1, 1))
        _type(page, rect, after, span)
    elif method == "replace":
        page.add_redact_annot(rect + (0.5, 1, -0.5, -1), fill=False)
        page.apply_redactions(images=pymupdf.PDF_REDACT_IMAGE_NONE, graphics=pymupdf.PDF_REDACT_LINE_ART_NONE)
        _type(page, rect, after, span)
    elif method == "annotate":
        note = page.add_freetext_annot(rect + (-2, -1, 8, 2), after, fontsize=span["size"], fontname="helv", fill_color=(1, 1, 1))
        note.update()
    else:
        raise ValueError(method)
    if update:
        doc.saveIncr()
    elif method == "raster":
        flat = pymupdf.open()
        for p in doc:
            pix = p.get_pixmap(dpi=150)
            new = flat.new_page(width=p.rect.width, height=p.rect.height)
            new.insert_image(new.rect, stream=pix.tobytes("jpg", jpg_quality=85))
        flat.save(target)
    else:
        doc.save(target, garbage=4, deflate=True)
    return Edit(method, before, after, number + 1, [round(v) for v in rect])


def write_manifest(path: Path, rows: list[dict]) -> None:
    path.write_text(json.dumps(rows, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
