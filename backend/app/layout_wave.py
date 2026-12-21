"""A third invoice layout family with known ground truth: the 'wave' GST template (blue wave header, 791 x 1024 px).

A rebuild of an invoice an owner uploaded (791 x 1024, small type): the invoice number and date are WHITE on a blue
header, the item table has a white-on-blue header row and a white-on-blue totals row whose cells sit under the column
titles (Item Rate, Discount, Tax, Amount), a fake all-digit GSTIN, 'Shipping to' as a block title next to a separate
'Shipping Details :' amount, and 'Total Amount :' as the label of the grand total. Every amount starts with a rupee sign.

`render_wave_invoice()` returns the PNG bytes and the exact strings printed for each field. Fields the page does not
print (vendor address, phone, e-mail) are not in the truth: they are absent, not wrong. Drawn in memory.
"""

import io
import math
import random
from functools import lru_cache

from PIL import Image, ImageDraw, ImageFilter, ImageFont

from app.samples import _font

SIZE = (791, 1024)
BLUE = (0, 149, 249)
BAR_LEFT, BAR_RIGHT = (72, 171, 252), (123, 171, 255)
BOLD = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"

TRUTH = {
    "invoice_number": "INV-000125",
    "date": "12-May-2021",
    "vendor_name": "Zetran Corporation",
    "gstin": "123456789321456",
    "customer_name": "Rakesh Enterprises",
    "subtotal": "29,280",
    "discount": "2,800",
    "tax_rate": "18%",
    "tax": "5,270.4",
    "shipping": "500.00",
    "total": "32,250.4",
}
# (name, scale): the owner's page at its real size, then at twice the size
WAVE_CORPUS = (("wave_native", 1, None), ("wave_2x", 2, None), ("wave_blur", 1, "blur"), ("wave_jpeg", 1, "jpeg"), ("wave_soft", 1, "soft"))
HEADS = (("Item Description", 94, "l"), ("HSN", 270, "m"), ("Qty", 340, "m"), ("Item Rate", 423, "m"),
         ("Discount", 526, "m"), ("Tax", 623, "m"), ("Amount", 712, "m"))
ROWS = (
    (("Washing Machine -", "6.2KG Samsung", "Fully Automatic"), "845011", "₹13,290", "₹ 1300", "10%", "₹ 2392.2", "₹ 14,382.2"),
    (("Refrigerator - 198L", "Direct Cool Single", "Door 4 Star"), "29033919", "₹15,990", "₹ 1500", "10%", "₹ 2878.2", "₹ 17,368.2"),
)
TOTALS = (("Total", 262), ("2", 340), ("₹ 29,280", 423), ("₹ 2,800", 526), ("₹ 5,270.4", 623), ("₹ 31,750.4", 712))


def _bold(size: int):
    try:
        return ImageFont.truetype(BOLD, size)
    except OSError:
        return _font(size)


def _text(draw, xy, text, size, *, bold=False, fill=(0, 0, 0), anchor="la"):
    draw.text(xy, text, font=_bold(size) if bold else _font(size), fill=fill, anchor=anchor)


def _gradient_bar(image: Image.Image, box: tuple[int, int, int, int]) -> None:
    x0, y0, x1, y1 = box
    draw = ImageDraw.Draw(image)
    for x in range(x0, x1):
        t = (x - x0) / (x1 - x0)
        draw.line((x, y0, x, y1), fill=tuple(round(a + (b - a) * t) for a, b in zip(BAR_LEFT, BAR_RIGHT)))


def _header(image: Image.Image) -> None:
    draw = ImageDraw.Draw(image)
    for x in range(SIZE[0]):  # the band's lower edge is a wave
        draw.line((x, 0, x, 76 + round(8 * math.sin(x / 120 - 1.2))), fill=BLUE)
    font = _bold(14)  # 'INV-000125', letter-spaced, right-aligned at 751
    x = 751 - sum(font.getlength(ch) + 1.5 for ch in TRUTH["invoice_number"])
    for ch in TRUTH["invoice_number"]:
        _text(draw, (x, 30), ch, 14, bold=True, fill="white")
        x += font.getlength(ch) + 1.5
    _text(draw, (751, 55), "Date : " + TRUTH["date"], 9, fill="white", anchor="ra")


