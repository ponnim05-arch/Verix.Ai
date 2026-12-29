"""Thin Tesseract wrapper returning words with 0..1 confidence and page coordinates."""

import os
from dataclasses import dataclass

import cv2
import numpy as np
import pytesseract
from pytesseract import Output

# Tesseract's OpenMP threads spin when several OCR jobs run at once (background jobs make that normal): on 4 cores
# three parallel pages took over 100 s instead of 1 s. One thread per Tesseract process, parallelism comes from jobs.
os.environ.setdefault("OMP_THREAD_LIMIT", "1")

BBox = tuple[int, int, int, int]
REGION_PAD = 4
# A page whose long side is under this is read at 2x: type on a 791x1024 screenshot is only 7-10 px high, below what
# Tesseract reads well (measured on the wave layout: table headers and totals row garbled at 1x, clean at 2x; 3x is
# no better). A 200 dpi PDF page (2339 px) is already large enough and is read as is.
SMALL_PAGE_SIDE = 2200
PAGE_UPSCALE = 2
TINY_PAGE_SIDE, TINY_UPSCALE = 900, 3  # a page this small needs 3x (measured on a 550 px wide invoice: 6/8 -> 8/8)


def _upscale(image: np.ndarray) -> int:
    side = max(image.shape[:2])
    return 1 if side >= SMALL_PAGE_SIDE else TINY_UPSCALE if side < TINY_PAGE_SIDE else PAGE_UPSCALE


@dataclass(frozen=True)
class Word:
    text: str
    conf: float
    bbox: BBox
    page: int = 1  # the document page it was read on (boxes are in the stacked image's coordinates)


