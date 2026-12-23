"""A small shop's invoices with known answers: SYNTHETIC pages drawn here, not real suppliers' documents.

The shop is Asha Traders. `INVOICES` lists what is printed; `counted` says whether a report may use it, and why not.
The expected figures in the tests are added up from these rows by hand-written sums, not by the code under test.
"""

import io
from dataclasses import dataclass
from decimal import Decimal

from PIL import Image, ImageDraw, ImageFilter

from app.rules import gstin_check_char
from app.samples import PAGE_SIZE, _font


def gstin(first14: str) -> str:
    return first14 + gstin_check_char(first14)


SHOP, SHOP_GSTIN = "Asha Traders", gstin("33AAPFA0939F1Z")
PROFILE = {"name": SHOP, "gstin": SHOP_GSTIN, "currency": "INR", "year_start_month": 4}
RICE = ("Salem Rice Mill", gstin("33AABCS1429B1Z"), "4 Mill Road, Salem 636001")
OIL = ("Kovai Oil Depot", gstin("33AACCK7711M1Z"), "18 Depot Street, Coimbatore 641001")
US = (SHOP, SHOP_GSTIN, "12 Bazaar Street, Trichy 620001")


@dataclass(frozen=True)
class Invoice:
    file: str
    section: str  # where the user uploads it
    seller: tuple[str, str, str]
    buyer: str
    number: str
    date: str  # as printed; "" = the date is smudged
    net: str
    rate: int  # GST percent; 0 = a plain bill with no tax line and no GST word
    title: str = "TAX INVOICE"
    split: bool = False  # CGST + SGST on two lines
    sign: str = "Rs. "
    copy_of: str | None = None  # the same page again (scaled, so other bytes)
    why: str | None = None  # why a report leaves it out; None = counted

    @property
    def tax(self) -> Decimal:
        return (Decimal(self.net) * self.rate / 100).quantize(Decimal("0.01"))

    @property
    def total(self) -> Decimal:
        return Decimal(self.net) + self.tax


CREDIT = "CREDIT NOTE"
INVOICES = (
    # the year before (1 April 2025 - 31 March 2026)
    Invoice("s01.png", "sale", US, "Meena Stores", "AT-101", "12-11-2025", "10000", 18),
    Invoice("s02.png", "sale", US, "Ravi Canteen", "AT-102", "31-03-2026", "4000", 5),  # last day of that year
    Invoice("p01.png", "purchase", RICE, SHOP, "SRM/881", "05-11-2025", "6000", 5),
    # this year (1 April 2026 - 31 March 2027)
    Invoice("s03.png", "sale", US, "Meena Stores", "AT-103", "01-04-2026", "8000", 18),  # first day
    Invoice("s04.png", "sale", US, "Ravi Canteen", "AT-104", "18-04-2026", "12500", 18, split=True),
    Invoice("s05.png", "sale", US, "Lotus Hotel", "AT-105", "09-05-2026", "22000", 18),
    Invoice("s06.png", "sale", US, "Meena Stores", "AT-106", "14-06-2026", "15000", 12),
    Invoice("s07.png", "sale", US, "Lotus Hotel", "AT-107", "21-07-2026", "18000", 18, split=True),
    Invoice("s08.png", "sale", US, "Ravi Canteen", "AT-108", "11-08-2026", "9500", 5),
    Invoice("s09.png", "sale", US, "Lotus Hotel", "AT-109", "16-09-2026", "30000", 18),
    Invoice("s10.png", "sale", US, "Meena Stores", "AT-110", "13-10-2026", "26000", 18),
    Invoice("s11.png", "sale", US, "Lotus Hotel", "AT-111", "17-11-2026", "20000", 18),
    Invoice("s12.png", "sale", US, "Lotus Hotel", "ACN-7", "24-11-2026", "5000", 18, title=CREDIT),  # a return
    Invoice("p02.png", "purchase", RICE, SHOP, "SRM/902", "03-04-2026", "9000", 5),
    Invoice("p03.png", "purchase", OIL, SHOP, "KOD-45", "12-05-2026", "14000", 5),
    Invoice("p04.png", "purchase", RICE, SHOP, "SRM/950", "08-07-2026", "11000", 5),
    Invoice("p05.png", "purchase", OIL, SHOP, "KOD-77", "15-09-2026", "16000", 5),
    Invoice("p06.png", "purchase", RICE, SHOP, "SRM/990", "19-11-2026", "12000", 5),
    Invoice("p07.png", "purchase", RICE, SHOP, "RCN-3", "25-11-2026", "2000", 5, title=CREDIT),  # goods sent back
    Invoice("p08.png", "purchase", ("Anand Packers", "", "3 Lake Road, Trichy 620002"), SHOP, "AP-77", "20-11-2026",
            "1500", 0, title="CASH BILL"),  # no GST at all
    # what a report must leave out
    Invoice("x1.png", "sale", US, "Lotus Hotel", "AT-109", "16-09-2026", "30000", 18, copy_of="s09.png",
            why="duplicate"),
    Invoice("x2.png", "sale", US, "Lotus Hotel", "PF-12", "02-11-2026", "50000", 18, title="PROFORMA INVOICE",
            why="proforma"),
    Invoice("x3.png", "purchase", ("Harbor Tools Inc", "", "9 Pier Street, Boston 02110"), SHOP, "HT-9", "06-10-2026",
            "900", 0, title="INVOICE", sign="USD ", why="currency"),
    Invoice("x4.png", "sale", US, "Ravi Canteen", "AT-112", "", "7000", 18, why="date"),
    # counted, with a warning: a supplier's bill put with the sales
    Invoice("w1.png", "sale", OIL, SHOP, "KOD-90", "20-08-2026", "3000", 5),
)


