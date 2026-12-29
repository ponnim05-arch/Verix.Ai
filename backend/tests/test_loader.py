from decimal import Decimal

import pytest
from PIL import Image

from app import loader
from app.loader import UnsupportedDocument, load_first_page
from make_fixtures import make_invoice


@pytest.fixture
def invoice_png(tmp_path):
    path = tmp_path / "inv.png"
    make_invoice(path, subtotal=Decimal("21186.44"), tax=Decimal("3813.56"))
    return path


def test_png_loads_as_bgr_uint8(invoice_png):
    loaded = load_first_page(invoice_png)
    assert loaded.page_count == 1
    assert loaded.image.shape == (2339, 1654, 3)
    assert loaded.image.dtype.name == "uint8"


def test_pdf_loads_one_page(invoice_png, tmp_path):
    pdf = tmp_path / "inv.pdf"
    Image.open(invoice_png).convert("RGB").save(pdf, "PDF", resolution=200.0)
    assert load_first_page(pdf).page_count == 1


def test_txt_raises_unsupported(tmp_path):
    path = tmp_path / "notes.txt"
    path.write_text("not an invoice")
    with pytest.raises(UnsupportedDocument):
        load_first_page(path)


def test_corrupt_pdf_raises_unsupported(tmp_path):
    path = tmp_path / "x.pdf"
    path.write_bytes(b"\x00garbage, definitely not a pdf")
    with pytest.raises(UnsupportedDocument):
        load_first_page(path)


def test_corrupt_png_raises_unsupported(tmp_path):
    path = tmp_path / "x.png"
    path.write_bytes(b"\x89PNG-but-not-really")
    with pytest.raises(UnsupportedDocument):
        load_first_page(path)


def test_ground_truth_matches_printed_strings(tmp_path):
    truth = make_invoice(
        tmp_path / "a.png", subtotal=Decimal("21186.44"), tax=Decimal("3813.56")
    )
    assert truth["total"] == "Rs. 25,000.00"
    assert truth["subtotal"] == "Rs. 21,186.44"
    assert truth["gstin"] == "27AAPFU0939F1ZV"
    assert set(truth) == {
        "invoice_number", "date", "customer_name", "vendor_name", "vendor_address", "vendor_phone",
        "vendor_email", "subtotal", "tax_rate", "tax", "total", "gstin",
    }


def test_a_long_pdf_renders_only_the_pages_it_reads_but_counts_all(tmp_path, monkeypatch):
    import pymupdf

    pdf = tmp_path / "many.pdf"
    with pymupdf.open() as doc:
        for _ in range(60):
            doc.new_page(width=595, height=842)
        doc.save(pdf)
    rendered = []
    original = pymupdf.Page.get_pixmap
    monkeypatch.setattr(
        pymupdf.Page, "get_pixmap", lambda self, *a, **k: rendered.append(self.number) or original(self, *a, **k)
    )
    loaded = load_first_page(pdf)
    assert loaded.page_count == 60
    assert rendered == [0, 1, 2, 59]  # never all 60


def test_a_poster_size_pdf_page_is_drawn_smaller_instead_of_refused(tmp_path):
    import pymupdf

    pdf = tmp_path / "huge.pdf"
    with pymupdf.open() as doc:
        doc.new_page(width=14400, height=14400)  # 200 inches square
        doc.save(pdf)
    assert max(load_first_page(pdf).image.shape) <= 4000


def test_oversized_image_is_rejected_before_decoding(invoice_png, monkeypatch):
    monkeypatch.setattr(loader, "MAX_PNG_PIXELS", 1_000_000)
    with pytest.raises(UnsupportedDocument, match="too large"):
        load_first_page(invoice_png)


# --- I2c: page pixel cap 16 MP, long side at most 4000 px ---


def test_the_pixel_cap_is_16_megapixels():
    assert loader.MAX_PIXELS == 16_000_000
    assert loader.MAX_SIDE == 4000


@pytest.mark.parametrize("name", ["big.jpg", "big.png"])
def test_a_35_megapixel_scan_is_opened_smaller_instead_of_refused(tmp_path, name):
    import cv2
    import numpy as np

    page = np.full((7016, 4961, 3), 255, np.uint8)
    page[1000:1100, 500:4000] = 0
    path = tmp_path / name
    cv2.imwrite(str(path), page)
    image = load_first_page(path).image
    height, width = image.shape[:2]
    assert height * width <= loader.MAX_PHOTO_PIXELS + 5000
    assert height / width == pytest.approx(7016 / 4961, abs=0.01)
    assert image.min() < 30  # the print is still there


def test_the_light_is_evened_in_strips_exactly_as_in_one_go():
    import numpy as np

    from app.ocr import lift

    rng = np.random.default_rng(1)
    image, paper = rng.integers(0, 256, (700, 90, 3), np.uint8), rng.integers(100, 256, (700, 90), np.uint8)
    whole = np.clip((image.astype(np.float32) * (255.0 / paper.astype(np.float32))[:, :, None] - 20) * (255.0 / 199), 0, 255).astype(np.uint8)
    assert np.array_equal(lift(image, paper, 20, 219), whole)


def test_a_blank_7000_square_png_is_rejected_before_decoding(tmp_path, monkeypatch):
    import cv2
    import numpy as np

    path = tmp_path / "blank.png"
    cv2.imwrite(str(path), np.full((7000, 7000, 3), 255, np.uint8))
    decoded = []
    monkeypatch.setattr(cv2, "imdecode", lambda *a, **k: decoded.append(1))
    with pytest.raises(UnsupportedDocument, match="too large"):
        load_first_page(path)
    assert decoded == []


def test_a_wide_page_under_the_cap_is_downscaled_to_4000_on_the_long_side(tmp_path):
    import cv2
    import numpy as np

    path = tmp_path / "wide.png"
    cv2.imwrite(str(path), np.full((1000, 5000, 3), 255, np.uint8))  # 5 MP, long side 5000
    image = load_first_page(path).image
    assert image.shape == (800, 4000, 3)
    assert image.dtype.name == "uint8"


def test_a_page_within_4000_px_is_not_resized(invoice_png):
    assert load_first_page(invoice_png).image.shape == (2339, 1654, 3)


def test_a_large_pdf_page_is_downscaled_too(tmp_path):
    import pymupdf

    pdf = tmp_path / "a3.pdf"
    with pymupdf.open() as doc:
        page = doc.new_page(width=17 * 72, height=22 * 72)  # 3400 x 4400 px at 200 dpi, 15 MP
        page.insert_text((100, 100), "INVOICE")  # drawn text, not a scan
        doc.save(pdf)
    image = load_first_page(pdf).image
    assert max(image.shape[:2]) == 4000
