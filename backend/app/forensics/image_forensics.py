"""Traces of editing in a photo or scan. The page is measured on the ORIGINAL pixels, before VERIX straightens anything.

Each amount is compared with the other amounts of the same page, never with another invoice:
- print: a value typed in later has edges and ink that differ from what the printer and the camera gave its neighbours;
- paper: a painted patch is smoother (or has another shade) than the paper around it;
- copy: two amounts of a photo are never the same pixel by pixel, unless one was copied from the other.

The limits (INK_LIMIT, COPY_LIMIT, PATCH_*) were set on public receipts 026-099 and 100-279 and are reported with their error rates in
docs/forensics.md. A careful edit, or one that was shrunk and recompressed by a chat app, often stays below them. On a clean
screenshot or export the print and copy checks do not apply: identical digits are normal there.
"""

import io
import re
from dataclasses import dataclass

import cv2
import numpy as np
from PIL import ExifTags, Image

from app.forensics.model import Finding, Moment, Outcome, flagged
from app.forensics.text import core, overlap, value_kind
from app.ocr import Word

INK_LIMIT = 3.8  # sum of how far edges and tone lie from the neighbours
SMALL_PRINT, SMALL_LIMIT = 16, 4.6  # print lower than 16 px is noisy: it needs 4.6, and between the two it is only a weak hint
COPY_LIMIT = 0.993  # likeness of two prints; the most alike genuine pair of 180 pages reached 0.989
PATCH_SMOOTHER = 0.15  # share of dead-flat paper pixels above that of the surroundings
PATCH_SHADE = 20  # grey levels between the paper behind the value and around it
MIN_PEERS = 4
SCAN_GRAIN = 0.25  # below this the paper has no grain at all: a screenshot or an export, not a photo or scan
MAX_WORDS = 400
_EDITORS = re.compile(r"photoshop|gimp|canva|picsart|snapseed|lightroom|pixelmator|affinity|paint\.net|photopea|inshot|remini|facetune", re.IGNORECASE)
Box = tuple[int, int, int, int]


@dataclass(frozen=True)
class Value:
    text: str
    box: Box  # on the original image
    value: bool = True  # an amount or a date


@dataclass(frozen=True)
class Print:
    """How one printed value looks: its tight box, edges, ink tone."""

    value: Value
    tight: Box
    sharp: float
    tone: float

    @property
    def height(self) -> int:
        return self.tight[3] - self.tight[1]


# --- the file --------------------------------------------------------------------------------------------------------

def editor(data: bytes) -> tuple[dict[str, str], Outcome]:
    """What the picture says about its own making (EXIF, PNG text). No entry means nothing: chat apps remove it."""
    facts: dict[str, str] = {}
    try:
        with Image.open(io.BytesIO(data)) as image:
            exif = image.getexif()
            for tag, value in exif.items():
                name = ExifTags.TAGS.get(tag, "")
                if name in ("Software", "Make", "Model", "DateTime", "ProcessingSoftware") and value:
                    facts[name] = str(value).strip("\x00 ")[:80]
            for key in ("Software", "software", "Comment"):
                if isinstance(image.info.get(key), str):
                    facts.setdefault("Software", image.info[key][:80])
            photoshop = "photoshop" in image.info
    except Exception:  # a picture without readable details still has its pixels
        return {}, Outcome("image_editor", "not_run", "The details stored with the picture could not be read.")
    if photoshop and "Software" not in facts:
        facts["Software"] = "Adobe Photoshop data"
    found = _EDITORS.search(facts.get("Software", "") + " " + facts.get("ProcessingSoftware", ""))
    if found:
        return facts, flagged("image_editor", f"The picture names an editing program ({found.group()}).", [Finding(
            check="image_editor", strength="moderate", title="The picture was saved by an editing program",
            detail=f"Its details name “{facts.get('Software') or facts.get('ProcessingSoftware')}”. Cropping or brightening leaves this too.",
        )])
    return facts, Outcome("image_editor", "passed", "The picture's details name no editing program." if facts else "The picture carries no details about how it was made. This is common.")


