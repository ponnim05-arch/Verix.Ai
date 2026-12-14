from decimal import Decimal

import pytest
from PIL import Image

from app import loader
from app.loader import UnsupportedDocument, load_first_page
from make_fixtures import make_invoice


@pytest.fixture
def invoice_png(tmp_path):
    path = tmp_path / "inv.png"
    make_invoice(path, subtotal=Decimal("21186"), tax=Decimal("3814"))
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
        tmp_path / "a.png", subtotal=Decimal("21186"), tax=Decimal("3814")
    )
    assert truth["total"] == "Rs. 25,000.00"
    assert truth["subtotal"] == "Rs. 21,186.00"
    assert truth["gstin"] == "27AAPFU0939F1ZV"
    assert set(truth) == {
        "invoice_number", "date", "customer_name",
        "subtotal", "tax", "total", "gstin",
    }


def test_pdf_renders_only_the_first_page_but_counts_all(tmp_path, monkeypatch):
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
    assert rendered == [0]


def test_oversized_pdf_page_is_rejected_before_rendering(tmp_path):
    import pymupdf

    pdf = tmp_path / "huge.pdf"
    with pymupdf.open() as doc:
        doc.new_page(width=14400, height=14400)  # 200 inches square
        doc.save(pdf)
    with pytest.raises(UnsupportedDocument, match="too large"):
        load_first_page(pdf)


def test_oversized_image_is_rejected_before_decoding(invoice_png, monkeypatch):
    monkeypatch.setattr(loader, "MAX_PIXELS", 1_000_000)
    with pytest.raises(UnsupportedDocument, match="too large"):
        load_first_page(invoice_png)
