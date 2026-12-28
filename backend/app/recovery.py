"""Re-reading a field's source region: image clean-up steps, an enlarged re-read and an optional vision model.

The steps (see STEP_FUNCTIONS) are: `enhance_reocr` (denoise + contrast + deskew together), `alt_ocr` (enlarge 2x:
the resolution step), and the single-purpose `preprocess_contrast`, `preprocess_deskew`, `preprocess_binarize`,
then `vision_model`. Which of them are tried, and in what order, is the healing loop's choice per error category
(`diagnose.STRATEGIES`, `heal.heal_document`). A step only produces a reading: nothing here ever accepts a value;
the healing loop's verification gate decides.
"""

from typing import Protocol

import cv2
import numpy as np
import pytesseract

from app.ocr import BBox, ocr_region

CROP_PAD = 12
DATE_CHARS = "0123456789/.-"
GSTIN_CHARS = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
SMALL_CROP = 40  # px: a crop lower than this is enlarged 3x, not 2x
MAX_DESKEW_DEGREES = 10.0
MIN_DESKEW_DEGREES = 0.5  # a smaller skew changes nothing, so the deskew step is not worth an attempt


class VisionProvider(Protocol):
    def read_region(self, image: np.ndarray, field: str) -> str | None: ...


class NullVisionProvider:
    """Used when no vision key is configured: always declines, so the field is left to the other strategies."""

    def read_region(self, image: np.ndarray, field: str) -> str | None:
        return None


def _skew_angle(gray: np.ndarray) -> float:
    _, ink = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    ys, xs = np.nonzero(ink)
    if len(xs) < 50:
        return 0.0
    points = np.column_stack((xs, ys)).astype(np.float32)
    angle = cv2.minAreaRect(points)[-1]
    if angle > 45:
        angle -= 90
    return float(angle) if abs(angle) <= MAX_DESKEW_DEGREES else 0.0


def _rotate(gray: np.ndarray, angle: float) -> np.ndarray:
    if not angle:
        return gray
    h, w = gray.shape
    matrix = cv2.getRotationMatrix2D((w / 2, h / 2), angle, 1.0)
    return cv2.warpAffine(gray, matrix, (w, h), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)


def enhance(image: np.ndarray) -> np.ndarray:
    """Denoise, boost contrast and straighten slight skew. Same shape and dtype as the input."""
    if image.size == 0:
        return image.copy()
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    gray = cv2.fastNlMeansDenoising(gray, None, 10, 7, 21)
    gray = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8)).apply(gray)
    gray = _rotate(gray, _skew_angle(gray))
    return cv2.cvtColor(gray, cv2.COLOR_GRAY2BGR)


def contrast(image: np.ndarray) -> np.ndarray:
    """Contrast only: stretch the range, then adaptive histogram equalisation. Same shape and dtype."""
    if image.size == 0:
        return image.copy()
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    gray = cv2.normalize(gray, None, 0, 255, cv2.NORM_MINMAX)
    gray = cv2.createCLAHE(clipLimit=3.0, tileGridSize=(4, 4)).apply(gray)
    return cv2.cvtColor(gray, cv2.COLOR_GRAY2BGR)


def deskew(image: np.ndarray) -> np.ndarray:
    """Rotation correction only. Same shape and dtype; unchanged when no skew is detected."""
    if image.size == 0:
        return image.copy()
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    return cv2.cvtColor(_rotate(gray, _skew_angle(gray)), cv2.COLOR_GRAY2BGR)


def binarize(image: np.ndarray) -> np.ndarray:
    """Black text on white by Otsu thresholding after a light blur. Same shape and dtype."""
    if image.size == 0:
        return image.copy()
    gray = cv2.GaussianBlur(cv2.cvtColor(image, cv2.COLOR_BGR2GRAY), (3, 3), 0)
    _, bw = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    return cv2.cvtColor(bw, cv2.COLOR_GRAY2BGR)