def timeline(data: bytes) -> list[Moment]:
    """When the picture's own details say it was taken and last saved. Any program can set them."""
    try:
        with Image.open(io.BytesIO(data)) as image:
            exif = image.getexif()
            taken, saved = exif.get_ifd(0x8769).get(0x9003), exif.get(0x0132)
            camera, software = " ".join(str(exif.get(t) or "").strip("\x00 ") for t in (0x010F, 0x0110)).strip(), str(exif.get(0x0131) or "").strip("\x00 ")
    except Exception:  # a picture without readable details has no history to show
        return []
    out = []
    if taken:
        out.append(Moment(at=_iso(str(taken)), what=f"The photo was taken{f' with {camera[:60]}' if camera else ''}.", source="Picture details"))
    if saved and saved != taken:
        out.append(Moment(at=_iso(str(saved)), what=f"It was last saved{f' with {software[:60]}' if software else ''}.", source="Picture details"))
    return out


def _iso(text: str) -> str | None:
    m = re.match(r"(\d{4}):(\d{2}):(\d{2}) (\d{2}:\d{2}:\d{2})", text)
    return f"{m[1]}-{m[2]}-{m[3]}T{m[4]}" if m else None


# --- finding the values on the original image -------------------------------------------------------------------------

def align(page: np.ndarray, original: np.ndarray) -> np.ndarray | None:
    """The 2x3 matrix from the stored (straightened) page to the original picture; None when they cannot be matched."""
    if page.shape == original.shape and float(np.mean(cv2.absdiff(page, original))) < 6:
        return np.array([[1, 0, 0], [0, 1, 0]], np.float64)
    orb = cv2.ORB_create(3000)
    small = [min(1.0, 1600 / max(i.shape[:2])) for i in (page, original)]
    grey = [cv2.cvtColor(cv2.resize(i, None, fx=s, fy=s, interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2GRAY) for i, s in zip((page, original), small)]
    (ka, da), (kb, db) = (orb.detectAndCompute(g, None) for g in grey)
    if da is None or db is None:
        return None
    pairs = [m for m, *n in cv2.BFMatcher(cv2.NORM_HAMMING).knnMatch(da, db, k=2) if n and m.distance < 0.75 * n[0].distance]
    if len(pairs) < 25:
        return None
    a = np.float32([ka[m.queryIdx].pt for m in pairs]) / small[0]
    b = np.float32([kb[m.trainIdx].pt for m in pairs]) / small[1]
    matrix, inside = cv2.estimateAffinePartial2D(a, b, ransacReprojThreshold=3)
    return matrix if matrix is not None and int(inside.sum()) >= 20 else None


def move(box: Box, matrix: np.ndarray) -> Box:
    x0, y0, x1, y1 = box
    corners = np.array([[x0, y0, 1], [x1, y0, 1], [x0, y1, 1], [x1, y1, 1]], np.float64) @ matrix.T
    (a, b), (c, d) = corners.min(axis=0), corners.max(axis=0)
    return round(a), round(b), round(c), round(d)


def inverse(matrix: np.ndarray) -> np.ndarray:
    return cv2.invertAffineTransform(matrix)


def values_on(words: list[Word], matrix: np.ndarray, shape: tuple) -> list[Value]:
    """The printed words where they stand on the original picture; `value` marks printed amounts and dates. Other
    numbers are only neighbours: people write reference numbers on receipts by hand, and those always look different."""
    out, seen = [], set()
    for word in words:
        text = core(word.text)
        if len(text) < 2:
            continue
        x0, y0, x1, y1 = move(word.bbox, matrix)
        box = (max(0, x0 - 2), max(0, y0 - 2), min(shape[1], x1 + 2), min(shape[0], y1 + 2))
        if box[2] - box[0] >= 14 and box[3] - box[1] >= 9 and box not in seen:
            seen.add(box)
            out.append(Value(text, box, value_kind(text) in ("amount", "date")))
    return out[:MAX_WORDS]


# --- measuring -------------------------------------------------------------------------------------------------------

def _print(grey: np.ndarray, value: Value) -> Print | None:
    x0, y0, x1, y1 = value.box
    crop = grey[y0:y1, x0:x1].astype(np.float32)
    light, dark = np.percentile(crop, 90), np.percentile(crop, 2)
    if light - dark < 30:
        return None
    ink = crop < (light + dark) / 2
    rows, columns = np.where(ink.any(axis=1))[0], np.where(ink.any(axis=0))[0]
    # only the print and its rim: with a loose box the blank paper around it made the same print look softer
    crop, ink = (a[max(0, rows[0] - 2):rows[-1] + 3, max(0, columns[0] - 2):columns[-1] + 3] for a in (crop, ink))
    edges = np.hypot(cv2.Sobel(crop, cv2.CV_32F, 1, 0, ksize=3), cv2.Sobel(crop, cv2.CV_32F, 0, 1, ksize=3)) / 4 / (light - dark)
    return Print(
        value, (x0 + int(columns[0]), y0 + int(rows[0]), x0 + int(columns[-1]) + 1, y0 + int(rows[-1]) + 1),
        float(np.percentile(edges, 97)), float(crop[ink].std()),
    )


def paper_map(grey: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """(where there is only paper, how far each pixel lies from its smoothed surroundings)."""
    light = cv2.morphologyEx(cv2.blur(grey, (3, 3)), cv2.MORPH_CLOSE, np.ones((25, 25), np.uint8))
    ink = cv2.dilate((cv2.subtract(light, grey) > 30).astype(np.uint8), np.ones((5, 5), np.uint8)) > 0
    rest = np.empty(grey.shape, np.float16)
    for y in range(0, grey.shape[0], 512):  # in strips, with a margin for the blur: decimals of a whole photo take 100 MB
        top = max(0, y - 16)
        part = grey[top:y + 512 + 16].astype(np.float32)
        rest[y:y + 512] = (part - cv2.GaussianBlur(part, (0, 0), 1.5))[y - top:y - top + 512]
    return ~ink, rest


def grain(paper: np.ndarray, rest: np.ndarray) -> float:
    """How grainy the plain paper is: 0 for a screenshot, about 0.5 to 3 for a photo or scan."""
    far = cv2.erode(paper.astype(np.uint8), np.ones((9, 9), np.uint8)) > 0
    return float(rest[far].astype(np.float32).std()) if far.sum() > 500 else 0.0


def _gap(value: float, peers: list[float], floor: float) -> float:
    middle = float(np.median(peers))
    spread = float(np.median(np.abs(np.array(peers) - middle))) * 1.48
    return abs(value - middle) / (spread + floor)


def ink_scores(prints: list[Print]) -> dict[int, float]:
    """How far each number's edges and ink lie from print of the same height: other numbers when there are enough, else words."""
    out = {}
    for i, mine in enumerate(prints):
        if not mine.value.value:
            continue
        near = [p for j, p in enumerate(prints) if j != i and abs(p.height - mine.height) <= 0.3 * mine.height]
        numbers = [p for p in near if p.value.value]
        peers = numbers if len(numbers) >= MIN_PEERS else near
        if len(peers) >= MIN_PEERS:
            sharp = _gap(mine.sharp, [p.sharp for p in peers], 0.03) / 1.3
            tone = _gap(mine.tone, [p.tone for p in peers], 4) / 0.6
            out[i] = min(sharp, 3) + min(tone, 3)
    return out


def copies(grey: np.ndarray, prints: list[Print]) -> list[tuple[int, int, float]]:
    found = []
    for i, a in enumerate(prints):
        if not a.value.value:
            continue
        x0, y0, x1, y1 = a.tight
        piece = grey[y0:y1, x0:x1]
        if piece.shape[1] < 20 or piece.shape[0] < 8:
            continue
        for j, b in enumerate(prints):
            if i == j or not b.value.value or abs(a.height - b.height) > 3 or overlap(a.value.box, b.value.box) > 0:
                continue
            u0, v0, u1, v1 = b.value.box
            area = grey[max(0, v0 - 3):v1 + 3, max(0, u0 - 3):u1 + 3]
            if area.shape[0] < piece.shape[0] or area.shape[1] < piece.shape[1]:
                continue
            likeness = float(cv2.matchTemplate(area, piece, cv2.TM_CCOEFF_NORMED).max())
            if likeness >= COPY_LIMIT and not any({i, j} == {p, q} for p, q, _ in found):
                found.append((i, j, likeness))
    return found


def patches(grey: np.ndarray, paper: np.ndarray, rest: np.ndarray, prints: list[Print]) -> list[tuple[int, str]]:
    found = []
    height, width = grey.shape
    for i, p in enumerate(prints):
        if not p.value.value:
            continue
        x0, y0, x1, y1 = p.value.box
        reach = 2 * (y1 - y0)
        a, b, c, d = max(0, x0 - reach), max(0, y0 - reach), min(width, x1 + reach), min(height, y1 + reach)
        inside = np.zeros((d - b, c - a), bool)
        inside[y0 - b:y1 - b, x0 - a:x1 - a] = True
        near = paper[b:d, a:c]
        mine, around = near & inside, near & ~inside
        if mine.sum() < 40 or around.sum() < 200:
            continue
        noise, shade = np.abs(rest[b:d, a:c]) < 0.5, grey[b:d, a:c]
        smoother = float(noise[mine].mean() - noise[around].mean())
        step = abs(float(np.median(shade[mine]) - np.median(shade[around])))
        if smoother > PATCH_SMOOTHER:
            found.append((i, "smoother than the paper around it, as if painted over"))
        elif step > PATCH_SHADE:
            found.append((i, "of a different shade than the paper around it"))
    return found


# --- the checks ------------------------------------------------------------------------------------------------------

def examine(original: np.ndarray, words: list[Word], page: np.ndarray, page_number: int = 1, top: int = 0) -> list[Outcome]:
    """Print, paper and copy checks for one page. `words` and `page` are the stored page; findings are placed on it."""
    checks = ("image_ink", "image_paper", "image_copy")

    def all_of(status: str, why: str) -> list[Outcome]:
        return [Outcome(c, status, why) for c in checks]

    local = [Word(w.text, w.conf, (w.bbox[0], w.bbox[1] - top, w.bbox[2], w.bbox[3] - top), w.page) for w in words if w.page == page_number]
    matrix = align(page, original)
    if matrix is None:
        return all_of("not_run", "The straightened page could not be matched to the original picture.")
    values = values_on(local, matrix, original.shape)
    if sum(v.value for v in values) < 2:
        return all_of("not_applicable", "Too few amounts could be read to compare them with each other.")
    grey = cv2.cvtColor(original, cv2.COLOR_BGR2GRAY)
    paper, rest = paper_map(grey)
    grainy = grain(paper, rest)
    prints = [p for v in values if (p := _print(grey, v))]
    numbers = [i for i, p in enumerate(prints) if p.value.value]
    back = inverse(matrix)

    def at(i: int) -> dict:
        x0, y0, x1, y1 = move(prints[i].value.box, back)
        return {"page": page_number, "bbox": [max(0, x0), max(0, y0 + top), max(1, x1), max(1, y1 + top)]}

    # print
    scores = ink_scores(prints)
    odd = sorted((i for i, s in scores.items() if s >= INK_LIMIT), key=lambda i: -scores[i])
    outcomes = []
    if not scores:
        outcomes.append(Outcome("image_ink", "not_applicable", "Too few amounts of the same size to compare their print."))
    elif len(odd) > max(2, len(scores) // 4):
        outcomes.append(Outcome("image_ink", "not_applicable", "The print varies all over the page, so no single amount stands out."))
    elif odd:
        outcomes.append(flagged("image_ink", f"{len(odd)} amount(s) are printed differently from the others.", [Finding(
            check="image_ink", strength="moderate" if prints[i].height >= SMALL_PRINT or scores[i] >= SMALL_LIMIT else "weak",
            title="An amount is printed differently from its neighbours",
            detail=f"The edges and ink of “{prints[i].value.text}” do not match the other amounts of the same size on this page "
                   f"(difference {scores[i]:.1f}, limit {INK_LIMIT})."
                   + ("" if prints[i].height >= SMALL_PRINT else " The print is very small, which makes this less certain."), after=prints[i].value.text, **at(i),
        ) for i in odd[:4]]))
    else:
        outcomes.append(Outcome("image_ink", "passed", f"{len(scores)} amounts were compared; their edges and ink match."))
    # paper
    spots = patches(grey, paper, rest, prints)
    if len(spots) > max(2, len(numbers) // 4):
        outcomes.append(Outcome("image_paper", "not_applicable", "Light and shadow vary too much on this page to judge the paper."))
    elif spots:
        outcomes.append(flagged("image_paper", f"The paper behind {len(spots)} amount(s) looks different.", [Finding(
            check="image_paper", strength="moderate", title="The paper behind an amount does not match",
            detail=f"The background of “{prints[i].value.text}” is {how}.", after=prints[i].value.text, **at(i),
        ) for i, how in spots[:4]]))
    elif grainy < SCAN_GRAIN:
        outcomes.append(Outcome("image_paper", "not_applicable", "The background is perfectly even, as on a screenshot or export, so a painted patch would not show."))
    else:
        outcomes.append(Outcome("image_paper", "passed", "The paper behind the amounts matches its surroundings."))
    # copies
    twins = copies(grey, prints) if grainy >= SCAN_GRAIN else []
    if grainy < SCAN_GRAIN:
        outcomes.append(Outcome("image_copy", "not_applicable", "On a screenshot or export equal digits always look the same, so copies cannot be told."))
    elif len(twins) > 2:
        outcomes.append(Outcome("image_copy", "not_applicable", "Many digits are identical, so this is not a plain photo or scan."))
    elif twins:
        outcomes.append(flagged("image_copy", "Two amounts are the same print, pixel for pixel.", [Finding(
            check="image_copy", strength="strong", title="An amount was copied from another place on the page",
            detail=f"“{prints[i].value.text}” and “{prints[j].value.text}” are {likeness:.1%} alike, dots and smudges included. Two separate prints never are.",
            after=prints[j].value.text, **at(j),
        ) for i, j, likeness in twins]))
    else:
        outcomes.append(Outcome("image_copy", "passed", "No two amounts are copies of one print."))
    return outcomes


def recompression_picture(data: bytes, original: np.ndarray) -> bytes | None:
    """The classic 'error level' picture: how much each area changes when the page is saved again as JPEG. Shown for the
    reader only. It is NOT used in the verdict: text always lights up in it, on genuine pages too."""
    if not data.startswith(b"\xff\xd8\xff"):
        return None
    scale = min(1.0, 1200 / max(original.shape[:2]))
    ok, again = cv2.imencode(".jpg", original, [cv2.IMWRITE_JPEG_QUALITY, 90])
    if not ok:
        return None
    level = cv2.absdiff(original, cv2.imdecode(again, cv2.IMREAD_COLOR)).max(axis=2)
    level = cv2.convertScaleAbs(level, alpha=255 / max(12.0, float(np.percentile(level, 99.8))))
    if scale < 1:
        level = cv2.resize(level, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    ok, out = cv2.imencode(".jpg", cv2.applyColorMap(level, cv2.COLORMAP_INFERNO), [cv2.IMWRITE_JPEG_QUALITY, 80])
    return out.tobytes() if ok else None
