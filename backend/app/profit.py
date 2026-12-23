"""Departments, products and profit of a financial year. Pure, `Decimal` only.

Gross profit = what the sold goods were sold for, less what THOSE goods had cost (never less all purchases: unsold stock
is not a loss). The cost of a unit is the moving average of what the stock in hand had cost on the day of the sale. A
sale whose cost is not known is never counted as free: it is left out of the profit and listed with the reason, and the
net profit is given only when no sale is left out.
"""

from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from app.business import DEFAULT_PROFILE, Judged, _back, _change_of, _label, _money, _months, _year_of
from app.products import Catalogue, Product, key

NO_DEPARTMENT = "No department"
DELIVERY = "Delivery and other charges"
NO_LIST = "Invoices without an item list"
ZERO = Decimal(0)


@dataclass
class _Stock:
    quantity: Decimal = ZERO
    value: Decimal = ZERO
    unit: str | None = None
    average: Decimal | None = None  # of the last stock, kept when it runs out (for goods that come back)


@dataclass
class _Line:
    product: Product | None  # None = delivery charge or an invoice with no item list
    group: str
    month: str
    net: Decimal
    cost: Decimal | None  # of the part whose cost is known
    known: Decimal  # the part of `net` that `cost` belongs to
    why: str | None = None  # why the rest is not known


def _lines(judged: list[Judged], catalogue: Catalogue) -> tuple[list[_Line], list[tuple[str, Decimal]]]:
    """Every sold line with its cost, and the purchases for own use as (day, value)."""
    stocks: dict[int, _Stock] = defaultdict(_Stock)
    sold: list[_Line] = []
    own: list[tuple[str, Decimal]] = []
    counted = [j for j in judged if j.reason is None]
    # purchases of a day come before its sales: goods bought in the morning can be sold in the afternoon
    for j in sorted(counted, key=lambda j: (j.entry.date, j.entry.section == "sale")):
        entry, sign = j.entry, -1 if j.entry.kind == "credit_note" else 1
        month, rest = entry.date[:7], j.net
        for name, quantity_text, unit, net_text in entry.items:
            product, net = catalogue.of(name), sign * Decimal(net_text)
            quantity = sign * Decimal(quantity_text) if quantity_text else None
            rest -= net
            stock = stocks[id(product)]
            if entry.section == "purchase":
                if product.use == "own_use":
                    own.append((entry.date, net))
                elif quantity is not None:
                    _receive(stock, quantity, unit, net)
                continue
            line = _Line(product, product.department or NO_DEPARTMENT, month, net, None, ZERO)
            if product.use == "service":
                line.cost, line.known = ZERO, net
            else:
                _sell(line, stock, quantity, unit)
            sold.append(line)
        if entry.section == "sale" and rest:
            if entry.items:
                sold.append(_Line(None, DELIVERY, month, rest, ZERO, rest))
            else:
                sold.append(_Line(None, NO_LIST, month, rest, None, ZERO, "It has no item list"))
    return sold, own


def _receive(stock: _Stock, quantity: Decimal, unit: str | None, net: Decimal) -> None:
    if stock.quantity <= 0:
        stock.unit = unit or stock.unit
    stock.quantity, stock.value = max(stock.quantity + quantity, ZERO), max(stock.value + net, ZERO)
    if stock.quantity > 0:
        stock.average = stock.value / stock.quantity


def _sell(line: _Line, stock: _Stock, quantity: Decimal | None, unit: str | None) -> None:
    if quantity is None:
        line.why = "The quantity sold is not known"
    elif stock.average is None:
        line.why = "No purchase of it was found before the sale"
    elif unit and stock.unit and unit.rstrip("s") != stock.unit.rstrip("s"):
        line.why = f"It is bought in {stock.unit} and sold in {unit}"
    elif quantity < 0:  # goods that came back
        line.cost, line.known = quantity * stock.average, line.net
        stock.quantity, stock.value = stock.quantity - quantity, stock.value - quantity * stock.average
    else:
        covered = min(quantity, stock.quantity)
        line.known = line.net * covered / quantity
        line.cost = covered * stock.average
        stock.quantity, stock.value = stock.quantity - covered, stock.value - covered * stock.average
        if covered < quantity:
            line.why = "More was sold than was bought"


