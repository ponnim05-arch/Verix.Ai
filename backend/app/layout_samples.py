"""A second invoice layout family with known ground truth: the common US-style template ('us_invoice').

A faithful rebuild of a generic invoice an owner uploaded: a big 'INVOICE' title at the left and a round 'LOGO' at the
right, the vendor block under the title, BILL TO / SHIP TO blocks, a right-hand block whose labels (INVOICE #,
INVOICE DATE, P.O.#, DUE DATE) and values sit in two separate columns, a QTY | DESCRIPTION | UNIT PRICE | AMOUNT table,
then Subtotal, a tax line that prints its rate inside the label ('Sales Tax 6.25%') and the total.

`render_us_invoice(variant)` returns the PNG bytes and the exact strings printed for each field. Fields this layout
does not print (GSTIN, phone, e-mail, discount, shipping) are not in the truth: they are absent, not wrong. Drawn in
memory; nothing is written to disk.
"""

from dataclasses import dataclass, replace
from decimal import ROUND_HALF_UP, Decimal
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from app.samples import PAGE_SIZE, _font, _png, photo

BOLD_CANDIDATES = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
)
CONDENSED = 0.72  # the template's headings are a condensed bold face: bold, squeezed horizontally
RED = (200, 60, 50)
NAVY = (30, 35, 80)

VENDOR = ("East Repair Inc.", "1912 Harvest Lane", "New York, NY 12210")
BILL_TO = ("John Smith", "2 Court Square", "New York, NY 12210")
SHIP_TO = ("John Smith", "3787 Pineview Drive", "Cambridge, MA 12210")
LINES = ((1, "Front and rear brake cables", Decimal("100.00")), (2, "New set of pedal arms", Decimal("15.00")),
         (3, "Labor 3hrs", Decimal("5.00")))
TERMS = ("Terms & Conditions", "Payment is due within 15 days", "Please make checks payable to: East Repair Inc.")


@dataclass(frozen=True)
class UsVariant:
    """One printed version of the template. `scale` multiplies the unit prices (a thousands separator appears)."""

    name: str
    quality: str = "high"  # high (A4 1654 px), medium (1240 px), low (800 px), photo (high, rotated, blurred, noisy)
    invoice_label: str = "INVOICE #"
    date_text: str = "11/02/2019"
    due_text: str = "26/02/2019"
    tax_label: str = "Sales Tax"
    rate: str = "6.25"
    currency: str = "$"
    total_label: str = "TOTAL"
    scale: int = 1


QUALITY_WIDTH = {"high": PAGE_SIZE[0], "medium": 1240, "low": 800, "photo": PAGE_SIZE[0]}


