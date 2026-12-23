"""An invoice over more than one page: header on the first, totals on the last."""

from datetime import date

import numpy as np
import pytest
from PIL import Image, ImageDraw

from app import pipeline
from app.extract import extract_candidates
from app.loader import MAX_PAGES, LoadedPage, encode_page, load_first_page
from app.ocr import Word
from app.pipeline import run_document
from app.samples import PAGE_SIZE, _font

TODAY = date(2026, 6, 30)


def _page(*rows) -> Image.Image:
    image = Image.new("RGB", PAGE_SIZE, "white")
    draw = ImageDraw.Draw(image)
    for y, text in rows:
        draw.text((90, y), text, font=_font(30), fill="black")
    return image


FIRST = ((90, "Sri Lakshmi Traders"), (140, "14 Market Road, Salem 636001"), (260, "Invoice No: SLT-77"),
         (310, "Invoice Date: 14-03-2024"), (380, "Customer Anand Stores"), (900, "Total carried forward 4,000.00"))
SECOND = ((90, "Goods continued"), (400, "Subtotal 10,000.00"), (460, "IGST 18% 1,800.00"), (520, "Total 11,800.00"))


def _pdf(path, *pages) -> None:
    images = [_page(*rows) for rows in pages]
    images[0].save(path, save_all=True, append_images=images[1:], resolution=200)


def _fields(path):
    result, _ = run_document(path, vision=None, history=[], today=TODAY)
    return {f.field: f for f in result.fields}, result


def test_totals_on_the_second_page_are_read(tmp_path):
    path = tmp_path / "two.pdf"
    _pdf(path, FIRST, SECOND)
    fields, result = _fields(path)
    got = {k: fields[k].final_value for k in ("invoice_number", "date", "vendor_name", "subtotal", "tax", "total")}
    assert got == {"invoice_number": "SLT-77", "date": "14-03-2024", "vendor_name": "Sri Lakshmi Traders",
                   "subtotal": "10,000.00", "tax": "1,800.00", "total": "11,800.00"}
    assert (fields["invoice_number"].source.page, fields["total"].source.page) == (1, 2)
    assert not [w for w in result.warnings if "page" in w.lower()]


def test_the_boxes_point_into_the_stacked_image(tmp_path):
    path = tmp_path / "two.pdf"
    _pdf(path, FIRST, SECOND)
    loaded = load_first_page(path)
    fields, _ = _fields(path)
    assert loaded.page_count == 2 and len(loaded.tops) == 2
    assert fields["total"].source.bbox[1] > loaded.tops[1] > fields["date"].source.bbox[3]


def test_a_stored_stacked_image_reloads_with_its_pages(tmp_path):
    path = tmp_path / "two.pdf"
    _pdf(path, FIRST, SECOND)
    loaded = load_first_page(path)
    stored = tmp_path / "stored.png"
    stored.write_bytes(encode_page(loaded))
    again = load_first_page(stored)
    assert again.image.shape == loaded.image.shape  # not shrunk, not rotated
    assert (again.tops, again.numbers, again.page_count) == (loaded.tops, loaded.numbers, 2)


def test_a_long_document_keeps_the_first_pages_and_the_last(tmp_path):
    path = tmp_path / "long.pdf"
    _pdf(path, FIRST, *([((90, "Goods continued"),)] * 6), SECOND)
    loaded = load_first_page(path)
    assert loaded.numbers == (1, 2, 3, 8) and len(loaded.numbers) == MAX_PAGES
    fields, result = _fields(path)
    assert fields["total"].final_value == "11,800.00" and fields["total"].source.page == 8
    assert "Only pages 1, 2, 3, 8 of 8 processed" in result.warnings


def _w(page, y, *texts):
    return [Word(t, 0.95, (10 + 150 * i, y, 140 + 150 * i, y + 20), page) for i, t in enumerate(texts)]


def test_header_comes_from_the_first_page_and_amounts_from_the_last():
    words = _w(1, 10, "Invoice", "No:", "A-1") + _w(1, 40, "Total", "50.00")
    words += _w(2, 100, "Invoice", "No:", "B-2") + _w(2, 130, "Total", "900.00")
    found = extract_candidates(words)
    assert (found["invoice_number"].text, found["total"].text) == ("A-1", "900.00")


def test_a_later_page_never_names_the_vendor():
    words = _w(1, 10, "Total", "50.00") + _w(2, 100, "Acme", "Traders")
    assert "vendor_name" not in extract_candidates(words)


def test_the_extra_sharpened_reads_skip_the_middle_pages(tmp_path, monkeypatch):
    """A free host takes seconds per read: only the first page (header) and the last (totals) are read again."""
    heights: list[int] = []
    monkeypatch.setattr(pipeline, "ocr_page_enhanced", lambda image, index: heights.append(image[0, 0, 0]) or [])
    loaded = LoadedPage(
        image=np.vstack([np.full((10, 10, 3), shade, np.uint8) for shade in (1, 2, 3)]), page_count=3,
        tops=(0, 10, 20), numbers=(1, 2, 3),
    )
    pipeline._fill_missing(loaded, [], {})
    assert set(heights) == {1, 3}
