"""The AI model for edited areas: DiffNet, a neural network trained to find changed regions in document images, as one ONNX file
(scripts/forensics/export_detector.py makes it; VERIX_TAMPER_MODEL points to it). Off until that file is there.

"Efficient Document Tampering Localization with Multi-Level Discrepancy Features and Unified DCT-Quantization Embedding", ECCV 2026.
Code: MIT. WEIGHTS: CC BY-NC 4.0, NON-COMMERCIAL use only, which is why VERIX does not ship them.

It looks at the original pixels and at the JPEG's own compression numbers, in squares of 512 pixels around the printed values, not at
the whole page: a page of 4 million pixels took 50 s and 3.5 GB, the squares take about 6 s each and 1.1 GB. It gives evidence, not a
verdict: by itself it can make an invoice "suspicious"; "edited" needs a second, different check that points the same way.
"""

import io
import logging
import threading
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

from app.forensics.image_forensics import Box, Value, align, inverse, move, values_on
from app.forensics.model import Finding, Outcome, flagged
from app.forensics.text import overlap
from app.ocr import Word

log = logging.getLogger("verix.forensics")
MARGIN = 48  # pixels a value keeps from the edge of its square
MAX_SQUARES = 10
VALUE_LIMIT = 0.60  # a value counts as marked when a quarter of its box is at least this sure
AREA_LIMIT, AREA_SURE = 400, 0.70  # so does a patch without a readable value: this many pixels over 0.5, and this sure at its peak
ABSENT = "Not available: the AI model is not installed on this server."
_BASIS = np.array([[np.sqrt((1 if u == 0 else 2) / 8) * np.cos((2 * x + 1) * u * np.pi / 16) for x in range(8)] for u in range(8)], np.float32)
_MEAN, _SPREAD = np.array([0.485, 0.455, 0.406], np.float32), np.array([0.229, 0.224, 0.225], np.float32)  # as its authors do


def quantisation(data: bytes) -> np.ndarray:
    """The JPEG's own table of how coarsely each frequency was stored; all ones for a PNG."""
    try:
        with Image.open(io.BytesIO(data)) as image:
            table = (getattr(image, "quantization", None) or {}).get(0)
    except Exception:
        table = None
    return np.array(table, np.int32).reshape(8, 8) if table is not None and len(table) == 64 else np.ones((8, 8), np.int32)