def _crop(image: np.ndarray, bbox: BBox) -> np.ndarray:
    h, w = image.shape[:2]
    x0, y0 = max(bbox[0] - CROP_PAD, 0), max(bbox[1] - CROP_PAD, 0)
    x1, y1 = min(bbox[2] + CROP_PAD, w), min(bbox[3] + CROP_PAD, h)
    return image[y0:y1, x0:x1]


def _read_whole(crop: np.ndarray, psm: int, whitelist: str | None = None) -> tuple[str | None, float | None]:
    if crop.size == 0:
        return None, None
    word = ocr_region(crop, (0, 0, crop.shape[1], crop.shape[0]), psm=psm, whitelist=whitelist)
    return (word.text, word.conf) if word else (None, None)


def _enhance_reocr(image: np.ndarray, field: str, bbox: BBox, vision: VisionProvider):
    return _read_whole(enhance(_crop(image, bbox)), psm=7)


def _alt_ocr(image: np.ndarray, field: str, bbox: BBox, vision: VisionProvider):
    crop = _crop(image, bbox)
    if crop.size == 0:
        return None, None
    if field == "date":
        # a numeric date: one text line of digits and separators, a small crop enlarged 3x (as one "word", psm 8,
        # Tesseract dropped the slashes: '1102/2019'). A month-name date simply reads nothing here.
        factor = 3 if crop.shape[0] < SMALL_CROP else 2
        enlarged = cv2.resize(crop, None, fx=factor, fy=factor, interpolation=cv2.INTER_CUBIC)
        return _read_whole(enlarged, psm=7, whitelist=DATE_CHARS)
    if field == "gstin":  # one word of capitals and digits; the check character decides whether it was read right
        enlarged = cv2.resize(crop, None, fx=3, fy=3, interpolation=cv2.INTER_CUBIC)
        return _read_whole(enlarged, psm=7, whitelist=GSTIN_CHARS)
    enlarged = cv2.resize(crop, None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)
    return _read_whole(enlarged, psm=8)


def _preprocess_contrast(image: np.ndarray, field: str, bbox: BBox, vision: VisionProvider):
    return _read_whole(contrast(_crop(image, bbox)), psm=7)


def _preprocess_deskew(image: np.ndarray, field: str, bbox: BBox, vision: VisionProvider):
    return _read_whole(deskew(_crop(image, bbox)), psm=7)


def _preprocess_binarize(image: np.ndarray, field: str, bbox: BBox, vision: VisionProvider):
    return _read_whole(binarize(_crop(image, bbox)), psm=7)


def _vision(image: np.ndarray, field: str, bbox: BBox, vision: VisionProvider):
    reply = vision.read_region(_crop(image, bbox), field)
    if not isinstance(reply, str) or not reply.strip():
        return None, None
    return reply.strip(), None  # vision models report no confidence


STEP_FUNCTIONS = {
    "enhance_reocr": _enhance_reocr,
    "alt_ocr": _alt_ocr,
    "preprocess_contrast": _preprocess_contrast,
    "preprocess_deskew": _preprocess_deskew,
    "preprocess_binarize": _preprocess_binarize,
    "vision_model": _vision,
}


def skewed(image: np.ndarray, bbox: BBox) -> bool:
    """True when the crop of `bbox` is skewed enough for the deskew step to change anything."""
    try:
        crop = _crop(image, bbox)
        skew = _skew_angle(cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)) if crop.size else 0.0
    except Exception:
        return False
    return abs(skew) >= MIN_DESKEW_DEGREES


def read_step(method: str, image: np.ndarray, field: str, bbox: BBox, vision: VisionProvider) -> tuple[str | None, float | None]:
    """One re-read of `field`'s region: (text, OCR confidence). Any failure is (None, None), except
    TesseractNotFoundError (OCR is not installed: the caller must say so, not log a string of failed attempts)."""
    try:
        return STEP_FUNCTIONS[method](image, field, bbox, vision)
    except pytesseract.TesseractNotFoundError:
        raise
    except Exception:  # any provider or decoder failure is just a failed attempt
        return None, None
