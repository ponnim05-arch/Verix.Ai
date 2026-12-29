"""Load an uploaded document into one BGR uint8 image, upright and level.

A PDF of several pages is stacked top to bottom into that one image (at most MAX_PAGES: the first ones and the last),
so boxes, crops, the stored image and the page shown to the user all use one set of coordinates.
"""

import io
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np
import pymupdf
from PIL import Image, PngImagePlugin

from app.straighten import straighten

SUPPORTED_SUFFIXES = {".pdf", ".png", ".jpg", ".jpeg"}
PDF_DPI = 200
MAX_PIXELS = 16_000_000  # the most that is worked on at once; an A4 page at 200 dpi is about 3.9 million
# A larger photo or scan is opened at a smaller size instead of being refused. A JPEG can be decoded at 1/2, 1/4 or 1/8, so it
# may be large; a PNG has to be unpacked whole first. Above these the file is refused before anything is decoded.
MAX_JPEG_PIXELS, MAX_PNG_PIXELS = 100_000_000, 40_000_000
MAX_SIDE = 4000  # a larger accepted page is downscaled to this long side before OCR
MAX_PHOTO_PIXELS = 8_000_000  # what is read of a photo or scan: A4 at 290 dpi. More only costs memory (a phone photo has 12 million)
MAX_PAGES = 4  # an A4 page at 200 dpi is 3.9 MP: four fit under MAX_PIXELS
_PAGES_KEY = "verix-pages"  # PNG text chunk of a stored stacked image: "top:number,...;page_count"


GENERIC_MESSAGE = "Cannot read this document. Use a clear PDF, JPG or PNG."
TOO_LARGE_MESSAGE = "Cannot read this document: the page is too large to process."


class UnsupportedDocument(Exception):
    """The file is not a supported type, cannot be decoded, or is too large to process.

    str(exc) is for the server log only (it can name a temp file). `public` is what the client is told.
    """

    def __init__(self, detail: str, public: str = GENERIC_MESSAGE):
        super().__init__(detail)
        self.public = public


@dataclass
class LoadedPage:
    image: np.ndarray
    page_count: int
    tops: tuple[int, ...] = (0,)  # where each read page starts in `image`
    numbers: tuple[int, ...] = (1,)  # and which page of the document it is

    def pages(self) -> list[tuple[int, int, np.ndarray]]:
        """(page number, top, that page's part of the image) for every page read."""
        ends = (*self.tops[1:], self.image.shape[0])
        return [(n, top, self.image[top:end]) for n, top, end in zip(self.numbers, self.tops, ends)]

    def page_of(self, y: float) -> int:
        """The document page the pixel row `y` belongs to."""
        return next(n for n, top in zip(reversed(self.numbers), reversed(self.tops)) if y >= top or top == 0)


def page_indices(count: int) -> list[int]:
    """Which pages of a `count`-page PDF are read: all of them, or the first ones and the last (where totals are)."""
    return list(range(count)) if count <= MAX_PAGES else [*range(MAX_PAGES - 1), count - 1]


def encode_page(loaded: LoadedPage) -> bytes:
    """The PNG that is stored. A stacked image carries where its pages start, so a resumed job reads it page by page."""
    ok, png = cv2.imencode(".png", loaded.image)
    if not ok:
        raise ValueError("cannot encode the page image")
    if len(loaded.tops) == 1:
        return png.tobytes()
    info = PngImagePlugin.PngInfo()
    pairs = ",".join(f"{top}:{n}" for top, n in zip(loaded.tops, loaded.numbers))
    info.add_text(_PAGES_KEY, f"{pairs};{loaded.page_count}")
    out = io.BytesIO()
    Image.open(io.BytesIO(png.tobytes())).save(out, "PNG", pnginfo=info)
    return out.getvalue()


def _stored_pages(path: Path, height: int) -> tuple[tuple[int, ...], tuple[int, ...], int] | None:
    """The page layout written by `encode_page`, or None (an ordinary image). Anything malformed is ignored."""
    try:
        with Image.open(path) as header:
            text = header.text.get(_PAGES_KEY) if header.format == "PNG" else None
        if not text:
            return None
        pairs, count = text.split(";")
        tops, numbers = zip(*((int(a), int(b)) for a, b in (p.split(":") for p in pairs.split(","))))
        ordered = tops[0] == 0 and all(a < b for a, b in zip(tops, tops[1:])) and tops[-1] < height
        return (tops, numbers, int(count)) if ordered and len(tops) <= MAX_PAGES else None
    except Exception:
        return None


def load_first_page(path: Path) -> LoadedPage:
    path = Path(path)
    suffix = path.suffix.lower()
    if suffix not in SUPPORTED_SUFFIXES:
        raise UnsupportedDocument(f"unsupported file type: {suffix or 'none'}")
    if suffix == ".pdf":
        return _load_pdf(path)
    return _load_image(path)


def _fit(image: np.ndarray, pixels: int = MAX_PIXELS) -> np.ndarray:
    """Downscale so the long side is at most MAX_SIDE and the area at most `pixels`. Done before OCR, so every bbox and the
    stored image agree."""
    height, width = image.shape[:2]
    scale = min(1.0, MAX_SIDE / max(height, width), (pixels / (height * width)) ** 0.5)
    if scale == 1.0:
        return image
    size = (max(1, round(width * scale)), max(1, round(height * scale)))
    return cv2.resize(image, size, interpolation=cv2.INTER_AREA)


