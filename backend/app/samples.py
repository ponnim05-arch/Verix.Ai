"""Synthetic invoices with known ground truth, for demos, error injection and tests.

The generator draws a page in memory. Nothing here writes to disk unless a caller passes a path.
"""

import io
from dataclasses import dataclass
from decimal import Decimal
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

from app.rules import gstin_check_char

PAGE_SIZE = (1654, 2339)
FONT_CANDIDATES = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
)
FONT_PATH = FONT_CANDIDATES[0]
LABEL_X, VALUE_X = 150, 650
BLUR_RADIUS = 14
VALID_GSTIN = "27AAPFU0939F1ZV"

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


def _font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for candidate in FONT_CANDIDATES:
        if Path(candidate).exists():
            return ImageFont.truetype(candidate, size)
    return ImageFont.load_default(size=size)  # Pillow's bundled font, when no system font is found


def render_invoice(
    *,
    subtotal: Decimal,
    tax: Decimal,
    total_text: str | None = None,
    blur_total: bool = False,
    omit_total: bool = False,
    gstin: str = VALID_GSTIN,
) -> tuple[Image.Image, dict[str, str]]:
    """Draw an invoice and return the image with the exact strings printed on it."""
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
    body = _font(44)
    draw.text((LABEL_X, 200), "TAX INVOICE", fill="black", font=_font(64))
    for field, label, y in ROWS:
        if field == "total" and omit_total:
            continue
        draw.text((LABEL_X, y), label, fill="black", font=body)
        draw.text((VALUE_X, y), truth[field], fill="black", font=body)
    if blur_total and not omit_total:
        box = LAYOUT["total"]
        region = image.crop(box).filter(ImageFilter.GaussianBlur(BLUR_RADIUS))
        image.paste(region, box[:2])
    return image, truth


def make_invoice(path: Path, **kwargs) -> dict[str, str]:
    """Draw an invoice to `path` and return the exact strings printed on it."""
    image, truth = render_invoice(**kwargs)
    image.save(path)
    return truth


def bad_gstin() -> str:
    """Same shape as VALID_GSTIN but with a wrong check character: the format passes, the check fails."""
    right = gstin_check_char(VALID_GSTIN[:14])
    wrong = "W" if right != "W" else "X"
    return VALID_GSTIN[:14] + wrong


@dataclass(frozen=True)
class Sample:
    name: str
    title: str
    description: str


SAMPLES = [
    Sample("clean", "Clean invoice", "Every field is printed clearly, so every field can be verified."),
    Sample(
        "blurred_total",
        "Blurred total",
        "The total is smudged. VERIX cannot read it, so it flags the total (and the fields that depended on it) for review.",
    ),
    Sample(
        "wrong_total",
        "Wrong total",
        "The printed total does not equal subtotal plus tax, as if a digit were misread. The totals check fails and nothing is accepted.",
    ),
    Sample(
        "missing_total",
        "Missing total",
        "The Total line is absent. VERIX does not invent a value: the field is flagged for review.",
    ),
    Sample(
        "bad_gstin",
        "Invalid GSTIN",
        "The GSTIN looks right but its check character is wrong, so it cannot be verified.",
    ),
]
SAMPLE_NAMES = frozenset(s.name for s in SAMPLES)

_SUBTOTAL, _TAX = Decimal("21186"), Decimal("3814")
_OPTIONS: dict[str, dict] = {
    "clean": {},
    "blurred_total": {"blur_total": True},
    "wrong_total": {"total_text": "Rs. 26,000.00"},
    "missing_total": {"omit_total": True},
    "bad_gstin": {"gstin": bad_gstin()},
}


@lru_cache(maxsize=len(SAMPLES))
def render_sample(name: str) -> bytes:
    """PNG bytes of a named sample, rendered in memory. Raises KeyError for an unknown name."""
    image, _ = render_invoice(subtotal=_SUBTOTAL, tax=_TAX, **_OPTIONS[name])
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()
