"""The optional detector: absent = not run, a failure = not run, and it can only ever make an invoice Suspicious."""

import numpy as np
import pytest

from app.forensics import detector, fusion
from app.ocr import Word
from forensic_files import scan


class Fake:
    def __init__(self, boxes, background=0.05):
        self.boxes, self.background = boxes, background

    def heat(self, image):
        heat = np.full(image.shape[:2], self.background, np.float32)
        for x0, y0, x1, y1 in self.boxes:
            heat[y0 - 4:y1 + 4, x0 - 4:x1 + 4] = 0.95
        return heat


def run(fake):
    image, boxes = scan()
    return detector.check(fake, image, [Word(t, 0.9, b) for t, b in boxes], image)[0]


def test_absent_is_not_run():
    assert run(None).check.status == "not_run"


def test_one_marked_amount_is_a_moderate_finding():
    image, boxes = scan()
    outcome = run(Fake([boxes[2][1]]))
    assert [(f.after, f.strength) for f in outcome.findings] == [(boxes[2][0], "moderate")]
    assert fusion.decide([outcome], "image", True, False)[0] == "suspicious"


def test_a_page_that_lights_up_all_over_says_nothing():
    _, boxes = scan()
    assert run(Fake([], background=0.9)).check.status == "passed"
    assert run(Fake([b for _, b in boxes[:3]])).check.status == "not_applicable"


def test_a_missing_model_file_stops_the_start(tmp_path):
    with pytest.raises(ValueError, match="VERIX_TAMPER_MODEL"):
        detector.Detector(tmp_path / "no.onnx")
