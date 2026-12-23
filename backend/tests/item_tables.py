"""Item tables in the shapes invoices print them. SYNTHETIC pages drawn here, with the lines each one holds."""

from dataclasses import dataclass, field
from decimal import Decimal as D

from PIL import Image, ImageDraw

from app.samples import _font
from business_set import RICE

SIZE = (1654, 2339)


@dataclass(frozen=True)
class Page:
    headings: tuple[tuple[str, int, str], ...]  # (text, x, "l" | "r"): left- or right-aligned at x
    rows: tuple[tuple[str, ...], ...]  # cells as printed; "\n" in a name = a second line
    totals: tuple[tuple[str, str], ...]
    items: tuple[tuple[str, str | None, str], ...] | None  # (name, quantity, value before tax); None = must be refused
    grid: bool = False
    bold_head: bool = False
    size: int = 26


H = (("S.No", 90, "l"), ("Description of Goods", 190, "l"), ("HSN", 820, "l"), ("Qty", 1040, "r"), ("Rate", 1230, "r"), ("Amount", 1500, "r"))
PLAIN = (("Item", 90, "l"), ("Quantity", 850, "r"), ("Unit Price", 1130, "r"), ("Total", 1480, "r"))

PAGES: dict[str, Page] = {
    "gst_table": Page(H, (
        ("1", "Basmati Rice 25 kg", "1006", "4", "1,850.00", "7,400.00"), ("2", "Sunflower Oil 1 L", "1512", "24", "142.50", "3,420.00"),
        ("3", "Toor Dal 1 kg", "0713", "10", "168.00", "1,680.00")),
        (("Subtotal", "12,500.00"), ("GST 5%", "625.00"), ("Total", "13,125.00")),
        (("Basmati Rice 25 kg", "4", "7400.00"), ("Sunflower Oil 1 L", "24", "3420.00"), ("Toor Dal 1 kg", "10", "1680.00"))),
    "grid": Page(H, (
        ("1", "Cotton Shirt Blue", "6205", "40", "800.00", "32,000.00"), ("2", "Denim Jeans", "6203", "5", "1,200.00", "6,000.00")),
        (("Taxable Value", "38,000.00"), ("CGST @ 9%", "3,420.00"), ("SGST @ 9%", "3,420.00"), ("Grand Total", "44,840.00")),
        (("Cotton Shirt Blue", "40", "32000.00"), ("Denim Jeans", "5", "6000.00")), grid=True, bold_head=True),
    "simple_bill": Page(PLAIN, (("Blue Pen", "50", "10.00", "500.00"), ("Notebook 200 pages", "20", "50.00", "1,000.00")),
        (("Subtotal", "1,500.00"), ("Total", "1,500.00")), (("Blue Pen", "50", "500.00"), ("Notebook 200 pages", "20", "1000.00"))),
    "units_in_quantity": Page(H, (
        ("1", "Portland Cement", "2523", "120 Bags", "380.00", "45,600.00"), ("2", "Steel Rod 12 mm", "7214", "350.5 kg", "62.00", "21,731.00")),
        (("Subtotal", "67,331.00"), ("GST 18%", "12,119.58"), ("Total", "79,450.58")),
        (("Portland Cement", "120", "45600.00"), ("Steel Rod 12 mm", "350.5", "21731.00"))),
    "two_line_names": Page(H, (
        ("1", "Washing Machine 7 kg\nFully Automatic", "8450", "1", "18,500.00", "18,500.00"),
        ("2", "Refrigerator 253 L\nDouble Door", "8418", "2", "24,000.00", "48,000.00")),
        (("Subtotal", "66,500.00"), ("GST 18%", "11,970.00"), ("Total", "78,470.00")),
        (("Washing Machine 7 kg Fully Automatic", "1", "18500.00"), ("Refrigerator 253 L Double Door", "2", "48000.00"))),
    "invoice_discount": Page(H, (
        ("1", "Office Chair", "9401", "10", "4,500.00", "45,000.00"), ("2", "Desk Lamp", "9405", "10", "500.00", "5,000.00")),
        (("Subtotal", "50,000.00"), ("Discount", "5,000.00"), ("GST 18%", "8,100.00"), ("Total", "53,100.00")),
        (("Office Chair", "10", "40500.00"), ("Desk Lamp", "10", "4500.00"))),  # 10% off each
    "line_discount": Page((("Particulars", 90, "l"), ("Qty", 760, "r"), ("Rate", 960, "r"), ("Disc", 1160, "r"), ("Taxable Value", 1500, "r")), (
        ("Ceiling Fan 1200 mm", "8", "2,000.00", "10%", "14,400.00"), ("LED Bulb 9 W", "50", "90.00", "0%", "4,500.00")),
        (("Subtotal", "18,900.00"), ("GST 18%", "3,402.00"), ("Total", "22,302.00")),
        (("Ceiling Fan 1200 mm", "8", "14400.00"), ("LED Bulb 9 W", "50", "4500.00"))),
    "tax_in_amount": Page((("Product", 90, "l"), ("Qty", 700, "r"), ("Rate", 900, "r"), ("GST Amount", 1200, "r"), ("Amount", 1500, "r")), (
        ("Printer Paper A4", "10", "300.00", "540.00", "3,540.00"), ("Stapler", "5", "200.00", "180.00", "1,180.00")),
        (("Subtotal", "4,000.00"), ("GST 18%", "720.00"), ("Total", "4,720.00")),
        (("Printer Paper A4", "10", "3000.00"), ("Stapler", "5", "1000.00"))),
    "delivery_charge": Page(PLAIN, (("Garden Hose 30 m", "3", "900.00", "2,700.00"), ("Watering Can", "4", "250.00", "1,000.00")),
        (("Subtotal", "3,700.00"), ("Shipping", "300.00"), ("GST 18%", "720.00"), ("Total", "4,720.00")),
        (("Garden Hose 30 m", "3", "2700.00"), ("Watering Can", "4", "1000.00"))),
    "small_print": Page(H, tuple((str(i + 1), f"Spare Part Model {i + 11}", "8708", str(i + 2), "125.00", f"{(i + 2) * 125:,}.00") for i in range(9)),
        (("Subtotal", "6,750.00"), ("GST 18%", "1,215.00"), ("Total", "7,965.00")),
        tuple((f"Spare Part Model {i + 11}", str(i + 2), f"{(i + 2) * 125}.00") for i in range(9)), size=20),
    # must be refused
    "does_not_add_up": Page(H, (
        ("1", "Table Fan", "8414", "2", "1,500.00", "3,000.00"), ("2", "Wall Clock", "9105", "1", "700.00", "700.00")),
        (("Subtotal", "4,700.00"), ("GST 18%", "846.00"), ("Total", "5,546.00")), None),  # a line is missing
    "no_table": Page((), (), (("Subtotal", "2,000.00"), ("GST 18%", "360.00"), ("Total", "2,360.00")), None),
}