def _bold(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for candidate in BOLD_CANDIDATES:
        if Path(candidate).exists():
            return ImageFont.truetype(candidate, size)
    return _font(size)


def _amount(value: Decimal) -> str:
    return f"{value:,.2f}"


def _text(image: Image.Image, xy: tuple[int, int], text: str, size: int, *, bold: bool = False, condensed: bool = False,
          fill=(0, 0, 0), anchor: str = "la") -> None:
    """Draw `text` with its anchor at `xy` ('la' left, 'ra' right, 'ma' centre). A condensed heading is drawn bold
    on its own canvas and squeezed to CONDENSED of its width."""
    font = _bold(size) if bold or condensed else _font(size)
    if not condensed:
        ImageDraw.Draw(image).text(xy, text, font=font, fill=fill, anchor=anchor)
        return
    left, top, right, bottom = font.getbbox(text)
    canvas = Image.new("RGBA", (right + 4, bottom + 4), (0, 0, 0, 0))
    ImageDraw.Draw(canvas).text((0, 0), text, font=font, fill=fill)
    canvas = canvas.resize((max(1, int(canvas.width * CONDENSED)), canvas.height), Image.Resampling.LANCZOS)
    x = xy[0] - {"l": 0, "r": canvas.width, "m": canvas.width // 2}[anchor[0]]
    image.paste(canvas, (x, xy[1]), canvas)


def amounts(variant: UsVariant) -> dict[str, Decimal]:
    subtotal = sum(qty * price * variant.scale for qty, _, price in LINES)
    tax = (subtotal * Decimal(variant.rate) / 100).quantize(Decimal("0.01"), ROUND_HALF_UP)
    return {"subtotal": subtotal, "tax": tax, "total": subtotal + tax}


def truth_of(variant: UsVariant) -> dict[str, str]:
    """The exact strings the page prints for each field it carries."""
    money = amounts(variant)
    return {
        "vendor_name": VENDOR[0],
        "vendor_address": ", ".join(VENDOR[1:]),
        "invoice_number": "US-001",
        "date": variant.date_text,
        "customer_name": BILL_TO[0],
        "subtotal": _amount(money["subtotal"]),
        "tax_rate": f"{variant.rate}%",
        "tax": _amount(money["tax"]),
        "total": f"{variant.currency}{_amount(money['total'])}",
    }


def _page(variant: UsVariant) -> Image.Image:
    money = amounts(variant)
    image = Image.new("RGB", PAGE_SIZE, "white")
    draw = ImageDraw.Draw(image)
    _text(image, (120, 105), "INVOICE", 160, condensed=True, fill=NAVY)
    draw.ellipse((1344, 116, 1534, 306), fill=(170, 170, 170))  # its bottom reaches the vendor line, as printed
    _text(image, (1439, 186), "LOGO", 52, condensed=True, fill="white", anchor="ma")
    _text(image, (120, 290), VENDOR[0], 28, bold=True)
    for k, line in enumerate(VENDOR[1:]):
        _text(image, (120, 345 + 40 * k), line, 27)
    for x, title, block in ((120, "BILL TO", BILL_TO), (578, "SHIP TO", SHIP_TO)):
        _text(image, (x, 476), title, 38, condensed=True)
        for k, line in enumerate(block):
            _text(image, (x, 532 + 40 * k), line, 27)
    labels = (variant.invoice_label, "INVOICE DATE", "P.O.#", "DUE DATE")
    values = ("US-001", variant.date_text, "2312/2019", variant.due_text)
    for k, (label, value) in enumerate(zip(labels, values)):
        _text(image, (1017, 476 + 56 * k), label, 38, condensed=True)
        _text(image, (1534, 484 + 56 * k), value, 27, anchor="ra")
    draw.line((120, 752, 1534, 752), fill=RED, width=4)
    for x, head, anchor in ((187, "QTY", "ma"), (760, "DESCRIPTION", "ma"), (1153, "UNIT PRICE", "ra"),
                            (1512, "AMOUNT", "ra")):
        _text(image, (x, 772), head, 36, condensed=True, anchor=anchor)
    draw.line((120, 822, 1534, 822), fill=RED, width=4)
    for k, (qty, description, price) in enumerate(LINES):
        y = 860 + 70 * k
        _text(image, (187, y), str(qty), 27, anchor="ma")
        _text(image, (283, y), description, 27)
        _text(image, (1153, y), _amount(price * variant.scale), 27, anchor="ra")
        _text(image, (1512, y), _amount(qty * price * variant.scale), 27, anchor="ra")
    _text(image, (1153, 1100), "Subtotal", 27, anchor="ra")
    _text(image, (1512, 1100), _amount(money["subtotal"]), 27, anchor="ra")
    _text(image, (1153, 1170), f"{variant.tax_label} {variant.rate}%", 27, anchor="ra")
    _text(image, (1512, 1170), _amount(money["tax"]), 27, anchor="ra")
    _text(image, (1153, 1238), variant.total_label, 46, condensed=True, anchor="ra")
    _text(image, (1512, 1238), f"{variant.currency}{_amount(money['total'])}", 46, condensed=True, anchor="ra")
    _text(image, (120, 1500), TERMS[0], 34, condensed=True, fill=RED)
    for k, line in enumerate(TERMS[1:]):
        _text(image, (120, 1556 + 40 * k), line, 27)
    return image


@lru_cache(maxsize=64)
def render_us_invoice(variant: UsVariant) -> tuple[bytes, tuple[tuple[str, str], ...]]:
    """PNG bytes of `variant` at its quality, and its ground truth as (field, printed string) pairs."""
    image = _page(variant)
    if variant.quality == "photo":
        image = photo(image)
    elif QUALITY_WIDTH[variant.quality] != image.width:
        width = QUALITY_WIDTH[variant.quality]
        image = image.resize((width, round(image.height * width / image.width)), Image.Resampling.LANCZOS)
    return _png(image), tuple(truth_of(variant).items())


BASE = UsVariant("us_invoice")
# The owner's invoice at four qualities, then one label/currency/date variant per line (cycling through qualities).
CORPUS: tuple[UsVariant, ...] = (
    BASE,
    replace(BASE, name="us_medium", quality="medium"),
    replace(BASE, name="us_low", quality="low"),
    replace(BASE, name="us_photo", quality="photo"),
    replace(BASE, name="tax_label_tax", tax_label="Tax", quality="medium"),
    replace(BASE, name="vat_eur_total_due", tax_label="VAT", rate="20", currency="€", total_label="Total Due"),
    replace(BASE, name="vat_gbp_balance_due", tax_label="VAT", rate="20", currency="£", total_label="Balance Due",
            quality="medium"),
    replace(BASE, name="gst_inr_amount_due", tax_label="GST", rate="18", currency="₹", total_label="Amount Due"),
    replace(BASE, name="igst_rs", tax_label="IGST", rate="18", currency="Rs. ", quality="medium"),
    replace(BASE, name="mmdd_date", date_text="02/11/2019", due_text="02/26/2019"),
    replace(BASE, name="month_name_date", date_text="12 Mar 2019", due_text="27 Mar 2019", quality="medium"),
    replace(BASE, name="invoice_no_label", invoice_label="Invoice No"),
    replace(BASE, name="inv_no_label", invoice_label="Inv. No.", quality="medium"),
    replace(BASE, name="thousands_amount_due", scale=100, total_label="Amount Due"),
    replace(BASE, name="low_vat_eur", tax_label="VAT", rate="20", currency="€", quality="low"),
    replace(BASE, name="photo_balance_due", total_label="Balance Due", quality="photo"),
)


def corpus_truth(variant: UsVariant) -> dict[str, str]:
    return dict(render_us_invoice(variant)[1])


def png_of(variant: UsVariant) -> bytes:
    return render_us_invoice(variant)[0]

