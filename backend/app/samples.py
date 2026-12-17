"""Synthetic invoices with known ground truth, for demos, error injection and tests.

The generator draws a page in memory. Nothing here writes to disk unless a caller passes a path.
"""

import io
from dataclasses import dataclass
from decimal import Decimal
from functools import lru_cache
from pathlib import Path

import pymupdf
from PIL import Image, ImageDraw, ImageFilter, ImageFont

from app.loader import PDF_DPI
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
SMUDGE_RADIUS = 5  # a smudged text line: OCR still reads something, but not reliably
VALID_GSTIN = "27AAPFU0939F1ZV"

# The vendor header printed at the top of every sample invoice.
VENDOR_NAME = "Bharat Office Supplies Pvt Ltd"
ADDRESS_LINES = ("14 Industrial Estate, Phase 2", "Pune, Maharashtra 411001")
VENDOR_PHONE = "+91 20 5551 0142"
VENDOR_EMAIL = "accounts@bharatoffice.in"
TAX_RATE = "18%"
HEADER_Y = {"vendor_name": 60, "address": (140, 195), "vendor_phone": 250, "vendor_email": 305}
TITLE_Y = 380

# (field, printed label, y of the line)
ROWS = [
    ("invoice_number", "Invoice No", 500),
    ("date", "Date", 600),
    ("customer_name", "Customer", 700),
    ("subtotal", "Subtotal", 1000),
    ("tax", "GST", 1100),
    ("total", "Total", 1200),
    ("tax_rate", "GST", 1300),
    ("gstin", "GSTIN", 1400),
]
# Printed only when the sample asks for them (and the note for prices that include tax).
EXTRA_ROWS = {"discount": ("Discount", 1500), "shipping": ("Shipping", 1600)}
INCLUSIVE_Y = 1700
INCLUSIVE_NOTE = "All prices are inclusive of GST"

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


@dataclass(frozen=True)
class Item:
    """One printed string: top-left corner in page pixels and the font size in pixels."""

    x: int
    y: int
    text: str
    size: int


def invoice_items(
    *,
    subtotal: Decimal,
    tax: Decimal,
    total_text: str | None = None,
    omit_total: bool = False,
    gstin: str = VALID_GSTIN,
    discount: Decimal | None = None,
    shipping: Decimal | None = None,
    inclusive: bool = False,
) -> tuple[list[Item], dict[str, str]]:
    """Everything printed on an invoice page and the exact strings that carry each field."""
    off, ship = discount or Decimal(0), shipping or Decimal(0)
    printed_total = total_text if total_text is not None else _money(subtotal - off + ship + (0 if inclusive else tax))
    truth = {
        "invoice_number": "INV-2025-0042",
        "date": "14/03/2025",
        "vendor_name": VENDOR_NAME,
        "vendor_address": ", ".join(ADDRESS_LINES),
        "vendor_phone": VENDOR_PHONE,
        "vendor_email": VENDOR_EMAIL,
        "customer_name": "Acme Traders Pvt Ltd",
        "subtotal": _money(subtotal),
        "tax_rate": TAX_RATE,
        "tax": _money(tax),
        "total": printed_total,
        "gstin": gstin,
    }
    if discount is not None:
        truth["discount"] = _money(discount)
    if shipping is not None:
        truth["shipping"] = _money(shipping)
    items = [Item(LABEL_X, HEADER_Y["vendor_name"], VENDOR_NAME, 56)]
    items += [Item(LABEL_X, y, line, 40) for y, line in zip(HEADER_Y["address"], ADDRESS_LINES)]
    items += [
        Item(LABEL_X, HEADER_Y["vendor_phone"], "Phone", 44), Item(VALUE_X, HEADER_Y["vendor_phone"], VENDOR_PHONE, 44),
        Item(LABEL_X, HEADER_Y["vendor_email"], "Email", 44), Item(VALUE_X, HEADER_Y["vendor_email"], VENDOR_EMAIL, 44),
        Item(LABEL_X, TITLE_Y, "TAX INVOICE", 64),
    ]
    for field, label, y in ROWS:
        if field == "total" and omit_total:
            continue
        items += [Item(LABEL_X, y, label, 44), Item(VALUE_X, y, truth[field], 44)]
    for field, (label, y) in EXTRA_ROWS.items():
        if field in truth:
            items += [Item(LABEL_X, y, label, 44), Item(VALUE_X, y, truth[field], 44)]
    if inclusive:
        items.append(Item(LABEL_X, INCLUSIVE_Y, INCLUSIVE_NOTE, 44))
    if omit_total:
        del truth["total"]  # the line is not on the page
    return items, truth