def render(name: str) -> Image.Image:
    return draw_page(PAGES[name])


def draw_page(
    page: Page, seller: tuple[str, str, str] = RICE, buyer: str = "Asha Traders", number: str = "SRM/1001", date: str = "14-05-2026"
) -> Image.Image:
    image = Image.new("RGB", SIZE, "white")
    draw = ImageDraw.Draw(image)

    def put(x: int, y: int, text: str, size: int = 28, align: str = "l", weight: int = 0) -> None:
        draw.text((x, y), text, font=_font(size), fill="black", anchor="la" if align == "l" else "ra", stroke_width=weight)

    put(90, 80, "TAX INVOICE" if any("GST" in t or "CGST" in t for t, _ in page.totals) else "CASH BILL", 38)
    put(90, 160, seller[0], 32)
    put(90, 212, seller[2])
    if any("GST" in t for t, _ in page.totals):
        put(90, 260, f"GSTIN: {seller[1]}")
    for i, (label, value) in enumerate((("Invoice No:", number), ("Date:", date))):
        put(950, 160 + 50 * i, label)
        put(1230, 160 + 50 * i, value)
    put(90, 430, "Bill To")
    put(90, 476, buyer)
    y, step = 640, page.size + 26
    top, edges = y - 14, []
    for text, x, align in page.headings:
        put(x, y, text, page.size, align, 1 if page.bold_head else 0)
    for row in page.rows:
        y += step
        edges.append(y - 14)
        for cell, (_, x, align) in zip(row, page.headings):
            for n, part in enumerate(cell.split("\n")):
                put(x, y + n * (page.size + 8), part, page.size, align)
        if any("\n" in c for c in row):
            y += page.size + 8
    if page.grid:
        bottom = y + step - 14
        for line in [top, *edges, bottom]:
            draw.line((70, line, 1530, line), fill="black", width=2)
        for x in (70, 170, 800, 930, 1070, 1260, 1530):
            draw.line((x, top, x, bottom), fill="black", width=2)
    y += 2 * step + 20
    for label, value in page.totals:
        put(900, y, label)
        put(1500, y, value, align="r")
        y += 54
    return image
