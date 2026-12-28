"""Image checks on a generated scan: a typed-in, a copied and a patched amount are found, and the untouched page is not flagged."""

import cv2
import numpy as np
import pytest
from PIL import Image

from app.forensics import image_forensics as forensics
from app.ocr import Word
from forensic_files import jpeg, scan


def decoded(image: np.ndarray, quality: int = 92) -> np.ndarray:
    return cv2.imdecode(np.frombuffer(jpeg(image, quality), np.uint8), cv2.IMREAD_COLOR)


def statuses(image: np.ndarray, boxes: list, page: np.ndarray | None = None) -> dict:
    words = [Word(text, 0.95, box) for text, box in boxes]
    return {o.check.id: o for o in forensics.examine(image, words, image if page is None else page)}


@pytest.mark.parametrize("seed", range(5))
@pytest.mark.parametrize("quality", [75, 92])
def test_an_untouched_scan_is_not_flagged(seed, quality):
    image, boxes = scan(seed)
    assert "flagged" not in {o.check.status for o in statuses(decoded(image, quality), boxes).values()}


def test_a_retyped_amount_is_found_in_its_place():
    image, boxes = scan()
    text, (x0, y0, x1, y1) = boxes[3]
    image[y0 - 4:y1 + 4, x0 - 4:x1 + 4] = 214
    cv2.putText(image, "998.20", (x0, y1 - 4), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 0, 0), 2)
    boxes[3] = ("998.20", (x0, y0, x1 + 10, y1))
    found = statuses(decoded(image), boxes)
    flagged = [f for o in found.values() for f in o.findings]
    assert {f.after for f in flagged} == {"998.20"}
    assert {"image_ink", "image_paper"} & {f.check for f in flagged}
    assert abs(flagged[0].bbox[0] - x0) <= 6 and abs(flagged[0].bbox[1] - y0) <= 6


def test_a_copied_amount_is_found():
    image, boxes = scan()
    (x0, y0, x1, y1), (u0, v0, *_) = boxes[7][1], boxes[1][1]
    image[v0:v0 + y1 - y0, u0:u0 + x1 - x0] = image[y0:y1, x0:x1]
    boxes[1] = ("933.10", (u0, v0, u0 + x1 - x0, v0 + y1 - y0))
    copy = statuses(decoded(image), boxes)["image_copy"]
    assert copy.findings and copy.findings[0].strength == "strong"


def test_equal_amounts_on_a_screenshot_are_normal():
    page = np.full((900, 700, 3), 255, np.uint8)
    boxes = []
    for i in range(6):
        cv2.putText(page, "450.00", (400, 100 + 100 * i), cv2.FONT_HERSHEY_SIMPLEX, 0.9, (0, 0, 0), 2)
        boxes.append(("450.00", (398, 74 + 100 * i, 510, 106 + 100 * i)))
    found = statuses(page, boxes)
    assert found["image_copy"].check.status == "not_applicable"
    assert "flagged" not in {o.check.status for o in found.values()}


def test_findings_are_placed_on_the_straightened_page():
    image, boxes = scan()
    turned = cv2.rotate(image, cv2.ROTATE_90_CLOCKWISE)  # the upload was sideways; VERIX stores it upright
    matrix = forensics.align(image, turned)
    assert matrix is not None
    x0, y0, x1, y1 = boxes[0][1]
    a, b, c, d = forensics.move((x0, y0, x1, y1), matrix)
    height = image.shape[0]
    assert np.allclose([a, b, c, d], [height - y1, x0, height - y0, x1], atol=4)


def test_pages_that_do_not_match_are_not_run_rather_than_passed():
    image, boxes = scan()
    other = np.random.default_rng(3).integers(0, 255, image.shape, np.uint8)
    assert {o.check.status for o in statuses(other, boxes, image).values()} == {"not_run"}


def test_an_editor_named_in_the_picture_is_reported(tmp_path):
    path = tmp_path / "a.jpg"
    exif = Image.Exif()
    exif[0x0131] = "Adobe Photoshop 25.0"
    Image.fromarray(scan()[0]).save(path, exif=exif)
    facts, outcome = forensics.editor(path.read_bytes())
    assert "Photoshop" in facts["Software"] and outcome.check.status == "flagged"
    assert forensics.editor(jpeg(scan()[0]))[1].check.status == "passed"
