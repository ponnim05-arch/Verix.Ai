"""Load an uploaded document into a BGR uint8 page image (page 1 only)."""

from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np
import pymupdf
from PIL import Image

SUPPORTED_SUFFIXES = {".pdf", ".png", ".jpg", ".jpeg"}
PDF_DPI = 200
MAX_PIXELS = 40_000_000  # an A4 page at 200 dpi is about 3.9 million


class UnsupportedDocument(Exception):
    """The file is not a supported type, cannot be decoded, or is too large to process."""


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


def _too_large(width: float, height: float) -> UnsupportedDocument:
    return UnsupportedDocument(f"page is too large to process ({width:.0f} x {height:.0f} pixels)")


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
    return image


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
            return LoadedPage(np.ascontiguousarray(rgb[:, :, ::-1]), doc.page_count)
    except UnsupportedDocument:
        raise
    except Exception as exc:  # PyMuPDF raises several unrelated error types
        raise UnsupportedDocument(f"cannot read PDF: {exc}") from exc