def render_invoice(
    *,
    subtotal: Decimal,
    tax: Decimal,
    total_text: str | None = None,
    blur_total: bool = False,
    omit_total: bool = False,
    gstin: str = VALID_GSTIN,
    discount: Decimal | None = None,
    shipping: Decimal | None = None,
    inclusive: bool = False,
) -> tuple[Image.Image, dict[str, str]]:
    """Draw an invoice and return the image with the exact strings printed on it (a blurred total is still
    listed: it is printed, then smudged; an omitted total is not)."""
    items, truth = invoice_items(
        subtotal=subtotal, tax=tax, total_text=total_text, omit_total=omit_total, gstin=gstin,
        discount=discount, shipping=shipping, inclusive=inclusive,
    )
    image = Image.new("RGB", PAGE_SIZE, "white")
    draw = ImageDraw.Draw(image)
    for item in items:
        draw.text((item.x, item.y), item.text, fill="black", font=_font(item.size))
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
        "The total is smudged. VERIX re-reads the region; when nothing readable comes back it calculates the total from the verified subtotal and tax and marks it Derived.",
    ),
    Sample(
        "wrong_total",
        "Wrong total",
        "The printed total does not equal subtotal plus tax, as if a digit were misread. The totals check fails and nothing is accepted.",
    ),
    Sample(
        "missing_total",
        "Missing total",
        "The Total line is absent. VERIX calculates it from the verified subtotal and tax and marks it Derived, with the formula.",
    ),
    Sample(
        "bad_gstin",
        "Invalid GSTIN",
        "The GSTIN looks right but its check character is wrong, so it cannot be verified.",
    ),
]
SAMPLE_NAMES = frozenset(s.name for s in SAMPLES)

_SUBTOTAL, _TAX = Decimal("21186.44"), Decimal("3813.56")
_OPTIONS: dict[str, dict] = {
    "clean": {},
    "blurred_total": {"blur_total": True},
    "wrong_total": {"total_text": "Rs. 26,000.00"},
    "missing_total": {"omit_total": True},
    "bad_gstin": {"gstin": bad_gstin()},
}


def _png(image: Image.Image) -> bytes:
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


@lru_cache(maxsize=len(SAMPLES))
def render_sample(name: str) -> bytes:
    """PNG bytes of a named sample, rendered in memory. Raises KeyError for an unknown name."""
    image, _ = render_invoice(subtotal=_SUBTOTAL, tax=_TAX, **_OPTIONS[name])
    return _png(image)


# --- other document types: a text-layer PDF, a scanned PDF, a blurred photo, a narrow receipt ---

RECEIPT_SIZE = (720, 1100)
RECEIPT_ADDRESS_LINES = ("Shop 7, Market Road", "Nashik 422001")
# A till receipt: vendor, a date, the GST rate line, the GST amount and a total. No invoice number, subtotal or GSTIN.
RECEIPT_ITEMS = [
    Item(40, 40, "Sunrise General Store", 44),
    Item(40, 110, RECEIPT_ADDRESS_LINES[0], 32),
    Item(40, 155, RECEIPT_ADDRESS_LINES[1], 32),
    Item(40, 220, "Tel", 34), Item(330, 220, "+91 253 555 0198", 34),
    Item(40, 290, "Date", 34), Item(330, 290, "14/03/2025", 34),
    Item(40, 420, "GST", 34), Item(330, 420, "18%", 34),
    Item(40, 490, "GST", 34), Item(330, 490, "Rs. 180.00", 34),
    Item(40, 560, "Total", 34), Item(330, 560, "Rs. 1,180.00", 34),
]
_RECEIPT_TRUTH = {
    "vendor_name": "Sunrise General Store",
    "vendor_address": ", ".join(RECEIPT_ADDRESS_LINES),
    "vendor_phone": "+91 253 555 0198",
    "date": "14/03/2025",
    "tax_rate": "18%",
    "tax": "Rs. 180.00",
    "total": "Rs. 1,180.00",
}


def make_receipt() -> bytes:
    """PNG bytes of a narrow till receipt (ground truth: SAMPLE_TRUTH["receipt"])."""
    image = Image.new("RGB", RECEIPT_SIZE, "white")
    draw = ImageDraw.Draw(image)
    for item in RECEIPT_ITEMS:
        draw.text((item.x, item.y), item.text, fill="black", font=_font(item.size))
    return _png(image)


