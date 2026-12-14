"""Load an uploaded document into BGR uint8 page images."""

from pathlib import Path

import cv2
import pymupdf
import numpy as np

SUPPORTED_SUFFIXES = {".pdf", ".png", ".jpg", ".jpeg"}
PDF_DPI = 200


class UnsupportedDocument(Exception):
    """The file is not a supported type or cannot be decoded."""


def load_pages(path: Path) -> list[np.ndarray]:
    path = Path(path)
    suffix = path.suffix.lower()
    if suffix not in SUPPORTED_SUFFIXES:
        raise UnsupportedDocument(f"unsupported file type: {suffix or 'none'}")
    if suffix == ".pdf":
        return _load_pdf(path)
    return [_load_image(path)]


def _load_image(path: Path) -> np.ndarray:
    try:
        data = np.frombuffer(path.read_bytes(), dtype=np.uint8)
        image = cv2.imdecode(data, cv2.IMREAD_COLOR)
    except (OSError, cv2.error) as exc:
        raise UnsupportedDocument(f"cannot read image: {exc}") from exc
    if image is None:
        raise UnsupportedDocument("cannot decode image")
    return image


def _load_pdf(path: Path) -> list[np.ndarray]:
    try:
        with pymupdf.open(path) as doc:
            if doc.needs_pass:
                raise UnsupportedDocument("password-protected PDF")
            if doc.page_count == 0:
                raise UnsupportedDocument("PDF has no pages")
            pages = []
            for page in doc:
                pix = page.get_pixmap(dpi=PDF_DPI, colorspace=pymupdf.csRGB, alpha=False)
                rgb = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, 3)
                pages.append(np.ascontiguousarray(rgb[:, :, ::-1]))
            return pages
    except UnsupportedDocument:
        raise
    except Exception as exc:  # PyMuPDF raises several unrelated error types
        raise UnsupportedDocument(f"cannot read PDF: {exc}") from exc
