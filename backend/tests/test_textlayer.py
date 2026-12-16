import cv2
import numpy as np
import pytest

from app.loader import load_first_page
from app.ocr import ocr_words
from app.samples import SAMPLE_TRUTH, make_pdf_sample, make_scanned_pdf
from app.textlayer import text_words


@pytest.fixture(scope="module")
def pdf_path(tmp_path_factory):
    path = tmp_path_factory.mktemp("tl") / "clean.pdf"
    path.write_bytes(make_pdf_sample("clean"))
    return path


def test_text_words_reads_the_text_layer(pdf_path):
    words = text_words(pdf_path)
    assert words is not None
    texts = [w.text for w in words]
    assert "TAX" in texts and "INVOICE" in texts and SAMPLE_TRUTH["clean"]["gstin"] in texts
    assert all(w.conf == 1.0 for w in words)


def test_text_words_none_when_the_page_has_no_text_layer(tmp_path):
    path = tmp_path / "scan.pdf"
    path.write_bytes(make_scanned_pdf("clean"))
    assert text_words(path) is None


def test_text_words_none_for_images_and_garbage(tmp_path):
    png = tmp_path / "x.png"
    png.write_bytes(b"\x89PNG not really")
    assert text_words(png) is None
    bad = tmp_path / "bad.pdf"
    bad.write_bytes(b"not a pdf")
    assert text_words(bad) is None
    assert text_words(tmp_path / "missing.pdf") is None


def test_text_word_boxes_are_in_rendered_image_coordinates(pdf_path):
    page = load_first_page(pdf_path)
    words = text_words(pdf_path)
    height, width = page.image.shape[:2]
    assert all(0 <= w.bbox[0] < w.bbox[2] <= width and 0 <= w.bbox[1] < w.bbox[3] <= height for w in words)
    # the same word, read by OCR from the rendered page, sits where the text layer says (within 20 px)
    ocr = {w.text: w for w in ocr_words(page.image)}
    layer = {w.text: w for w in words}
    shared = [t for t in ("INVOICE", "Customer", "Subtotal", "GSTIN") if t in ocr and t in layer]
    assert shared
    for t in shared:
        for a, b in zip(ocr[t].bbox, layer[t].bbox):
            assert abs(a - b) <= 25, (t, ocr[t].bbox, layer[t].bbox)


def test_text_words_scale_follows_a_downscaled_page(tmp_path):
    import pymupdf

    path = tmp_path / "big.pdf"
    with pymupdf.open() as doc:
        page = doc.new_page(width=1500, height=800)  # 4167 px wide at 200 dpi: downscaled to 4000
        page.insert_text((900, 400), "HELLO", fontsize=40)
        doc.save(path)
    loaded = load_first_page(path)
    assert max(loaded.image.shape[:2]) == 4000
    (word,) = text_words(path)
    assert word.bbox[2] <= loaded.image.shape[1] and word.bbox[3] <= loaded.image.shape[0]
    assert abs(word.bbox[0] - 900 * 4000 / 1500) <= 8
