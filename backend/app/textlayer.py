"""Words from a PDF's own text layer, in the pixel coordinates of the page image the loader renders.

This is a second reading of the page, never merged silently with OCR: the healing loop uses it as one
strategy and the verification gate decides. A page with no text layer (a scan) returns None.
"""

from pathlib import Path

import pymupdf

from app.loader import LoadedPage, pdf_render_scale
from app.ocr import Word

TEXT_LAYER_CONFIDENCE = 1.0  # the text is exact as stored; whether it is right for THIS invoice is the gate's call


def text_words(path: Path, loaded: LoadedPage | None = None) -> list[Word] | None:
    """Words of the text layer of the pages `loaded` holds (page 1 without it), boxes scaled and placed like
    load_first_page's image, or None (no layer, not a PDF)."""
    path = Path(path)
    if path.suffix.lower() != ".pdf":
        return None
    try:
        with pymupdf.open(path) as doc:
            if doc.needs_pass or doc.page_count == 0:
                return None
            words = []
            for number, top in zip(loaded.numbers, loaded.tops) if loaded else [(1, 0)]:
                page = doc[number - 1]
                scale = pdf_render_scale(page.rect.width, page.rect.height)
                words += [
                    Word(text, TEXT_LAYER_CONFIDENCE,
                         (round(x0 * scale), round(y0 * scale) + top, round(x1 * scale), round(y1 * scale) + top), number)
                    for x0, y0, x1, y1, text, *_ in page.get_text("words")
                    if text.strip()
                ]
    except Exception:  # unreadable or corrupt: no second reading, the OCR path is unaffected
        return None
    return words or None
