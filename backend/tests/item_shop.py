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
EXPENSES = (("2026-11-02", "Rent", "10000"), ("2026-11-04", "Electricity", "2500"))

# Added by hand: (sales, purchases, change in unsold stock, expenses, profit).
# August buys 176,000 of goods and sells nothing: all of it is stock. The office chairs of September are never sold: a cost.
# September takes 10 rice x 1,500 + 40 dal x 120 + 4 fans x 1,500 + 30 bulbs x 60 = 27,600 out of stock,
# October 12 rice + 50 dal + 40 shirts x 500 + 3 fans + 40 bulbs = 50,900, November 4 rice + 20 dal + 5 fans + 60 bulbs = 19,500.
MONTHS = {
    "2026-08": ("0.00", "176000.00", "176000.00", "0.00", "0.00"),
    "2026-09": ("35750.00", "8000.00", "-27600.00", "0.00", "150.00"),
    "2026-10": ("72000.00", "0.00", "-50900.00", "0.00", "21100.00"),
    "2026-11": ("26300.00", "0.00", "-19500.00", "12500.00", "-5700.00"),
}
YEAR = ("134050.00", "184000.00", "78000.00", "12500.00", "15550.00")
# Until VERIX is told that the shirt it sold is the shirt it bought, the 50,000 of shirts are a cost without a sale:
# 134,050 - 184,000 + 48,000 (rice 21,000, dal 10,800, fans 12,000, bulbs 4,200).
BEFORE_JOINING = "-1950.00"
