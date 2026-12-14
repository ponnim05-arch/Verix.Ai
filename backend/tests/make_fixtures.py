"""Synthetic invoice generator with known ground truth, used by tests and demos."""

from decimal import Decimal
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

PAGE_SIZE = (1654, 2339)
FONT_PATH = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
LABEL_X, VALUE_X = 150, 650
BLUR_RADIUS = 14

# (field, printed label, y of the line)
ROWS = [
    ("invoice_number", "Invoice No", 500),
    ("date", "Date", 600),
    ("customer_name", "Customer", 700),
    ("subtotal", "Subtotal", 1000),
    ("tax", "GST", 1100),
    ("total", "Total", 1200),
    ("gstin", "GSTIN", 1400),
]

# Value region (x0, y0, x1, y1) of each field on the page.
LAYOUT: dict[str, tuple[int, int, int, int]] = {
    field: (VALUE_X - 10, y - 10, 1560, y + 70) for field, _, y in ROWS
}


def _money(amount: Decimal) -> str:
    return f"Rs. {amount:,.2f}"


def make_invoice(
    path: Path,
    *,
    subtotal: Decimal,
    tax: Decimal,
    total_text: str | None = None,
    blur_total: bool = False,
    omit_total: bool = False,
    gstin: str = "27AAPFU0939F1ZV",
) -> dict[str, str]:
    """Draw an invoice to `path` and return the exact strings printed on it."""
    truth = {
        "invoice_number": "INV-2025-0042",
        "date": "14/03/2025",
        "customer_name": "Acme Traders Pvt Ltd",
        "subtotal": _money(subtotal),
        "tax": _money(tax),
        "total": total_text if total_text is not None else _money(subtotal + tax),
        "gstin": gstin,
    }
    image = Image.new("RGB", PAGE_SIZE, "white")
    draw = ImageDraw.Draw(image)
    body = ImageFont.truetype(FONT_PATH, 44)
    draw.text((LABEL_X, 200), "TAX INVOICE", fill="black", font=ImageFont.truetype(FONT_PATH, 64))
    for field, label, y in ROWS:
        if field == "total" and omit_total:
            continue
        draw.text((LABEL_X, y), label, fill="black", font=body)
        draw.text((VALUE_X, y), truth[field], fill="black", font=body)
    if blur_total and not omit_total:
        box = LAYOUT["total"]
        region = image.crop(box).filter(ImageFilter.GaussianBlur(BLUR_RADIUS))
        image.paste(region, box[:2])
    image.save(path)
    return truth
