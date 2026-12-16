"""Bounded recovery: re-read a field's source region with image clean-up steps, then an optional vision model.

The steps (see STEP_FUNCTIONS) are: `enhance_reocr` (denoise + contrast + deskew together), `alt_ocr` (enlarge 2x:
the resolution step), and the single-purpose `preprocess_contrast`, `preprocess_deskew`, `preprocess_binarize`,
then `vision_model`. Which of them are tried, and in what order, is chosen by the caller per error category
(`diagnose.STRATEGIES`); `plan_steps` fits that ladder to the attempt budget. A reading is accepted only when the
caller's `accept` callback (a confirming rule) confirms it: nothing here ever accepts a value on its own.
"""

import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field as dataclass_field
from typing import Protocol

import cv2
import numpy as np
import pytesseract

from app.ocr import BBox, ocr_region
from app.schema import Attempt, ValidationState

CROP_PAD = 12
MAX_DESKEW_DEGREES = 10.0
MIN_DESKEW_DEGREES = 0.5  # a smaller skew changes nothing, so the deskew step is not worth an attempt
DEFAULT_STEPS = ("enhance_reocr", "alt_ocr", "vision_model")


class VisionProvider(Protocol):
    def read_region(self, image: np.ndarray, field: str) -> str | None: ...


class NullVisionProvider:
    """Used when no vision key is configured: always declines, so the field is left to the other strategies."""

    def read_region(self, image: np.ndarray, field: str) -> str | None:
        return None


@dataclass(frozen=True)
class RecoveryBudget:
    max_attempts: int = 3
    max_seconds: float = 15.0


@dataclass
class RecoveryOutcome:
    value: str | None
    verification: str | None
    attempts: list[Attempt]
    validations: list[ValidationState] = dataclass_field(default_factory=list)  # one per attempt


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


def _read_whole(crop: np.ndarray, psm: int) -> tuple[str | None, float | None]:
    if crop.size == 0:
        return None, None
    word = ocr_region(crop, (0, 0, crop.shape[1], crop.shape[0]), psm=psm)
    return (word.text, word.conf) if word else (None, None)


def _enhance_reocr(image: np.ndarray, field: str, bbox: BBox, vision: VisionProvider):
    return _read_whole(enhance(_crop(image, bbox)), psm=7)


def _alt_ocr(image: np.ndarray, field: str, bbox: BBox, vision: VisionProvider):
    crop = _crop(image, bbox)
    if crop.size == 0:
        return None, None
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


def plan_steps(ladder: Sequence[str] | None, max_attempts: int) -> list[str]:
    """Fit an ordered ladder to the attempt budget. None = the default chain (enhance, enlarge, vision).

    When the ladder is longer than the budget, the last slot is kept for the vision model (if the ladder has
    one and at least two attempts are allowed): the cheap steps come first, the vision model is the last resort.
    """
    steps = list(DEFAULT_STEPS if ladder is None else ladder)
    if len(steps) <= max_attempts:
        return steps
    if "vision_model" in steps and max_attempts >= 2:
        return [s for s in steps if s != "vision_model"][: max_attempts - 1] + ["vision_model"]
    return steps[:max_attempts]


def recover_field(
    image: np.ndarray,
    field: str,
    bbox: BBox,
    *,
    accept: Callable[[str], str | None],
    vision: VisionProvider,
    budget: RecoveryBudget = RecoveryBudget(),
    clock: Callable[[], float] = time.monotonic,
    steps: Sequence[str] | None = None,
    judge: Callable[[str], ValidationState] | None = None,
) -> RecoveryOutcome:
    """Re-read `field` until `accept` confirms a reading or the budget runs out.

    Never raises, except TesseractNotFoundError (OCR is not installed).

    `steps` is the ordered ladder to try (default: enhance, enlarge, vision). `judge` says how a reading that
    was NOT accepted fares against the rules (passed/failed/not_checked); it only labels the attempt.
    """
    start = clock()
    ladder = list(DEFAULT_STEPS if steps is None else steps)
    if "preprocess_deskew" in ladder:  # only worth an attempt when the crop really is skewed
        try:
            crop = _crop(image, bbox)
            skew = _skew_angle(cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)) if crop.size else 0.0
        except Exception:
            skew = 0.0
        if abs(skew) < MIN_DESKEW_DEGREES:
            ladder.remove("preprocess_deskew")
    attempts: list[Attempt] = []
    validations: list[ValidationState] = []
    for method in plan_steps(ladder, budget.max_attempts):
        if attempts and clock() - start > budget.max_seconds:
            break
        try:
            text, conf = STEP_FUNCTIONS[method](image, field, bbox, vision)
        except pytesseract.TesseractNotFoundError:
            raise  # nothing can be read at all: the caller must say so, not log a string of failed attempts
        except Exception:  # any provider or decoder failure is just a failed attempt
            text, conf = None, None
        attempts.append(Attempt(attempt=len(attempts) + 1, method=method, result=text, confidence=conf))
        note = None
        if text is not None:
            try:
                note = accept(text)
            except Exception:  # a rule that cannot evaluate a reading has not confirmed it
                note = None
        if note:
            validations.append("passed")
            return RecoveryOutcome(text, note, attempts, validations)
        verdict: ValidationState = "not_checked"
        if text is not None and judge is not None:
            try:
                verdict = judge(text)
            except Exception:
                verdict = "not_checked"
        validations.append(verdict)
    return RecoveryOutcome(None, None, attempts, validations)