def _page() -> Image.Image:
    image = Image.new("RGB", SIZE, "white")
    draw = ImageDraw.Draw(image)
    _header(image)
    _text(draw, (34, 93), "zetran", 11, bold=True, fill=(20, 30, 90))
    _text(draw, (103, 80), TRUTH["vendor_name"], 12)
    _text(draw, (103, 105), "GSTIN: " + TRUTH["gstin"], 9)
    for x, title, lines in ((35, "Bill to", ("Rakesh Enterprises", "Address: 2nd Floor, 12th Main", "Road, Sector 6,Mysore,", "Karnataka, 570001")),
                            (245, "Shipping to", ("Rakesh Enterprises", "Address: 2nd Floor, 12th Main", "Road, Sector 6,Mysore,", "Karnataka, 570001"))):
        _text(draw, (x, 145), title, 9, bold=True)
        for k, line in enumerate(lines):
            _text(draw, (x, 166 + 15 * k), line, 8)
        _text(draw, (x, 231), "GSTIN: 123456789321456", 8)
    _text(draw, (533, 145), "Additional Details", 9, bold=True)
    for k, line in enumerate(("PO Bill No: 9751", "E-way Bill No: 0845 6845 2013", "Vehicle No: TN-38-AY-5143")):
        _text(draw, (533, 166 + 15 * k), line, 8)
    _gradient_bar(image, (35, 253, 757, 286))
    for text, x, how in HEADS:
        _text(draw, (x, 270), text, 9, bold=True, fill="white", anchor="l" + "m" if how == "l" else "mm")
    for k, (item, hsn, rate, disc, disc_pct, tax, amount) in enumerate(ROWS):
        y = 319 + 43 * k
        draw.rectangle((35, y - 4, 62, y + 24), fill=(205, 205, 205))
        for j, line in enumerate(item):
            _text(draw, (94, y + 13 * j), line, 8)
        for text, x in ((hsn, 270), ("1", 340), (rate, 423), (disc, 526), (tax, 623), (amount, 712)):
            _text(draw, (x, y + 2), text, 8, anchor="ma")
        _text(draw, (340, y + 15), "pcs", 5, anchor="ma")
        _text(draw, (526, y + 15), disc_pct, 5, anchor="ma")
        _text(draw, (623, y + 15), "18%", 5, anchor="ma")
    _gradient_bar(image, (35, 470, 757, 503))
    for text, x in TOTALS:
        _text(draw, (x, 487), text, 9, bold=True, fill="white", anchor="mm")
    _text(draw, (35, 541), "Bank Details", 9, bold=True)
    for k, (label, value) in enumerate((("Account Number:", "123455667788990"), ("IFSC code:", "SBIN0000811"),
                                         ("Bank & Branch:", "State Bank of India, AVANIGADDA"))):
        _text(draw, (35, 558 + 13 * k), label, 7)
        _text(draw, (164, 558 + 13 * k), value, 7)
    _text(draw, (489, 548), "Shipping Details :", 8, anchor="la")
    _text(draw, (734, 548), "₹ 500.00", 8, anchor="ra")
    _text(draw, (483, 582), "Total Amount :", 10, bold=True)
    _text(draw, (734, 582), "₹ 32,250.4", 10, bold=True, anchor="ra")
    rng = random.Random(7)
    for gx in range(25):  # a QR block
        for gy in range(25):
            if rng.random() < 0.5:
                draw.rectangle((35 + gx * 2, 621 + gy * 2, 36 + gx * 2, 622 + gy * 2), fill="black")
    _text(draw, (171, 621), "Scan & Pay", 8, bold=True)
    _text(draw, (171, 636), "prasathupi@paytm", 7)
    _text(draw, (171, 652), "Scan with your payment to make payment", 6)
    draw.line([(600 + i, 660 + 18 * math.sin(i / 7)) for i in range(120)], fill="black", width=2)
    _text(draw, (700, 690), "Authorised Signature", 7, anchor="ma")
    _text(draw, (35, 720), "Terms & Notes", 8, bold=True)
    _text(draw, (35, 736), "Return and replace of order is valid only within 7 days of delivery.", 7)
    return image


# A screenshot of a screenshot is softer than a page drawn once: the live report on the owner's real file lost the
# invoice number, date, subtotal and tax while the total and shipping still read. These variants degrade the replica
# the same way (not the same file): a Gaussian blur, a JPEG round trip, and 2x drawn then shrunk with a blur.
DEGRADE = ("blur", "jpeg", "soft")


def _degrade(image: Image.Image, kind: str) -> Image.Image:
    if kind == "blur":
        return image.filter(ImageFilter.GaussianBlur(0.9))
    if kind == "jpeg":
        buf = io.BytesIO()
        image.save(buf, format="JPEG", quality=55)
        return Image.open(io.BytesIO(buf.getvalue())).convert("RGB")
    big = image.resize((SIZE[0] * 2, SIZE[1] * 2), Image.Resampling.LANCZOS).filter(ImageFilter.GaussianBlur(1.6))
    return big.resize(SIZE, Image.Resampling.LANCZOS)  # "soft"


@lru_cache(maxsize=8)
def render_wave_invoice(scale: int = 1, degrade: str | None = None) -> tuple[bytes, tuple[tuple[str, str], ...]]:
    """PNG bytes of the page (`scale` times 791 x 1024, optionally degraded) and its truth as (field, printed) pairs."""
    image = _page()
    if degrade:
        image = _degrade(image, degrade)
    if scale != 1:
        image = image.resize((SIZE[0] * scale, SIZE[1] * scale), Image.Resampling.LANCZOS)
    out = io.BytesIO()
    image.save(out, format="PNG")
    return out.getvalue(), tuple(TRUTH.items())
