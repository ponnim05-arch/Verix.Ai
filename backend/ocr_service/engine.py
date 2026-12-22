"""The PaddleOCR engine. Imported lazily: the service's tests (and VERIX itself) never need paddle installed."""

import os


class PaddleEngine:
    """Callable: BGR image -> iterable of (text, score, (x0, y0, x1, y1))."""

    def __init__(self) -> None:
        # VERIX sets OMP_THREAD_LIMIT=1 for Tesseract; with it set PaddleOCR's recogniser returns garbage characters
        # (measured), so this process must not carry it.
        os.environ.pop("OMP_THREAD_LIMIT", None)
        from paddleocr import PaddleOCR

        self._ocr = PaddleOCR(use_doc_orientation_classify=False, use_doc_unwarping=False, use_textline_orientation=False)

    def __call__(self, image):
        for page in self._ocr.predict(image):
            yield from zip(page["rec_texts"], page["rec_scores"], (tuple(int(v) for v in b) for b in page["rec_boxes"]))
