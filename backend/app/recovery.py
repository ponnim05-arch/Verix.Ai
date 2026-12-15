"""Bounded recovery chain: enhance + re-read, enlarged re-read, then an optional vision model."""

import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

import cv2
import numpy as np

from app.ocr import BBox, ocr_region
from app.schema import Attempt

CROP_PAD = 12
MAX_DESKEW_DEGREES = 10.0


class VisionProvider(Protocol):
    def read_region(self, image: np.ndarray, field: str) -> str | None: ...


class NullVisionProvider:
    """Used when no vision key is configured: always declines, so the field goes to review."""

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


def enhance(image: np.ndarray) -> np.ndarray:
    """Denoise, boost contrast and straighten slight skew. Same shape and dtype as the input."""
    if image.size == 0:
        return image.copy()
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    gray = cv2.fastNlMeansDenoising(gray, None, 10, 7, 21)
    gray = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8)).apply(gray)
    angle = _skew_angle(gray)
    if angle:
        h, w = gray.shape
        matrix = cv2.getRotationMatrix2D((w / 2, h / 2), angle, 1.0)
        gray = cv2.warpAffine(
            gray, matrix, (w, h), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE
        )
    return cv2.cvtColor(gray, cv2.COLOR_GRAY2BGR)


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


def _vision(image: np.ndarray, field: str, bbox: BBox, vision: VisionProvider):
    reply = vision.read_region(_crop(image, bbox), field)
    if not isinstance(reply, str) or not reply.strip():
        return None, None
    return reply.strip(), None  # vision models report no confidence


_STEPS = (
    ("enhance_reocr", _enhance_reocr),
    ("alt_ocr", _alt_ocr),
    ("vision_model", _vision),
)


def recover_field(
    image: np.ndarray,
    field: str,
    bbox: BBox,
    *,
    accept: Callable[[str], str | None],
    vision: VisionProvider,
    budget: RecoveryBudget = RecoveryBudget(),
    clock: Callable[[], float] = time.monotonic,
) -> RecoveryOutcome:
    """Re-read `field` until `accept` confirms a reading or the budget runs out. Never raises."""
    start = clock()
    attempts: list[Attempt] = []
    for method, read in _STEPS:
        if len(attempts) >= budget.max_attempts:
            break
        if attempts and clock() - start > budget.max_seconds:
            break
        try:
            text, conf = read(image, field, bbox, vision)
        except Exception:  # any provider or decoder failure is just a failed attempt
            text, conf = None, None
        attempts.append(Attempt(attempt=len(attempts) + 1, method=method, result=text, confidence=conf))
        if text is not None:
            try:
                note = accept(text)
            except Exception:  # a rule that cannot evaluate a reading has not confirmed it
                note = None
            if note:
                return RecoveryOutcome(text, note, attempts)
    return RecoveryOutcome(None, None, attempts)