def erase_rules(image: np.ndarray) -> np.ndarray | None:
    """The page with the long straight lines of a table's grid painted over, or None when it has none. Tesseract drops
    whole rows that stand between grid lines."""
    ink = cv2.threshold(cv2.cvtColor(image, cv2.COLOR_BGR2GRAY), 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)[1]
    height, width = ink.shape
    across = cv2.morphologyEx(ink, cv2.MORPH_OPEN, np.ones((1, max(width // 8, 40)), np.uint8))
    down = cv2.morphologyEx(ink, cv2.MORPH_OPEN, np.ones((max(height // 30, 40), 1), np.uint8))
    rules = cv2.dilate(across | down, np.ones((3, 3), np.uint8))
    if not across.any() or not down.any() or rules.mean() > 25:  # no grid, or a dark block rather than lines
        return None
    out = image.copy()
    out[rules > 0] = 255
    return out


_LIGHT_SIDE, _LIGHT_WINDOW = 1000, 41  # the paper's brightness is measured on a small copy, in a window wider than print
EVEN_ENOUGH, QUIET_ENOUGH = 0.90, 1.5  # darkest paper against the brightest; grain of the paper in grey levels (0 on a screenshot)
MAX_LIFT = 1.7  # a printed dark bar keeps its darkness, so white text on it stays readable
_BLACK, _WHITE = 20, 219  # after levelling: everything lighter than this is paper


_HARD_STEP, _HARD_SHARE = 25, 0.001  # a brightness jump this big over 8 px, on more than 0.1 % of the page, is print


def printed_blocks(paper: np.ndarray) -> bool:
    """The dark areas have hard edges: they are printed bars, not a shadow, and their white text must not be washed out."""
    level = paper.astype(np.int16)
    return max((np.abs(level[8:] - level[:-8]) > _HARD_STEP).mean(), (np.abs(level[:, 8:] - level[:, :-8]) > _HARD_STEP).mean()) > _HARD_SHARE


_STRIP = 256  # rows worked on at once: a whole phone photo as decimal numbers would take 150 MB twice over


def lift(image: np.ndarray, paper: np.ndarray, black: float = 0.0, white: float = 255.0) -> np.ndarray:
    """The page divided by its paper's brightness (`paper`, one value per pixel), then `black`..`white` stretched to 0..255."""
    out = np.empty_like(image)
    for y in range(0, image.shape[0], _STRIP):
        rows = slice(y, y + _STRIP)
        level = image[rows].astype(np.float32) * (255.0 / np.maximum(paper[rows], 1).astype(np.float32))[:, :, None]
        out[rows] = np.clip((level - black) * (255.0 / (white - black)), 0, 255).astype(np.uint8)
    return out


def clean_for_reading(image: np.ndarray) -> np.ndarray:
    """The page as Tesseract reads it best: a photo's shading and paper grain taken out, a table's grid erased. Tesseract splits
    ink from paper with one threshold for the whole page, so with one side a little darker it read noise on that half. A clean
    page with no grid is returned as it is. Only for reading: the stored page and the authenticity checks keep the original."""
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    scale = min(1.0, _LIGHT_SIDE / max(gray.shape))
    small = cv2.resize(gray, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA) if scale < 1 else gray
    paper = cv2.medianBlur(cv2.dilate(cv2.medianBlur(small, 3), np.ones((_LIGHT_WINDOW, _LIGHT_WINDOW), np.uint8)), 21)
    low, high = np.percentile(paper, (5, 98))
    light = gray[gray > 0.75 * high]
    grain = float(np.median(np.abs(cv2.absdiff(gray, cv2.medianBlur(gray, 3))[gray > 0.75 * high]))) if light.size else 0.0
    if grain > QUIET_ENOUGH or (low < EVEN_ENOUGH * high and not printed_blocks(paper)):
        paper = cv2.resize(np.maximum(paper, int(high / MAX_LIFT)), (gray.shape[1], gray.shape[0]), interpolation=cv2.INTER_LINEAR)
        image = lift(image, paper, _BLACK, _WHITE)
    plain = erase_rules(image)
    return image if plain is None else plain


def ocr_words(image: np.ndarray, psm: int = 6, whitelist: str | None = None) -> list[Word]:
    """Tesseract words; `whitelist` limits the characters it may read (a field with a known alphabet)."""
    rgb = cv2.cvtColor(image, cv2.COLOR_BGR2RGB)
    config = f"--psm {psm}" + (f" -c tessedit_char_whitelist={whitelist}" if whitelist else "")
    data = pytesseract.image_to_data(rgb, config=config, output_type=Output.DICT)
    words = []
    for i, raw in enumerate(data["text"]):
        text = raw.strip()
        conf = float(data["conf"][i])
        if not text or conf < 0:
            continue
        x, y, w, h = data["left"][i], data["top"][i], data["width"][i], data["height"][i]
        words.append(Word(text, conf / 100.0, (x, y, x + w, y + h)))
    return words


def ocr_page(image: np.ndarray) -> list[Word]:
    """The first, whole-page read: a small page is enlarged before Tesseract sees it; boxes come back in page space."""
    factor = _upscale(image)
    if factor == 1:
        return ocr_words(image)
    big = cv2.resize(image, None, fx=factor, fy=factor, interpolation=cv2.INTER_CUBIC)
    return [
        Word(w.text, w.conf, tuple(round(v / factor) for v in w.bbox))  # type: ignore[arg-type]
        for w in ocr_words(big)
    ]


# Enhanced whole-page passes for a soft page (a screenshot of a screenshot, a JPEG, a photo): sharpening before the 2x
# enlargement brought the fields back on blurred and re-compressed copies of the wave page. No single setting wins on
# every copy (measured), so several are tried, one at a time, only while a key field is still missing.
SHARPEN_PASSES = ((3.0, 1.5), (2.0, 2.0), (2.0, 1.2))  # (Gaussian sigma at 2x, amount) of an unsharp mask
# The passes used to CONFIRM a name the second engine read: the three above plus a harder one (Lanczos enlargement),
# picked on the softened sample page. It can only agree letter for letter, so it cannot make a wrong name easier to get.
CONFIRM_PASSES = (*((sigma, amount, cv2.INTER_CUBIC) for sigma, amount in SHARPEN_PASSES), (1.5, 2.5, cv2.INTER_LANCZOS4))


def _sharpen(image: np.ndarray, sigma: float, amount: float) -> np.ndarray:
    return cv2.addWeighted(image, 1 + amount, cv2.GaussianBlur(image, (0, 0), sigma), -amount, 0)


def ocr_page_enhanced(image: np.ndarray, index: int) -> list[Word]:
    """Pass number `index` (0 <= index < len(CONFIRM_PASSES)): the page enlarged to PAGE_UPSCALE, unsharp-masked, read
    as one block; boxes in page space. A page that is already large is only sharpened."""
    sigma, amount, interpolation = CONFIRM_PASSES[index]
    factor = _upscale(image)
    big = cv2.resize(image, None, fx=factor, fy=factor, interpolation=interpolation) if factor != 1 else image
    return [
        Word(w.text, w.conf, tuple(round(v / factor) for v in w.bbox))  # type: ignore[arg-type]
        for w in ocr_words(_sharpen(big, sigma, amount))
    ]


def ocr_region(image: np.ndarray, bbox: BBox, psm: int = 7, whitelist: str | None = None) -> Word | None:
    """Read one cropped region as a single line; coordinates are returned in page space."""
    height, width = image.shape[:2]
    x0 = max(bbox[0] - REGION_PAD, 0)
    y0 = max(bbox[1] - REGION_PAD, 0)
    x1 = min(bbox[2] + REGION_PAD, width)
    y1 = min(bbox[3] + REGION_PAD, height)
    if x1 <= x0 or y1 <= y0:
        return None
    words = ocr_words(image[y0:y1, x0:x1], psm=psm, whitelist=whitelist)
    if not words:
        return None
    return Word(
        text=" ".join(w.text for w in words),
        conf=sum(w.conf for w in words) / len(words),
        bbox=(
            x0 + min(w.bbox[0] for w in words),
            y0 + min(w.bbox[1] for w in words),
            x0 + max(w.bbox[2] for w in words),
            y0 + max(w.bbox[3] for w in words),
        ),
    )