def money(value: Decimal, sign: str) -> str:
    return f"{sign}{value:,.2f}"


def render(invoice: Invoice) -> bytes:
    image = Image.new("RGB", PAGE_SIZE, "white")
    draw = ImageDraw.Draw(image)
    name, tax_id, address = invoice.seller

    def text(x: int, y: int, value: str, size: int = 28) -> None:
        draw.text((x, y), value, font=_font(size), fill="black")

    text(90, 80, invoice.title, 38)
    text(90, 160, name, 32)
    text(90, 212, address)
    if tax_id and invoice.rate:
        text(90, 260, f"GSTIN: {tax_id}")
    label = "Credit Note No:" if invoice.title == CREDIT else "Invoice No:"
    text(950, 160, label)
    text(1230, 160, invoice.number)
    text(950, 210, "Date:")
    text(1230, 210, invoice.date or "18-10-2026")
    text(90, 430, "Bill To")
    text(90, 476, invoice.buyer)
    text(90, 640, "Description")
    text(1300, 640, "Amount")
    net = Decimal(invoice.net)
    text(90, 700, "Goods as ordered")
    text(1300, 700, f"{net:,.2f}")
    rows = [("Subtotal", net)]
    if invoice.split:
        rows += [(f"{half} @ {invoice.rate // 2}%", invoice.tax / 2) for half in ("CGST", "SGST")]
    elif invoice.rate:
        rows += [(f"GST {invoice.rate}%", invoice.tax)]
    y = 1000
    for name_, value in [*rows, ("Total", invoice.total)]:
        text(900, y, name_)
        text(1250, y, money(value, invoice.sign))
        y += 56
    if not invoice.date:  # a smudge over the date
        box = (1215, 195, 1500, 260)
        image.paste(image.crop(box).filter(ImageFilter.GaussianBlur(14)), box)
    if invoice.copy_of:
        image = image.resize((PAGE_SIZE[0] * 9 // 10, PAGE_SIZE[1] * 9 // 10), Image.Resampling.LANCZOS)
    out = io.BytesIO()
    image.save(out, "PNG")
    return out.getvalue()
