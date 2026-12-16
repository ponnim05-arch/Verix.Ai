"""Load an uploaded document into a BGR uint8 page image (page 1 only)."""

from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np
import pymupdf
from PIL import Image

SUPPORTED_SUFFIXES = {".pdf", ".png", ".jpg", ".jpeg"}
PDF_DPI = 200
MAX_PIXELS = 16_000_000  # decoding cap; an A4 page at 200 dpi is about 3.9 million
MAX_SIDE = 4000  # a larger accepted page is downscaled to this long side before OCR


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


def load_first_page(path: Path) -> LoadedPage:
    path = Path(path)
    suffix = path.suffix.lower()
    if suffix not in SUPPORTED_SUFFIXES:
        raise UnsupportedDocument(f"unsupported file type: {suffix or 'none'}")
    if suffix == ".pdf":
        return _load_pdf(path)
    return LoadedPage(_load_image(path), 1)


def _fit(image: np.ndarray) -> np.ndarray:
    """Downscale so the long side is at most MAX_SIDE. Done before OCR, so every bbox and the stored image agree."""
    height, width = image.shape[:2]
    longest = max(height, width)
    if longest <= MAX_SIDE:
        return image
    scale = MAX_SIDE / longest
    size = (max(1, round(width * scale)), max(1, round(height * scale)))
    return cv2.resize(image, size, interpolation=cv2.INTER_AREA)


def pdf_render_scale(width_pt: float, height_pt: float) -> float:
    """Points -> pixels of the page image `load_first_page` returns: PDF_DPI, then the MAX_SIDE downscale.
    The text-layer words use it so their boxes sit on the same pixels as the OCR words."""
    scale = PDF_DPI / 72
    longest = max(width_pt, height_pt) * scale
    return scale * (MAX_SIDE / longest if longest > MAX_SIDE else 1.0)


def _too_large(width: float, height: float) -> UnsupportedDocument:
    return UnsupportedDocument(
        f"page is too large to process ({width:.0f} x {height:.0f} pixels)", public=TOO_LARGE_MESSAGE
    )


def _load_image(path: Path) -> np.ndarray:
    try:
        with Image.open(path) as header:  # reads the header only
            width, height = header.size
    except Exception as exc:  # not an image Pillow understands, or a decompression bomb
        raise UnsupportedDocument(f"cannot read image: {exc}") from exc
    if width * height > MAX_PIXELS:
        raise _too_large(width, height)
    try:
        data = np.frombuffer(path.read_bytes(), dtype=np.uint8)
        image = cv2.imdecode(data, cv2.IMREAD_COLOR)
    except (OSError, cv2.error) as exc:
        raise UnsupportedDocument(f"cannot read image: {exc}") from exc
    if image is None:
        raise UnsupportedDocument("cannot decode image")
    return _fit(image)


def _load_pdf(path: Path) -> LoadedPage:
    try:
        with pymupdf.open(path) as doc:
            if doc.needs_pass:
                raise UnsupportedDocument("password-protected PDF")
            if doc.page_count == 0:
                raise UnsupportedDocument("PDF has no pages")
            page = doc[0]
            scale = PDF_DPI / 72
            width, height = page.rect.width * scale, page.rect.height * scale
            if width * height > MAX_PIXELS:
                raise _too_large(width, height)
            pix = page.get_pixmap(dpi=PDF_DPI, colorspace=pymupdf.csRGB, alpha=False)
            rgb = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, 3)
            return LoadedPage(_fit(np.ascontiguousarray(rgb[:, :, ::-1])), doc.page_count)
    except UnsupportedDocument:
        raise
    except Exception as exc:  # PyMuPDF raises several unrelated error types
        raise UnsupportedDocument(f"cannot read PDF: {exc}") from exc
