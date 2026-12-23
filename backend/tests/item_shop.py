"""Four months of a SYNTHETIC shop, as invoices with item tables, and its figures added by hand. No page of it is real.

It holds the example the plan was agreed on: 100 shirts bought for 50,000 and 40 of them sold for 32,000 earn 12,000. They do
not lose 18,000. The shirt is also bought and sold under two names.
"""

import io
from dataclasses import dataclass
from decimal import Decimal as D

from business_set import OIL, RICE, US, gstin
from item_tables import H, Page, draw_page

CLOTH = ("Erode Textile House", gstin("33AAACE5512G1Z"), "7 Loom Street, Erode 638001")
LIGHT = ("Anna Electricals", gstin("33AABCA2284K1Z"), "31 Mount Road, Chennai 600002")


@dataclass(frozen=True)
class Bill:
    file: str
    section: str
    other: tuple[str, str, str] | str  # the supplier of a purchase, or the customer of a sale
    number: str
    date: str  # dd-mm-yyyy
    rate: int  # GST per cent
    items: tuple[tuple[str, int, int], ...]  # (name, quantity, rate)

    def render(self) -> bytes:
        net = sum(q * r for _, q, r in self.items)
        tax = D(net) * self.rate / 100
        rows = tuple((str(i), n, "", str(q), f"{r:,}.00", f"{q * r:,}.00") for i, (n, q, r) in enumerate(self.items, 1))
        page = Page(H, rows, (("Subtotal", f"{net:,}.00"), (f"GST {self.rate}%", f"{tax:,.2f}"), ("Total", f"{net + tax:,.2f}")), None)
        seller, buyer = (US, self.other) if self.section == "sale" else (self.other, US[0])
        out = io.BytesIO()
        draw_page(page, seller, buyer, self.number, self.date).save(out, "PNG")
        return out.getvalue()


BILLS = (
    Bill("b01.png", "purchase", RICE, "SRM/2201", "03-08-2026", 5, (("Basmati Rice 25 kg", 40, 1500), ("Toor Dal 1 kg", 200, 120))),
    Bill("b02.png", "purchase", CLOTH, "ETH/318", "05-08-2026", 5, (("Cotton Shirt", 100, 500),)),
    Bill("b03.png", "purchase", LIGHT, "AE-7741", "08-08-2026", 18, (("Ceiling Fan", 20, 1500), ("LED Bulb 9W", 200, 60))),
    Bill("b04.png", "purchase", OIL, "KOD/92", "02-09-2026", 18, (("Office Chair", 2, 4000),)),
    Bill("s01.png", "sale", "Lotus Hotel", "AT-501", "10-09-2026", 5, (("Basmati Rice 25 kg", 10, 1850), ("Toor Dal 1 kg", 40, 160))),
    Bill("s02.png", "sale", "Green Park Residency", "AT-502", "20-09-2026", 18, (("Ceiling Fan", 4, 2000), ("LED Bulb 9W", 30, 95))),
    Bill("s03.png", "sale", "Lotus Hotel", "AT-503", "05-10-2026", 5, (("Basmati Rice 25 kg", 12, 1850), ("Toor Dal 1 kg", 50, 160))),
    Bill("s04.png", "sale", "Vetri Stores", "AT-504", "12-10-2026", 5, (("Mens Cotton Shirt", 40, 800),)),
    Bill("s05.png", "sale", "Green Park Residency", "AT-505", "20-10-2026", 18, (("Ceiling Fan", 3, 2000), ("LED Bulb 9W", 40, 95))),
    Bill("s06.png", "sale", "Lotus Hotel", "AT-506", "06-11-2026", 5, (("Basmati Rice 25 kg", 4, 1850), ("Toor Dal 1 kg", 20, 160))),
    Bill("s07.png", "sale", "Green Park Residency", "AT-507", "15-11-2026", 18, (("Ceiling Fan", 5, 2000), ("LED Bulb 9W", 60, 95))),
)
DEPARTMENTS = {
    "Basmati Rice 25 kg": "Grocery", "Toor Dal 1 kg": "Grocery", "Cotton Shirt": "Clothing", "Ceiling Fan": "Electrical", "LED Bulb 9W": "Electrical",
}
EXPENSES = (("2026-11-02", "Rent", "10000"), ("2026-11-04", "Electricity", "2500"))

# Added by hand. Rice 26 x (1850 - 1500) = 9,100; dal 110 x (160 - 120) = 4,400; fans 12 x (2000 - 1500) = 6,000;
# bulbs 130 x (95 - 60) = 4,550; shirts 40 x (800 - 500) = 12,000. Together 36,050; less 12,500 expenses = 23,550.
SALES, COST, GROSS, NET = "134050.00", "98000.00", "36050.00", "23550.00"
BY_DEPARTMENT = {"Grocery": ("65700.00", "13500.00"), "Electrical": ("36350.00", "10550.00"), "Clothing": ("32000.00", "12000.00")}
