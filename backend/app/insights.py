"""What changed and what caused it, in sentences made by code from the report's own figures. No AI."""

from collections import defaultdict
from decimal import Decimal

from app.business import Judged, _back, _change_of

MONTHS = "January February March April May June July August September October November December".split()
ZERO = Decimal(0)


def month_name(iso: str) -> str:
    return f"{MONTHS[int(iso[5:7]) - 1]} {iso[:4]}"


def money(value: Decimal | str, currency: str) -> str:
    """₹1,59,000 for rupees (Indian grouping), 1,590.50 USD for others."""
    value = Decimal(value)
    whole, _, cents = f"{abs(value):.2f}".partition(".")
    if currency == "INR":
        head, tail = whole[:-3], whole[-3:]
        while len(head) > 2:
            head, tail = head[:-2], f"{head[-2:]},{tail}"
        whole = f"{head},{tail}" if head else tail
    else:
        whole = f"{int(whole):,}"
    text = whole if cents == "00" else f"{whole}.{cents}"
    return ("-" if value < 0 else "") + (f"₹{text}" if currency == "INR" else f"{text} {currency}")


def _moved(now: dict[str, Decimal], before: dict[str, Decimal], down: bool) -> tuple[str, Decimal] | None:
    """The name whose sales moved most in the direction of the total."""
    moves = {k: now.get(k, ZERO) - before.get(k, ZERO) for k in now.keys() | before.keys()}
    best = min(moves.items(), key=lambda kv: (kv[1] if down else -kv[1], kv[0]), default=None)
    return best if best and (best[1] < 0) == down and best[1] != 0 else None


def explain(judged: list[Judged], report: dict, profit: dict) -> list[dict]:
    """Sentences for the newest complete month and the year, each {"tone": "up" | "down" | "note", "text"}."""
    currency, out = report["currency"], []

    def say(tone: str, text: str) -> None:
        out.append({"tone": tone, "text": text})

    sales: dict[str, dict[str, Decimal]] = defaultdict(lambda: defaultdict(lambda: ZERO))
    customers: dict[str, dict[str, Decimal]] = defaultdict(lambda: defaultdict(lambda: ZERO))
    for j in judged:
        if j.reason is None and j.entry.section == "sale":
            month = j.entry.date[:7]
            sales[month]["all"] += j.net
            if j.entry.buyer:
                customers[month][j.entry.buyer] += j.net
    past = [m["month"] for m in report["months"] if m["state"] == "past" and m["sales"]["count"]]
    if past:
        month = past[-1]
        total = sales[month]["all"]
        for back, what in ((1, "the month before"), (12, "the same month last year")):
            earlier = _back(month, back)
            if earlier not in sales:
                continue
            old = sales[earlier]["all"]
            change = _change_of(total, old)
            if change is None:
                continue
            down = total < old
            verb = "the same as" if total == old else f"{'down' if down else 'up'} {abs(Decimal(change)).normalize():f}% on"
            say("note" if total == old else "down" if down else "up",
                f"Sales in {month_name(month)} were {money(total, currency)}, {verb} {what} ({money(old, currency)} in {month_name(earlier)}).")
            if back == 1 and total != old:
                out += _causes(profit, month, earlier, down, currency)
                who = _moved(customers[month], customers[earlier], down)
                if who:
                    say("down" if down else "up", f"The customer who changed most is {who[0]}: {money(abs(who[1]), currency)} {'less' if down else 'more'} than the month before.")
        if len(past) == 1 and not out:
            say("note", f"Sales in {month_name(month)} were {money(total, currency)}. There is no earlier month to compare with yet.")
    if profit["latest_month"]:
        made = Decimal(next(m["profit"] for m in profit["months"] if m["month"] == profit["latest_month"]))
        say("down" if made < 0 else "up", f"{month_name(profit['latest_month'])} made {'a loss' if made < 0 else 'a profit'} of {money(abs(made), currency)}.")
    year = {k: Decimal(v) for k, v in profit["totals"].items()}
    if year["sales"] or year["purchases"] or year["expenses"]:
        parts = [f"sales {money(year['sales'], currency)}", f"less purchases {money(year['purchases'], currency)}"]
        if year["stock"]:
            parts.append(f"plus {money(year['stock'], currency)} of stock not sold yet" if year["stock"] > 0 else f"less {money(-year['stock'], currency)} of older stock that was sold")
        if year["expenses"]:
            parts.append(f"less expenses {money(year['expenses'], currency)}")
        say("down" if year["profit"] < 0 else "up", f"{'Loss' if year['profit'] < 0 else 'Profit'} in {report['label']} is {money(abs(year['profit']), currency)}: {', '.join(parts)}.")
    best = next((p for p in profit["products"] if Decimal(p["sales"]) > 0), None)
    if best:
        say("note", f"The best-selling product of {report['label']} is {best['name']}: {money(best['sales'], currency)}.")
    if report["left_out"]:
        n = len(report["left_out"])
        say("note", f"{n} {'document is' if n == 1 else 'documents are'} not counted, so the real figures may differ.")
    return out


def _causes(profit: dict, month: str, earlier: str, down: bool, currency: str) -> list[dict]:
    """The product that moved most between two months of one financial year."""
    months, rows = [m["month"] for m in profit["months"]], profit["products"]
    if month not in months or earlier not in months:
        return []
    now, before = months.index(month), months.index(earlier)
    moved = _moved({r["name"]: Decimal(r["months"][now]) for r in rows}, {r["name"]: Decimal(r["months"][before]) for r in rows}, down)
    if not moved:
        return []
    row = next(r for r in rows if r["name"] == moved[0])
    return [{"tone": "down" if down else "up", "text": (
        f"The product that {'fell' if down else 'rose'} most is {moved[0]}: from {money(row['months'][before], currency)}"
        f" to {money(row['months'][now], currency)}.")}]
