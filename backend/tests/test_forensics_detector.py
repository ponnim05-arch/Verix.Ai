"""The AI model for edited areas: absent = unavailable, never a pass; and by itself it can only make an invoice Suspicious."""

import cv2
import numpy as np
import pytest

from app.forensics import detector, fusion
from app.forensics.model import Finding, flagged
from app.ocr import Word
from forensic_files import scan


class Fake(detector.Detector):
    """Marks the given boxes of the picture, whatever square it is shown."""

    def __init__(self, boxes, background=0.05):
        self.boxes, self.background, self.asked = boxes, background, []

    side = 512

    def look(self, square, table):
        self.asked.append(square.shape)
        heat = np.full(square.shape[:2], self.background, np.float32)
        for template in self.boxes:
            place = cv2.matchTemplate(square, template, cv2.TM_SQDIFF)
            low, _, (x, y), _ = cv2.minMaxLoc(place)
            if low < 1:
                heat[y:y + template.shape[0], x:x + template.shape[1]] = 0.95
        return heat


def run(boxes=(), **kwargs):
    image, words = scan()
    cut = [image[y0 - 4:y1 + 4, x0 - 4:x1 + 4] for x0, y0, x1, y1 in boxes]
    ok, data = cv2.imencode(".png", image)
    model = kwargs["model"] if "model" in kwargs else Fake(cut)
    return detector.check(model, image, data.tobytes(), [Word(t, 0.9, b) for t, b in words], image)


def test_without_the_model_the_check_is_unavailable():
    outcome, heat = run(model=None)
    assert outcome.check.status == "unavailable" and heat is None


def test_one_marked_amount_is_a_moderate_finding_and_alone_only_suspicious():
    _, words = scan()
    outcome, _ = run([words[2][1]])
    assert [(f.after, f.strength) for f in outcome.findings] == [(words[2][0], "moderate")]
    assert fusion.decide([outcome], "image", True, False)[0] == "suspicious"


def test_the_model_and_a_second_check_on_the_same_place_make_it_edited():
    _, words = scan()
    outcome, _ = run([words[2][1]])
    f = outcome.findings[0]
    ink = flagged("image_ink", "", [Finding(check="image_ink", strength="moderate", title="t", detail="d", page=1, bbox=f.bbox)])
    elsewhere = flagged("image_ink", "", [Finding(check="image_ink", strength="moderate", title="t", detail="d", page=1, bbox=[0, 0, 9, 9])])
    assert fusion.decide([outcome, ink], "image", True, False)[0] == "potentially_forged"
    assert fusion.decide([outcome, elsewhere], "image", True, False)[0] == "suspicious"


def test_a_quiet_page_passes_and_one_that_lights_up_all_over_says_nothing():
    _, words = scan()
    assert run()[0].check.status == "passed"
    assert run([b for _, b in words])[0].check.status in ("inconclusive", "flagged")
    many, _ = run([b for _, b in words] )
    assert len(many.findings) <= 4


def test_the_squares_cover_every_value_and_stay_on_the_jpeg_grid():
    boxes = [(10, 10, 60, 30), (1500, 2200, 1600, 2230), (700, 1000, 800, 1030), (720, 1100, 790, 1130)]
    found = detector.squares(boxes, (2339, 1654), 512)
    assert len(found) == 3 and all(x % 8 == 0 and y % 8 == 0 for x, y in found)
    assert all(any(x <= b[0] and y <= b[1] and b[2] <= x + 512 and b[3] <= y + 512 for x, y in found) for b in boxes)


def test_the_stored_frequencies_are_those_of_the_jpeg():
    rng = np.random.default_rng(1)
    square = np.repeat(rng.integers(0, 256, (64, 64, 1), np.uint8), 3, axis=2)
    ones = detector.prepare(square, np.ones((8, 8), np.int32))
    grey = square[:8, :8, 0].astype(np.float32) - 128
    assert np.array_equal(ones["dct"][0, :8, :8], np.clip(np.abs(np.round(cv2.dct(grey))), 0, 20).astype(np.int64))
    assert ones["x"].shape == (1, 3, 64, 64) and ones["qt"].shape == (1, 1, 8, 8)


def test_a_missing_model_file_stops_the_start(tmp_path):
    with pytest.raises(ValueError, match="VERIX_TAMPER_MODEL"):
        detector.Detector(tmp_path / "no.onnx")
