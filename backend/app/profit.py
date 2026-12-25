"""The profit and loss of every month and year. Pure, `Decimal` only.

    profit = sales - purchases + change in unsold stock - expenses

It takes in every counted sale and purchase, so it always agrees with the business report. Unsold stock is added back
because goods still on the shelf are not lost: 100 shirts bought for 50,000 and 40 sold for 32,000 are a profit of 12,000, not a
loss of 18,000. Only stock VERIX can prove is added back: goods with a quantity on the item lists that are also sold under
the same name, at their average cost. All other purchases count as a cost in full, and those goods are named.
"""

from bisect import bisect_right
from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from app.business import DEFAULT_PROFILE, Judged, _back, _label, _money, _months, _year_of
from app.products import Catalogue, Product

ZERO = Decimal(0)


@dataclass
class _Stock:
    quantity: Decimal = ZERO
    value: Decimal = ZERO
    unit: str | None = None
    average: Decimal = ZERO  # of the last stock, kept when it runs out (for goods that come back)
    short: Decimal = ZERO  # sold before a purchase of it was seen: the next purchase pays for it

    def put(self, quantity: Decimal, value: Decimal) -> None:
        """Goods that arrive. What was already sold is not stock."""
        late = min(self.short, quantity)
        self.short -= late
        self.quantity += quantity - late
        self.value += value * (quantity - late) / quantity
        if self.quantity:
            self.average = self.value / self.quantity

    def take(self, quantity: Decimal) -> None:
        taken = min(quantity, self.quantity)
        self.short += quantity - taken
        self.quantity -= taken
        self.value = self.quantity * self.average

    def forget(self) -> None:
        """How much is left cannot be known: none is claimed."""
        self.quantity = self.value = ZERO


def _unsold(counted: list[Judged], catalogue: Catalogue) -> tuple[list[tuple[str, Decimal]], set[int], dict[int, _Stock], set[int]]:
    """([(month, value of the unsold stock at its end)], products ever sold, their stock now, products that cannot be counted)."""
    sold = {id(catalogue.of(i[0])) for j in counted if j.entry.section == "sale" and j.entry.kind != "credit_note" for i in j.entry.items}
    stocks: dict[int, _Stock] = defaultdict(_Stock)
    unclear: set[int] = set()
    closing: dict[str, Decimal] = {}
    # purchases of a day come before its sales: goods bought in the morning can be sold in the afternoon
    for j in sorted(counted, key=lambda j: (j.entry.date, j.entry.section == "sale")):
        back = j.entry.kind == "credit_note"
        for name, quantity_text, unit, net in j.entry.items:
            product = id(catalogue.of(name))
            if product not in sold:
                continue
            stock, quantity = stocks[product], Decimal(quantity_text) if quantity_text else ZERO
            if j.entry.section == "purchase":
                if quantity <= 0:
                    continue  # no quantity: a cost, not stock
                if back:
                    stock.quantity, stock.value = max(stock.quantity - quantity, ZERO), max(stock.value - Decimal(net), ZERO)
                    if not stock.quantity:
                        stock.value = ZERO
                    continue
                if not stock.quantity:
                    stock.unit = unit or stock.unit
                stock.put(quantity, Decimal(net))
            elif quantity <= 0 or (unit and stock.unit and unit.rstrip("s") != stock.unit.rstrip("s")):
                if stock.quantity:
                    unclear.add(product)
                stock.forget()
            elif back:
                stock.put(quantity, quantity * stock.average)
            else:
                stock.take(quantity)
        closing[j.entry.date[:7]] = Decimal(_money(sum((s.value for s in stocks.values()), ZERO)))
    return sorted(closing.items()), sold, stocks, unclear


def build(
    judged: list[Judged], catalogue: Catalogue, expenses: list[tuple[str, dict]], profile: dict | None, year: int | None,
    today: date,
) -> dict:
    """`year` is the calendar year the financial year starts in; None = the newest year that has invoices."""
    profile = {**DEFAULT_PROFILE, **(profile or {})}
    start, this_month = profile["year_start_month"], today.isoformat()[:7]
    counted = [j for j in judged if j.reason is None]
    flows: dict[str, dict[str, Decimal]] = {name: defaultdict(lambda: ZERO) for name in ("sale", "purchase", "expense")}
    for j in counted:
        flows[j.entry.section][j.entry.date[:7]] += j.net
    for _, e in expenses:
        flows["expense"][e["date"][:7]] += Decimal(e["amount"])
    with_invoices = {_year_of(j.entry.date, start) for j in counted}
    if year is None:
        year = max(with_invoices, default=_year_of(this_month, start))
    closing, sold, stocks, unclear = _unsold(counted, catalogue)
    moved = [month for month, _ in closing]

    def stock_after(month: str) -> Decimal:
        at = bisect_right(moved, month)
        return closing[at - 1][1] if at else ZERO

    def statement(months: list[str]) -> dict:
        sales, purchases, spent = (sum((flows[f].get(m, ZERO) for m in months), ZERO) for f in ("sale", "purchase", "expense"))
        stock = stock_after(months[-1]) - stock_after(_back(months[0], 1))
        return {"sales": _money(sales), "purchases": _money(purchases), "stock": _money(stock), "expenses": _money(spent),
                "profit": _money(sales - purchases + stock - spent)}

    months = _months(year, start)
    years = with_invoices | {_year_of(e["date"], start) for _, e in expenses} | {year}
    by_category: dict[str, Decimal] = defaultdict(lambda: ZERO)
    for _, e in expenses:
        if _year_of(e["date"], start) == year:
            by_category[e["category"]] += Decimal(e["amount"])

    sales: dict[int, dict[str, Decimal]] = defaultdict(lambda: defaultdict(lambda: ZERO))
    never_sold: dict[int, Decimal] = defaultdict(lambda: ZERO)
    named: dict[int, Product] = {}
    for j in counted:
        sign, month = -1 if j.entry.kind == "credit_note" else 1, j.entry.date[:7]
        if month not in months:
            continue
        for name, *_, net in j.entry.items:
            product = catalogue.of(name)
            named[id(product)] = product
            if j.entry.section == "sale":
                sales[id(product)][month] += sign * Decimal(net)
            elif id(product) not in sold:
                never_sold[id(product)] += sign * Decimal(net)
    products = [{"name": named[p].name, "sales": _money(sum(row.values(), ZERO)), "months": [_money(row.get(m, ZERO)) for m in months]}
                for p, row in sales.items()]
    return {
        "year": year, "label": _label(year, start), "currency": profile["currency"], "business": profile["name"],
        "months": [{"month": m, "state": "past" if m < this_month else "current" if m == this_month else "future", **statement([m])} for m in months],
        "totals": statement(months),
        "years": [{"year": y, "label": _label(y, start), **statement(_months(y, start))} for y in sorted(years, reverse=True)],
        "latest_month": max((m for m in months if m < this_month and m in flows["sale"]), default=None),  # the newest complete one
        "expense_categories": [{"category": k, "amount": _money(v)} for k, v in sorted(by_category.items(), key=lambda kv: -kv[1])],
        "products": sorted(products, key=lambda p: -Decimal(p["sales"])),
        "never_sold": [{"name": named[p].name, "value": _money(v)} for p, v in sorted(never_sold.items(), key=lambda kv: -kv[1]) if v > 0],
        "short": sorted(named[p].name for p, s in stocks.items() if s.short and p in named),
        "unclear": sorted(named[p].name for p in unclear if p in named),
    }
