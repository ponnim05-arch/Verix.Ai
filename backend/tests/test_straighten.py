"""A page turned, tilted or both is read; a straight one is not resampled."""

import cv2
import numpy as np
import pytest
from PIL import Image

from app.loader import load_first_page
from app.straighten import straighten, tilt
from tests.test_unfamiliar_layouts import LAYOUTS, read, render

TRUTH = LAYOUTS["tally_like"][4]


def _bgr(page: Image.Image) -> np.ndarray:
    return cv2.cvtColor(np.array(page), cv2.COLOR_RGB2BGR)


def _turned(degrees: float) -> Image.Image:
    return render("tally_like").rotate(degrees, expand=True, fillcolor="white", resample=Image.BICUBIC)


def test_a_straight_page_is_the_very_same_array():
    image = _bgr(render("tally_like"))
    assert straighten(image) is image


@pytest.mark.parametrize("degrees", [3, -4, 8])
def test_the_tilt_is_measured(degrees):
    assert tilt(_bgr(_turned(degrees))) == pytest.approx(-degrees, abs=0.5)


def test_a_blank_page_is_left_alone():
    blank = np.full((600, 400, 3), 255, np.uint8)
    assert straighten(blank) is blank


@pytest.mark.parametrize("degrees", [90, 180, 270, 3, 8, 93])
def test_a_turned_or_tilted_photo_is_read(degrees, tmp_path, monkeypatch):
    monkeypatch.setattr("tests.test_unfamiliar_layouts.render", lambda name, page=_turned(degrees): page)
    fields = read("tally_like", tmp_path)
    assert {k: fields[k].final_value for k in TRUTH} == TRUTH


def test_the_stored_page_is_the_straightened_one(tmp_path):
    path = tmp_path / "p.png"
    _turned(90).save(path)
    height, width = load_first_page(path).image.shape[:2]
    assert height > width  # upright again


# --- uneven light and very small pages -------------------------------------------------------------------------------
from app.layout_wave import render_wave_invoice  # noqa: E402
from app.straighten import even_light  # noqa: E402


def _shadowed() -> Image.Image:
    page = np.array(render("tally_like"))
    return Image.fromarray((page * np.linspace(0.35, 1.0, page.shape[1])[None, :, None]).astype(np.uint8))


def test_printed_colour_blocks_are_not_mistaken_for_a_shadow():
    for scale, degrade in ((1, None), (2, None), (1, "soft")):
        png = render_wave_invoice(scale, degrade)[0]
        image = cv2.imdecode(np.frombuffer(png, np.uint8), cv2.IMREAD_COLOR)
        assert even_light(image) is image


@pytest.mark.parametrize("page", [
    _shadowed(), render("tally_like").resize((550, 778), Image.LANCZOS),
], ids=["shadow", "550px"])
def test_a_shadowed_or_tiny_page_is_read(page, tmp_path, monkeypatch):
    monkeypatch.setattr("tests.test_unfamiliar_layouts.render", lambda name: page)
    fields = read("tally_like", tmp_path)
    assert {k: fields[k].final_value if k in fields else None for k in TRUTH} == TRUTH