def _table(lines: list[_Line], months: list[str], label: str, latest: str | None) -> dict:
    by_month = {m: sum((x.net for x in lines if x.month == m), ZERO) for m in {x.month for x in lines}}
    now = [x for x in lines if x.month in months]
    known, cost = sum((x.known for x in now), ZERO), sum((x.cost for x in now if x.cost is not None), ZERO)
    known_any = any(x.cost is not None for x in now)
    return {
        "name": label, "sales": _money(sum((x.net for x in now), ZERO)),
        "months": [_money(by_month.get(m, ZERO)) for m in months],
        "cost": _money(cost) if known_any else None, "profit": _money(known - cost) if known_any else None,
        "profit_on": _money(known),  # the sales the profit belongs to
        "change": {
            # `latest` is a month with sales, so a group with none in it really sold nothing: that is a fall to zero
            "previous_month": _change_of(by_month.get(latest, ZERO), by_month.get(_back(latest, 1))) if latest else None,
            "last_year": _change_of(by_month.get(latest, ZERO), by_month.get(_back(latest, 12))) if latest else None,
        },
    }


def build(
    judged: list[Judged], catalogue: Catalogue, expenses: list[tuple[str, dict]], profile: dict | None, year: int | None,
    today: date,
) -> dict:
    profile = {**DEFAULT_PROFILE, **(profile or {})}
    start = profile["year_start_month"]
    lines, own = _lines(judged, catalogue)
    dates = [x.month for x in lines]
    if year is None:
        counted = [j.entry.date for j in judged if j.reason is None]
        year = max((_year_of(d, start) for d in counted), default=_year_of(today.isoformat(), start))
    months = _months(year, start)
    this_month = today.isoformat()[:7]
    latest = max((m for m in dates if m in months and m < this_month), default=None)  # the newest complete month
    now = [x for x in lines if x.month in months]

    groups: dict[str, list[_Line]] = defaultdict(list)
    each: dict[int, list[_Line]] = defaultdict(list)
    for x in lines:
        groups[x.group].append(x)
        if x.product:
            each[id(x.product)].append(x)
    order = {DELIVERY: 2, NO_LIST: 3, NO_DEPARTMENT: 1}
    departments = [_table(v, months, k, latest) for k, v in groups.items() if any(x.month in months for x in v)]
    departments.sort(key=lambda d: (order.get(d["name"], 0), -Decimal(d["sales"])))
    products = [
        {**_table(v, months, v[0].product.name, latest), "key": key(v[0].product.name), "department": v[0].product.department}
        for v in each.values() if any(x.month in months for x in v)
    ]
    products.sort(key=lambda p: -Decimal(p["sales"]))

    missing: dict[tuple[str, str], Decimal] = defaultdict(lambda: ZERO)
    for x in now:
        if x.why:
            missing[(x.product.name if x.product else x.group, x.why)] += x.net - x.known
    spent = [{"id": i, **d} for i, d in expenses if _year_of(d["date"], start) == year]
    by_category: dict[str, Decimal] = defaultdict(lambda: ZERO)
    for e in spent:
        by_category[e["category"]] += Decimal(e["amount"])
    own_use = sum((v for d, v in own if _year_of(d, start) == year), ZERO)
    if own_use:
        by_category["Bought for own use"] += own_use
    total_spent = sum(by_category.values(), ZERO)
    sales, known = sum((x.net for x in now), ZERO), sum((x.known for x in now), ZERO)
    cost = sum((x.cost for x in now if x.cost is not None), ZERO)
    any_known = any(x.cost is not None for x in now)
    return {
        "year": year, "label": _label(year, start), "currency": profile["currency"], "months": months, "latest_month": latest,
        "sales": _money(sales), "known_sales": _money(known), "cost": _money(cost) if any_known else None,
        "gross_profit": _money(known - cost) if any_known else None,
        "expenses": _money(total_spent),
        "expense_categories": [{"category": k, "amount": _money(v)} for k, v in sorted(by_category.items(), key=lambda kv: -kv[1])],
        "net_profit": _money(known - cost - total_spent) if any_known and not missing else None,
        "departments": departments, "products": products,
        "unknown": [
            {"name": n, "reason": why, "sales": _money(v)} for (n, why), v in sorted(missing.items(), key=lambda kv: -abs(kv[1]))
        ],
    }