def pdf_render_scale(width_pt: float, height_pt: float) -> float:
    """Points -> pixels of the page image `load_first_page` returns: PDF_DPI, then the MAX_SIDE downscale.
    The text-layer words use it so their boxes sit on the same pixels as the OCR words."""
    scale = PDF_DPI / 72
    longest = max(width_pt, height_pt) * scale
    return scale * (MAX_SIDE / longest if longest > MAX_SIDE else 1.0)


def decode_picture(data: bytes) -> np.ndarray | None:
    """The pixels of a JPEG or PNG as BGR, at most MAX_PIXELS of them (a larger one is opened smaller). None when it is not a
    picture. Raises UnsupportedDocument, before decoding, for one that is too large even for that."""
    try:
        with Image.open(io.BytesIO(data)) as header:  # reads the header only
            (width, height), jpeg = header.size, header.format == "JPEG"
    except Exception as exc:  # not an image Pillow understands, or a decompression bomb
        raise UnsupportedDocument(f"cannot read image: {exc}") from exc
    area = width * height
    if area > (MAX_JPEG_PIXELS if jpeg else MAX_PNG_PIXELS):
        raise _too_large(width, height)
    how = cv2.IMREAD_COLOR
    if jpeg and area > MAX_PIXELS:
        how = next((f for n, f in ((4, cv2.IMREAD_REDUCED_COLOR_2), (16, cv2.IMREAD_REDUCED_COLOR_4)) if area / n <= MAX_PIXELS),
                   cv2.IMREAD_REDUCED_COLOR_8)
    image = cv2.imdecode(np.frombuffer(data, np.uint8), how)
    if image is None or image.shape[0] * image.shape[1] <= MAX_PIXELS:
        return image
    scale = (MAX_PIXELS / area) ** 0.5
    return cv2.resize(image, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)


def _too_large(width: float, height: float) -> UnsupportedDocument:
    return UnsupportedDocument(
        f"page is too large to process ({width:.0f} x {height:.0f} pixels)", public=TOO_LARGE_MESSAGE
    )


def _load_image(path: Path) -> LoadedPage:
    try:
        image = decode_picture(path.read_bytes())
    except (OSError, cv2.error) as exc:
        raise UnsupportedDocument(f"cannot read image: {exc}") from exc
    if image is None:
        raise UnsupportedDocument("cannot decode image")
    stored = _stored_pages(path, image.shape[0])
    if stored:  # our own stacked image: already fitted and straightened, page by page
        tops, numbers, count = stored
        return LoadedPage(image, count, tops, numbers)
    return LoadedPage(_photo(image), 1)


def _photo(image: np.ndarray) -> np.ndarray:
    return _fit(straighten(_fit(image, MAX_PHOTO_PIXELS)), MAX_PHOTO_PIXELS)  # fit again: a levelled page is a little larger


def _render(page) -> np.ndarray:
    scale = PDF_DPI / 72
    if page.rect.width * scale * page.rect.height * scale > MAX_PIXELS:  # a poster: drawn at the size it is read at
        scale = pdf_render_scale(page.rect.width, page.rect.height)
        pix = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), colorspace=pymupdf.csRGB, alpha=False)
    else:
        pix = page.get_pixmap(dpi=PDF_DPI, colorspace=pymupdf.csRGB, alpha=False)
    rgb = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, 3)
    image = _fit(np.ascontiguousarray(rgb[:, :, ::-1]))
    if not page.get_text().strip():  # a scan: no text layer whose word boxes must stay on these pixels
        image = _photo(image)
    return image


def _stack(images: list[np.ndarray]) -> tuple[np.ndarray, tuple[int, ...]]:
    width = max(i.shape[1] for i in images)
    padded = [cv2.copyMakeBorder(i, 0, 0, 0, width - i.shape[1], cv2.BORDER_CONSTANT, value=(255, 255, 255)) for i in images]
    tops = np.cumsum([0, *(i.shape[0] for i in images[:-1])])
    return (np.vstack(padded) if len(padded) > 1 else images[0]), tuple(int(t) for t in tops)


def _load_pdf(path: Path) -> LoadedPage:
    try:
        with pymupdf.open(path) as doc:
            if doc.needs_pass:
                raise UnsupportedDocument("password-protected PDF")
            if doc.page_count == 0:
                raise UnsupportedDocument("PDF has no pages")
            pages: list[tuple[int, np.ndarray]] = [(1, _render(doc[0]))]
            for index in page_indices(doc.page_count)[1:]:
                try:
                    pages.append((index + 1, _render(doc[index])))
                except Exception:  # a later page that cannot be drawn is left out, and the warning says so
                    continue
            # keep the whole stack under the pixel cap, dropping from the middle (first page and last matter most)
            while len(pages) > 1 and max(i.shape[1] for _, i in pages) * sum(i.shape[0] for _, i in pages) > MAX_PIXELS:
                del pages[-2]
            image, tops = _stack([i for _, i in pages])
            return LoadedPage(image, doc.page_count, tops, tuple(n for n, _ in pages))
    except UnsupportedDocument:
        raise
    except Exception as exc:  # PyMuPDF raises several unrelated error types
        raise UnsupportedDocument(f"cannot read PDF: {exc}") from exc