def _sample_items(name: str) -> list[Item]:
    return invoice_items(subtotal=_SUBTOTAL, tax=_TAX, **{k: v for k, v in _OPTIONS[name].items() if k != "blur_total"})[0]


def make_pdf_sample(name: str) -> bytes:
    """A PDF whose page carries the sample's text as a real text layer (no raster image). The blurred_total
    sample has a sharp text layer: a blur only exists in pixels."""
    scale = 72 / PDF_DPI
    with pymupdf.open() as doc:
        page = doc.new_page(width=PAGE_SIZE[0] * scale, height=PAGE_SIZE[1] * scale)
        for item in _sample_items(name):
            page.insert_text(
                (item.x * scale, (item.y + item.size * 0.95) * scale), item.text,
                fontsize=item.size * 0.75 * scale, fontname="helv",
            )
        return doc.tobytes()


def make_scanned_pdf(name: str) -> bytes:
    """A PDF that holds only the sample's picture: no text layer."""
    scale = 72 / PDF_DPI
    with pymupdf.open() as doc:
        page = doc.new_page(width=PAGE_SIZE[0] * scale, height=PAGE_SIZE[1] * scale)
        page.insert_image(page.rect, stream=render_sample(name))
        return doc.tobytes()


def make_blurred_photo(name: str) -> bytes:
    """A photographed page: slight rotation, a soft blur, grey background and noise (seeded, so repeatable)."""
    with Image.open(io.BytesIO(render_sample(name))) as page:
        return _png(photo(page.convert("RGB")))


def photo(page: Image.Image, angle: float = 2.0) -> Image.Image:
    """`page` as a photograph: rotated by `angle` degrees, a soft blur, grey background and noise."""
    shot = page.rotate(angle, resample=Image.Resampling.BICUBIC, fillcolor=(235, 235, 235))
    shot = shot.filter(ImageFilter.GaussianBlur(1.3))
    noise = Image.effect_noise(shot.size, 14).convert("RGB")
    return Image.blend(shot, noise, 0.06)


def make_variant(
    name: str = "clean", *, texts: dict[str, str] | None = None, smudge: tuple[str, ...] = (), omit: tuple[str, ...] = (),
    smudge_radius: int = SMUDGE_RADIUS,
) -> tuple[bytes, dict[str, str]]:
    """PNG of sample `name` with single-line fields changed: `texts` replaces what is printed for a field,
    `smudge` blurs that field's line (radius `smudge_radius`: 5 reads unreliably, 6+ not at all), `omit` leaves it off the page (`vendor_address` removes both address lines). Returns the PNG and the
    strings now printed (a smudged field is still listed, an omitted one is not)."""
    items, truth = invoice_items(subtotal=_SUBTOTAL, tax=_TAX, **{k: v for k, v in _OPTIONS[name].items() if k != "blur_total"})
    lines = {field: next(i for i in items if i.text == text and i.x == (LABEL_X if field == "vendor_name" else VALUE_X))
             for field, text in truth.items() if field != "vendor_address"}
    for field, text in (texts or {}).items():
        items[items.index(lines[field])] = lines[field] = Item(lines[field].x, lines[field].y, text, lines[field].size)
        truth[field] = text
    for field in omit:
        gone = [i for i in items if i.text in ADDRESS_LINES] if field == "vendor_address" else [lines[field]]
        for item in gone:
            items.remove(item)
        del truth[field]
    image = Image.new("RGB", PAGE_SIZE, "white")
    draw = ImageDraw.Draw(image)
    for item in items:
        draw.text((item.x, item.y), item.text, fill="black", font=_font(item.size))
    for field in smudge:
        line = lines[field]
        box = (line.x - 10, line.y - 10, 1600, line.y + line.size + 30)
        image.paste(image.crop(box).filter(ImageFilter.GaussianBlur(smudge_radius)), box[:2])
    return _png(image), truth


def _truth_of(name: str) -> dict[str, str]:
    return invoice_items(subtotal=_SUBTOTAL, tax=_TAX, **{k: v for k, v in _OPTIONS[name].items() if k != "blur_total"})[1]


# Ground truth per sample: exactly the strings the generator prints for each field.
SAMPLE_TRUTH: dict[str, dict[str, str]] = {s.name: _truth_of(s.name) for s in SAMPLES}
SAMPLE_TRUTH["receipt"] = dict(_RECEIPT_TRUTH)
