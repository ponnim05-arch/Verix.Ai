"""Turn a photographed or scanned page upright and level its text lines, before anything reads it.

A page that is already straight is returned as the very same array: nothing is resampled unless it has to be.
"""

import cv2
import numpy as np
import pytesseract
from pytesseract import Output

MIN_TURN_CONFIDENCE = 2.0  # Tesseract's orientation score; below this the page is left as it is
MIN_TILT_DEGREES = 0.7  # a smaller tilt is read fine, and resampling would only soften the page
MAX_TILT_DEGREES = 10.0
MIN_GAIN = 1.15  # levelling must make the text rows this much sharper than they are now
_SEARCH_SIDE = 1000  # tilt and light are measured on a small copy
MIN_EVEN = 0.75  # the darkest paper must be at least this bright next to the brightest
_PAPER_WINDOW = 41
_HARD_STEP, _HARD_SHARE = 25, 0.001  # a brightness jump this big over 8 px, on more than 0.1 % of the page, is print
_TURNS = {90: cv2.ROTATE_90_CLOCKWISE, 180: cv2.ROTATE_180, 270: cv2.ROTATE_90_COUNTERCLOCKWISE}


def _turn(image: np.ndarray) -> int:
    """Degrees clockwise that make the text upright: 0, 90, 180 or 270. 0 when Tesseract cannot tell."""
    try:
        found = pytesseract.image_to_osd(cv2.cvtColor(image, cv2.COLOR_BGR2RGB), output_type=Output.DICT)
    except Exception:  # too little text, or no orientation data installed: not a reason to fail the upload
        return 0
    return int(found["rotate"]) if float(found["orientation_conf"]) >= MIN_TURN_CONFIDENCE else 0


def _rotate(image: np.ndarray, degrees: float, border: tuple[int, int, int]) -> np.ndarray:
    """Rotate counter-clockwise by `degrees` on a canvas grown so that no corner is cut off."""
    height, width = image.shape[:2]
    matrix = cv2.getRotationMatrix2D((width / 2, height / 2), degrees, 1.0)
    cos, sin = abs(matrix[0, 0]), abs(matrix[0, 1])
    new_width, new_height = int(height * sin + width * cos), int(height * cos + width * sin)
    matrix[0, 2] += new_width / 2 - width / 2
    matrix[1, 2] += new_height / 2 - height / 2
    return cv2.warpAffine(image, matrix, (new_width, new_height), flags=cv2.INTER_CUBIC,
                          borderMode=cv2.BORDER_CONSTANT, borderValue=border)


def tilt(image: np.ndarray) -> float:
    """Degrees to rotate counter-clockwise so the text rows are level (0.0 when they already are).

    Level rows give the row sums of the ink their sharpest peaks; the angle with the sharpest peaks wins.
    """
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    scale = min(1.0, _SEARCH_SIDE / max(gray.shape))
    if scale < 1.0:
        gray = cv2.resize(gray, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    # adaptive, so a shadow or a coloured bar is not counted as one solid block of ink
    ink = cv2.adaptiveThreshold(gray, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY_INV, 25, 15)
    if cv2.countNonZero(ink) < 200:
        return 0.0
    height, width = ink.shape
    side = int((height**2 + width**2) ** 0.5) + 1
    canvas = np.zeros((side, side), np.uint8)
    top, left = (side - height) // 2, (side - width) // 2
    canvas[top : top + height, left : left + width] = ink

    def sharpness(angle: float) -> float:
        matrix = cv2.getRotationMatrix2D((side / 2, side / 2), angle, 1.0)
        rows = cv2.warpAffine(canvas, matrix, (side, side), flags=cv2.INTER_NEAREST).sum(axis=1, dtype=np.float64)
        return float(np.sum(np.diff(rows) ** 2))

    angles = [a / 2 for a in range(int(-MAX_TILT_DEGREES * 2), int(MAX_TILT_DEGREES * 2) + 1)]
    best = max(angles, key=sharpness)
    if abs(best) < MIN_TILT_DEGREES or sharpness(best) < MIN_GAIN * sharpness(0.0):
        return 0.0
    return best


def even_light(image: np.ndarray) -> np.ndarray:
    """Lift a shadow: divide by the paper brightness around each pixel. An evenly lit page is returned as it is, and
    so is a page whose dark areas have hard edges: those are printed blocks, whose white text must not be washed out."""
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    scale = min(1.0, _SEARCH_SIDE / max(gray.shape))
    small = cv2.resize(gray, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA) if scale < 1.0 else gray
    # the brightest value nearby is the paper: the window is wider than text and table bars are tall
    paper = cv2.medianBlur(cv2.dilate(small, np.ones((_PAPER_WINDOW, _PAPER_WINDOW), np.uint8)), 21)
    low, high = np.percentile(paper, (2, 98))
    if low >= MIN_EVEN * high:
        return image
    level = paper.astype(np.int16)
    hard = max((np.abs(level[8:] - level[:-8]) > _HARD_STEP).mean(), (np.abs(level[:, 8:] - level[:, :-8]) > _HARD_STEP).mean())
    if hard > _HARD_SHARE:
        return image
    paper = cv2.resize(paper, (gray.shape[1], gray.shape[0]), interpolation=cv2.INTER_LINEAR)
    return np.clip(image.astype(np.float32) * (255.0 / np.maximum(paper, 1)[:, :, None]), 0, 255).astype(np.uint8)


def straighten(image: np.ndarray) -> np.ndarray:
    image = even_light(image)
    turn = _turn(image)
    if turn:
        image = cv2.rotate(image, _TURNS[turn])
    angle = tilt(image)
    if angle:
        border = tuple(int(v) for v in np.median(image[::16, ::16].reshape(-1, 3), axis=0))  # the paper's colour
        image = _rotate(image, angle, border)
    return image
