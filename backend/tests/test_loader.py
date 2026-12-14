from decimal import Decimal

import pytest
from PIL import Image

from app.loader import UnsupportedDocument, load_pages
from make_fixtures import make_invoice


@pytest.fixture
def invoice_png(tmp_path):
    path = tmp_path / "inv.png"
    make_invoice(path, subtotal=Decimal("21186"), tax=Decimal("3814"))
    return path


def test_png_loads_as_bgr_uint8(invoice_png):
    pages = load_pages(invoice_png)
    assert len(pages) == 1
    assert pages[0].shape == (2339, 1654, 3)
    assert pages[0].dtype.name == "uint8"


def test_pdf_loads_one_page(invoice_png, tmp_path):
    pdf = tmp_path / "inv.pdf"
    Image.open(invoice_png).convert("RGB").save(pdf, "PDF", resolution=200.0)
    assert len(load_pages(pdf)) == 1


def test_txt_raises_unsupported(tmp_path):
    path = tmp_path / "notes.txt"
    path.write_text("not an invoice")
    with pytest.raises(UnsupportedDocument):
        load_pages(path)


def test_corrupt_pdf_raises_unsupported(tmp_path):
    path = tmp_path / "x.pdf"
    path.write_bytes(b"\x00garbage, definitely not a pdf")
    with pytest.raises(UnsupportedDocument):
        load_pages(path)


def test_corrupt_png_raises_unsupported(tmp_path):
    path = tmp_path / "x.png"
    path.write_bytes(b"\x89PNG-but-not-really")
    with pytest.raises(UnsupportedDocument):
        load_pages(path)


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
