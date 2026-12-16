from decimal import Decimal

import cv2
import numpy as np
import pytest

from app.loader import load_first_page
from app.money import parse_amount
from app.ocr import ocr_region
from app import recovery as recovery_module
from app.recovery import NullVisionProvider, enhance, read_step, skewed
from make_fixtures import LAYOUT, make_invoice

TOTAL = LAYOUT["total"]


class FakeVision:
    def __init__(self, reply):
        self.reply = reply
        self.calls = 0

    def read_region(self, image, field):
        self.calls += 1
        if isinstance(self.reply, Exception):
            raise self.reply
        return self.reply


@pytest.fixture(scope="module")
def blurred(tmp_path_factory):
    path = tmp_path_factory.mktemp("fx") / "blurred.png"
    make_invoice(path, subtotal=Decimal("21186.44"), tax=Decimal("3813.56"), blur_total=True)
    return load_first_page(path).image


@pytest.fixture(scope="module")
def clean(tmp_path_factory):
    path = tmp_path_factory.mktemp("fx") / "clean.png"
    make_invoice(path, subtotal=Decimal("21186.44"), tax=Decimal("3813.56"))
    return load_first_page(path).image


def test_blurred_total_unreadable_without_recovery(blurred):
    word = ocr_region(blurred, TOTAL)
    assert word is None or parse_amount(word.text) is None


def test_enhance_keeps_shape_and_dtype(blurred):
    crop = blurred[1150:1300, 600:1600]
    out = enhance(crop)
    assert out.shape == crop.shape and out.dtype == np.uint8


def test_enhance_on_blank_image_does_not_raise():
    blank = np.full((120, 400, 3), 255, dtype=np.uint8)
    assert enhance(blank).shape == blank.shape


def test_enhance_reduces_skew(clean):
    def sharpness(img):
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        return float(np.var((255 - gray).sum(axis=1)))

    crop = clean[480:800, 100:1500]
    h, w = crop.shape[:2]
    matrix = cv2.getRotationMatrix2D((w / 2, h / 2), 3.0, 1.0)
    skewed = cv2.warpAffine(crop, matrix, (w, h), borderValue=(255, 255, 255))
    assert sharpness(enhance(skewed)) > sharpness(skewed)


def test_vision_step_reads_the_region_and_reports_no_confidence(blurred):
    vision = FakeVision("25,000.00")
    assert read_step("vision_model", blurred, "total", TOTAL, vision) == ("25,000.00", None)
    assert vision.calls == 1


def test_null_vision_reads_nothing(blurred):
    assert read_step("vision_model", blurred, "total", TOTAL, NullVisionProvider()) == (None, None)


def test_vision_exception_is_contained(blurred):
    assert read_step("vision_model", blurred, "total", TOTAL, FakeVision(RuntimeError("boom"))) == (None, None)


def test_vision_junk_reply_is_contained(blurred):
    assert read_step("vision_model", blurred, "total", TOTAL, FakeVision(12345)) == (None, None)


def test_a_step_failure_is_an_empty_reading_never_a_crash(blurred, monkeypatch):
    def boom(*args):
        raise ValueError("decoder")

    monkeypatch.setitem(recovery_module.STEP_FUNCTIONS, "alt_ocr", boom)
    assert read_step("alt_ocr", blurred, "total", TOTAL, NullVisionProvider()) == (None, None)


def test_missing_tesseract_is_raised_not_swallowed(blurred, monkeypatch):
    import pytesseract

    def missing(*args):
        raise pytesseract.TesseractNotFoundError()

    monkeypatch.setitem(recovery_module.STEP_FUNCTIONS, "alt_ocr", missing)
    with pytest.raises(pytesseract.TesseractNotFoundError):
        read_step("alt_ocr", blurred, "total", TOTAL, NullVisionProvider())


@pytest.mark.parametrize("step", ["preprocess_contrast", "preprocess_binarize", "enhance_reocr", "alt_ocr"])
def test_each_preprocess_step_re_reads_a_clean_total(clean, step):
    text, conf = read_step(step, clean, "total", TOTAL, NullVisionProvider())
    assert text and conf is not None  # every step really re-reads the region
    if step != "alt_ocr":  # the enlarged single-word read glues "Rs." to the digits: it reads, but needs its rule to judge
        assert parse_amount(text) == Decimal("25000")


def test_deskew_is_worth_trying_only_on_a_skewed_crop(clean, monkeypatch):
    monkeypatch.setattr(recovery_module, "_skew_angle", lambda gray: 0.0)
    assert not skewed(clean, TOTAL)
    monkeypatch.setattr(recovery_module, "_skew_angle", lambda gray: 2.0)
    assert skewed(clean, TOTAL)
    assert read_step("preprocess_deskew", clean, "total", TOTAL, NullVisionProvider())[0]
