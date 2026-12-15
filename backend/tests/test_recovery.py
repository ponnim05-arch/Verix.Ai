from decimal import Decimal

import cv2
import numpy as np
import pytest

from app.loader import load_first_page
from app.money import parse_amount
from app.ocr import ocr_region
from app.recovery import (
    NullVisionProvider,
    RecoveryBudget,
    enhance,
    recover_field,
)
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
    make_invoice(path, subtotal=Decimal("21186"), tax=Decimal("3814"), blur_total=True)
    return load_first_page(path).image


@pytest.fixture(scope="module")
def clean(tmp_path_factory):
    path = tmp_path_factory.mktemp("fx") / "clean.png"
    make_invoice(path, subtotal=Decimal("21186"), tax=Decimal("3814"))
    return load_first_page(path).image


def accept_25000(text):
    return "total matches" if text == "25,000.00" else None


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


def test_vision_recovers_blurred_total(blurred):
    vision = FakeVision("25,000.00")
    outcome = recover_field(blurred, "total", TOTAL, accept=accept_25000, vision=vision)
    assert outcome.value == "25,000.00"
    assert outcome.verification == "total matches"
    assert outcome.attempts[-1].method == "vision_model"
    assert outcome.attempts[-1].confidence is None
    assert [a.attempt for a in outcome.attempts] == list(range(1, len(outcome.attempts) + 1))


def test_null_vision_returns_no_value(blurred):
    outcome = recover_field(blurred, "total", TOTAL, accept=accept_25000, vision=NullVisionProvider())
    assert outcome.value is None and outcome.verification is None
    assert [a.method for a in outcome.attempts] == ["enhance_reocr", "alt_ocr", "vision_model"]
    assert outcome.attempts[-1].result is None


def test_vision_exception_is_contained(blurred):
    outcome = recover_field(
        blurred, "total", TOTAL, accept=accept_25000, vision=FakeVision(RuntimeError("boom"))
    )
    assert outcome.value is None
    assert outcome.attempts[-1].result is None


def test_vision_junk_reply_is_contained(blurred):
    outcome = recover_field(blurred, "total", TOTAL, accept=accept_25000, vision=FakeVision(12345))
    assert outcome.value is None
    assert outcome.attempts[-1].result is None


def test_stops_at_first_accepted_reading(clean):
    vision = FakeVision("25,000.00")
    outcome = recover_field(
        clean, "total", TOTAL,
        accept=lambda t: "ok" if parse_amount(t) == Decimal("25000") else None,
        vision=vision,
    )
    assert outcome.value is not None
    assert len(outcome.attempts) == 1 and outcome.attempts[0].method == "enhance_reocr"
    assert vision.calls == 0


def test_budget_limits_attempts(blurred):
    outcome = recover_field(
        blurred, "total", TOTAL, accept=accept_25000, vision=FakeVision("25,000.00"),
        budget=RecoveryBudget(max_attempts=1),
    )
    assert len(outcome.attempts) == 1


def test_time_budget_stops_chain(blurred):
    times = iter([0.0, 100.0, 100.0, 100.0])
    outcome = recover_field(
        blurred, "total", TOTAL, accept=accept_25000, vision=FakeVision("25,000.00"),
        budget=RecoveryBudget(max_seconds=15.0), clock=lambda: next(times),
    )
    assert len(outcome.attempts) == 1


def test_an_exception_in_the_acceptance_check_is_a_failed_attempt_never_a_crash(blurred):
    def accept(text):
        raise ValueError("substring not found")

    outcome = recover_field(
        blurred, "total", TOTAL, accept=accept, vision=FakeVision("Rs. 25,000.00"), budget=RecoveryBudget()
    )
    assert outcome.value is None and outcome.verification is None
    assert len(outcome.attempts) == 3