def prepare(square: np.ndarray, table: np.ndarray) -> dict[str, np.ndarray]:
    """The network's three inputs for one BGR square: colours, stored frequencies (0 to 20) and the table."""
    rgb = cv2.cvtColor(square, cv2.COLOR_BGR2RGB)
    grey = np.asarray(Image.fromarray(rgb).convert("L"), np.float32) - 128
    side = grey.shape[0]
    blocks = grey.reshape(side // 8, 8, side // 8, 8).transpose(0, 2, 1, 3)
    waves = np.einsum("ux,abxy,vy->abuv", _BASIS, blocks, _BASIS, optimize=True)
    stored = np.clip(np.abs(np.round(waves / table)), 0, 20).astype(np.int64).transpose(0, 2, 1, 3).reshape(side, side)
    return {
        "x": ((rgb.astype(np.float32) / 255 - _MEAN) / _SPREAD).transpose(2, 0, 1)[None],
        "dct": stored[None], "qt": np.clip(table, 0, 63).astype(np.int64)[None, None],
    }


class Detector:
    """Loaded on first use and kept. One page at a time: it needs about 1.1 GB while it runs."""

    name = "DiffNet"

    def __init__(self, path: Path):
        self.path = Path(path)
        if not self.path.is_file():
            raise ValueError(f"VERIX_TAMPER_MODEL: {self.path.name} does not exist")
        self._session = None
        self._lock = threading.Lock()

    @property
    def side(self) -> int:
        return int(self._open().get_inputs()[0].shape[2])

    def _open(self):
        with self._lock:
            if self._session is None:
                import onnxruntime

                options = onnxruntime.SessionOptions()
                options.enable_cpu_mem_arena = False  # give the memory back after each square
                session = onnxruntime.InferenceSession(str(self.path), options, providers=["CPUExecutionProvider"])
                if {i.name for i in session.get_inputs()} != {"x", "dct", "qt"}:
                    raise ValueError("this ONNX file is not the DiffNet export")
                self._session = session
            return self._session

    def look(self, square: np.ndarray, table: np.ndarray) -> np.ndarray:
        """0..1 for every pixel of the square: how much it looks edited."""
        session = self._open()
        with self._lock:
            return session.run(["prob"], prepare(square, table))[0][0]


def squares(boxes: list[Box], shape: tuple, side: int) -> list[tuple[int, int]]:
    """Left and top of as few squares as cover the boxes, on the JPEG's grid of 8 pixels."""
    out, left = [], list(boxes)
    while left and len(out) < MAX_SQUARES:
        group = left[:1]
        for box in left[1:]:
            both = [*group, box]
            if max(b[2] for b in both) - min(b[0] for b in both) <= side - 2 * MARGIN and max(b[3] for b in both) - min(b[1] for b in both) <= side - 2 * MARGIN:
                group = both
        x = (min(b[0] for b in group) + max(b[2] for b in group)) / 2 - side / 2
        y = (min(b[1] for b in group) + max(b[3] for b in group)) / 2 - side / 2
        out.append((int(max(0, min(x, shape[1] - side))) // 8 * 8, int(max(0, min(y, shape[0] - side))) // 8 * 8))
        left = [b for b in left if b not in group]
    return out


@dataclass(frozen=True)
class Mark:
    box: Box  # on the original picture
    sure: float
    text: str | None  # the value printed there, when one was read


def heat_map(detector: Detector, original: np.ndarray, table: np.ndarray, boxes: list[Box]) -> np.ndarray:
    """0..255 for every pixel of the picture; 0 where the model did not look."""
    side, heat = detector.side, np.zeros(original.shape[:2], np.uint8)
    for x, y in squares(boxes, original.shape, side):
        part = original[y:y + side, x:x + side]
        square = np.full((side, side, 3), 255, np.uint8)
        square[:part.shape[0], :part.shape[1]] = part
        sure = (detector.look(square, table)[:part.shape[0], :part.shape[1]] * 255).astype(np.uint8)
        heat[y:y + side, x:x + side] = np.maximum(heat[y:y + side, x:x + side], sure)
    return heat


def marks(heat: np.ndarray, values: list[Value]) -> list[Mark]:
    found = []
    for value in values:
        x0, y0, x1, y1 = value.box
        area = heat[y0:y1, x0:x1]
        sure = float(np.percentile(area, 75)) / 255 if area.size else 0.0
        if sure >= VALUE_LIMIT:
            found.append(Mark(value.box, sure, value.text))
    count, _, stats, _ = cv2.connectedComponentsWithStats((heat > 127).astype(np.uint8))
    for i in range(1, count):
        x, y, w, h, area = (int(v) for v in stats[i])
        peak = float(heat[y:y + h, x:x + w].max()) / 255
        if area >= AREA_LIMIT and peak >= AREA_SURE and not any(overlap((x, y, x + w, y + h), m.box) > 0.2 for m in found):
            near = next((v.text for v in values if overlap((x, y, x + w, y + h), v.box) > 0.2), None)
            found.append(Mark((x, y, x + w, y + h), peak, near))
    return sorted(found, key=lambda m: -m.sure)


def check(
    detector: Detector | None, original: np.ndarray, data: bytes, words: list[Word], page: np.ndarray, number: int = 1, top: int = 0,
    places: list[Box] | None = None,
) -> tuple[Outcome, np.ndarray | None]:
    """`data`: the picture as it is stored (its JPEG table is part of the evidence). `places`: boxes of further main values on the stored page."""
    if detector is None:
        return Outcome("image_detector", "unavailable", ABSENT), None
    matrix = align(page, original)
    if matrix is None:
        return Outcome("image_detector", "not_run", "The straightened page could not be matched to the original picture."), None
    local = [Word(w.text, w.conf, (w.bbox[0], w.bbox[1] - top, w.bbox[2], w.bbox[3] - top), w.page) for w in words if w.page == number]
    values = [v for v in values_on(local, matrix, original.shape) if v.value]
    further = [move((b[0], b[1] - top, b[2], b[3] - top), matrix) for b in places or [] if 0 <= b[1] - top < page.shape[0]]
    boxes = [v.box for v in values] + further
    if not boxes:
        return Outcome("image_detector", "not_applicable", "No amount or main detail was found on the page to look at."), None
    heat = heat_map(detector, original, quantisation(data), boxes)
    found = marks(heat, values)
    if not found:
        return Outcome("image_detector", "passed", "The AI model (DiffNet) sees no edited area around the amounts and main details."), heat
    if len(found) > max(4, len(boxes) // 3):
        return Outcome("image_detector", "inconclusive", "The AI model reacts to much of this page, so it says nothing about one value."), heat
    back = inverse(matrix)
    findings = []
    for mark in found[:4]:
        x0, y0, x1, y1 = move(mark.box, back)
        where = f"“{mark.text}”" if mark.text else "an area without a readable value"
        findings.append(Finding(
            check="image_detector", strength="moderate", title="The AI model marks a value as edited" if mark.text else "The AI model marks an area as edited",
            detail=f"DiffNet, trained on edited documents, marks {where} (score {mark.sure:.2f} on its own scale of 0 to 1, which is not a probability). It is a strong hint, not proof.",
            after=mark.text, page=number, bbox=[max(0, x0), max(0, y0 + top), max(1, x1), max(1, y1 + top)],
        ))
    return flagged("image_detector", f"The AI model marks {len(found)} place(s) as edited.", findings), heat


def picture(heat: np.ndarray, original: np.ndarray) -> bytes:
    scale = min(1.0, 1200 / max(original.shape[:2]))
    size = (round(original.shape[1] * scale), round(original.shape[0] * scale))
    grey = cv2.cvtColor(cv2.cvtColor(cv2.resize(original, size, interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2GRAY), cv2.COLOR_GRAY2BGR)
    level = cv2.resize(heat, size, interpolation=cv2.INTER_AREA)[:, :, None].astype(np.float32) / 255
    level = np.clip((level - 0.3) / 0.7, 0, 1)  # what the model is unsure about stays grey
    mixed = np.clip(grey * (1 - 0.75 * level) + np.array([40, 40, 220], np.float32) * 0.75 * level, 0, 255).astype(np.uint8)
    return cv2.imencode(".jpg", mixed, [cv2.IMWRITE_JPEG_QUALITY, 82])[1].tobytes()
