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
    if profit["gross_profit"] is not None:
        known, gross = Decimal(profit["known_sales"]), Decimal(profit["gross_profit"])
        if known > 0:
            share = (gross / known * 100).quantize(Decimal("0.1"))
            part = "" if not profit["unknown"] else f" This covers {money(known, currency)} of {money(profit['sales'], currency)} sales; the cost of the rest is not known."
            say("down" if gross < 0 else "note", f"Gross {'loss' if gross < 0 else 'profit'} in {report['label']} is {money(abs(gross), currency)}, {share.normalize():f}% of those sales.{part}")
    best = next((p for p in profit["products"] if Decimal(p["sales"]) > 0), None)
    if best:
        say("note", f"The best-selling product of {report['label']} is {best['name']}: {money(best['sales'], currency)}.")
    if report["left_out"]:
        n = len(report["left_out"])
        say("note", f"{n} {'document is' if n == 1 else 'documents are'} not counted, so the real figures may differ.")
    return out


def _causes(profit: dict, month: str, earlier: str, down: bool, currency: str) -> list[dict]:
    """The department and the product that moved most between two months of one financial year."""
    out = []
    if month not in profit["months"] or earlier not in profit["months"]:
        return out
    now, before = profit["months"].index(month), profit["months"].index(earlier)
    for rows, what in ((profit["departments"], "department"), (profit["products"], "product")):
        named = [r for r in rows if r.get("key") or r["name"] not in ("Invoices without an item list", "No department", "Delivery and other charges")]
        moved = _moved({r["name"]: Decimal(r["months"][now]) for r in named}, {r["name"]: Decimal(r["months"][before]) for r in named}, down)
        if moved:
            row = next(r for r in named if r["name"] == moved[0])
            out.append({"tone": "down" if down else "up", "text": (
                f"The {what} that {'fell' if down else 'rose'} most is {moved[0]}: from {money(row['months'][before], currency)}"
                f" to {money(row['months'][now], currency)}.")})
    return out
