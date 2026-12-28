"""The optional pretrained tampering detector: TruFor as an ONNX file (scripts/forensics/export_detector.py). Off by default.

It is advice only. Its finding is "moderate", so it can make an invoice Suspicious but never Potentially forged by itself, and
when it is missing or fails the report says "not run". Its score for the whole page is not used: on receipts it was about as
high for genuine pages as for forged ones. What helps is where its map lights up, so only the amounts are looked at.
Licence of TruFor: nonprofit use only.
"""

import logging
import threading
from pathlib import Path

import cv2
import numpy as np

from app.forensics.image_forensics import Value, align, inverse, move, values_on
from app.forensics.model import Finding, Outcome, flagged
from app.ocr import Word

log = logging.getLogger("verix.forensics")
MAX_SIDE = 1400  # larger pages are shrunk: time and memory grow with the area
MAP_LIMIT = 0.55  # mean of the map over an amount's box
ABOVE_OTHERS = 0.55  # and this far above the middle amount of the page (a genuine receipt reached 0.50)
ABSENT = "The optional pretrained detector is not installed on this server."


class Detector:
    """Loaded on first use and kept. One page at a time: it needs about 3 GB while it runs."""

    def __init__(self, path: Path):
        self.path = Path(path)
        if not self.path.is_file():
            raise ValueError(f"VERIX_TAMPER_MODEL: {self.path.name} does not exist")
        self._session = None
        self._lock = threading.Lock()

    def heat(self, image: np.ndarray) -> np.ndarray:
        """0..1 for every pixel of the BGR picture: how much it looks pasted or painted."""
        height, width = image.shape[:2]
        scale = min(1.0, MAX_SIDE / max(height, width))
        small = cv2.resize(image, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA) if scale < 1 else image
        rgb = small[:, :, ::-1].transpose(2, 0, 1)[None].astype(np.float32) / 256  # as its authors do
        with self._lock:
            if self._session is None:
                import onnxruntime

                options = onnxruntime.SessionOptions()
                options.enable_cpu_mem_arena = False  # give the memory back after each page
                self._session = onnxruntime.InferenceSession(str(self.path), options, providers=["CPUExecutionProvider"])
            heat = self._session.run(None, {"rgb": rgb})[0][0]
        return cv2.resize(heat, (width, height), interpolation=cv2.INTER_LINEAR)


def judge(heat: np.ndarray, values: list[Value]) -> list[tuple[Value, float]]:
    amounts = [(v, float(heat[v.box[1]:v.box[3], v.box[0]:v.box[2]].mean())) for v in values if v.value]
    if len(amounts) < 2:
        return []
    middle = float(np.median([s for _, s in amounts]))
    return [(v, s) for v, s in amounts if s >= MAP_LIMIT and s - middle >= ABOVE_OTHERS]


def check(detector: Detector | None, original: np.ndarray, words: list[Word], page: np.ndarray, number: int = 1, top: int = 0) -> tuple[Outcome, np.ndarray | None]:
    if detector is None:
        return Outcome("image_detector", "not_run", ABSENT), None
    local = [Word(w.text, w.conf, (w.bbox[0], w.bbox[1] - top, w.bbox[2], w.bbox[3] - top), w.page) for w in words if w.page == number]
    matrix = align(page, original)
    values = values_on(local, matrix, original.shape) if matrix is not None else []
    if sum(v.value for v in values) < 2:
        return Outcome("image_detector", "not_applicable", "Too few amounts could be read to compare them with each other."), None
    heat = detector.heat(original)
    found = judge(heat, values)
    if not found:
        return Outcome("image_detector", "passed", "The pretrained detector (TruFor) sees nothing unusual at the amounts."), heat
    if len(found) > max(2, sum(v.value for v in values) // 4):
        return Outcome("image_detector", "not_applicable", "The detector reacts to much of this page, so it says nothing about one amount."), heat
    back = inverse(matrix)
    findings = []
    for value, score in found:
        x0, y0, x1, y1 = move(value.box, back)
        findings.append(Finding(
            check="image_detector", strength="moderate", title="The pretrained detector marks an amount as edited",
            detail=f"TruFor's map is high over “{value.text}” ({score:.2f} of 1) and low over the other amounts. It is a hint, not proof.",
            after=value.text, page=number, bbox=[max(0, x0), max(0, y0 + top), max(1, x1), max(1, y1 + top)],
        ))
    return flagged("image_detector", f"The pretrained detector marks {len(findings)} amount(s).", findings), heat


def picture(heat: np.ndarray, original: np.ndarray) -> bytes:
    scale = min(1.0, 1200 / max(original.shape[:2]))
    size = (round(original.shape[1] * scale), round(original.shape[0] * scale))
    grey = cv2.cvtColor(cv2.cvtColor(cv2.resize(original, size, interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2GRAY), cv2.COLOR_GRAY2BGR)
    level = cv2.resize(heat, size)[:, :, None]
    mixed = np.clip(grey * (1 - 0.75 * level) + np.array([40, 40, 220], np.float32) * 0.75 * level, 0, 255).astype(np.uint8)
    return cv2.imencode(".jpg", mixed, [cv2.IMWRITE_JPEG_QUALITY, 82])[1].tobytes()
