"""The business side: what a report needs from each document, and the reports themselves. Pure functions, no AI.

`facts` is taken from a document's result at every write and stored encrypted next to it, so a report reads a few
hundred bytes per document instead of its whole result.
"""

from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from app.currency import MIXED
from app.history import normalise_name
from app.money import parse_amount
from app.rules import parse_date


@dataclass(frozen=True)
class Entry:
    """One stored document as the business part sees it. A value VERIX did not accept is None."""

    id: str
    filename: str
    created_at: str
    processing: str
    section: str | None = None  # "sale" | "purchase"; None = the person has not said
    kind: str = "invoice"
    currency: str | None = None
    content_hash: str | None = None
    number: str | None = None
    date: str | None = None  # ISO
    seller: str | None = None
    seller_gstin: str | None = None
    buyer: str | None = None
    tax: str | None = None  # plain decimal text; "0" = the page prints no tax
    total: str | None = None
    items: tuple[tuple[str, str | None, str | None, str], ...] = ()  # (name, quantity, unit, value before tax)


def facts(result: dict) -> dict:
    """The Entry fields of a stored result (a DocumentResult as plain data)."""
    fields = {f["field"]: f.get("final_value") for f in result.get("fields") or []}

    def amount(name: str) -> str | None:
        value = parse_amount(fields.get(name) or "")
        return None if value is None else str(value)

    day = parse_date(fields.get("date"))
    return {
        **{name: result.get(name) for name in ("section", "currency", "content_hash")},
        "kind": result.get("kind") or "invoice",
        "number": fields.get("invoice_number"),
        "date": day.isoformat() if day else None,
        "seller": fields.get("vendor_name"),
        "seller_gstin": fields.get("gstin"),
        "buyer": fields.get("customer_name"),
        "tax": amount("tax") if "tax" in fields or not fields else "0",
        "total": amount("total"),
        "items": [(i["name"], i.get("quantity"), i.get("unit"), i["net"]) for i in result.get("items") or []],
    }


# --- which documents count -------------------------------------------------------------------------------------------

DEFAULT_PROFILE = {"name": None, "gstin": None, "currency": "INR", "year_start_month": 4}
SIDES = {"sale": "sales", "purchase": "purchases"}


@dataclass(frozen=True)
class Judged:
    entry: Entry
    reason: str | None = None  # why no figure includes it; None = counted
    warning: str | None = None  # counted, but worth a look
    duplicate_of: str | None = None
    net: Decimal = Decimal(0)  # before tax; both are negative for a credit note
    tax: Decimal = Decimal(0)


def _reason(entry: Entry, currency: str) -> str | None:
    if entry.processing in ("queued", "running"):
        return "Still being read"
    if entry.processing == "failed":
        return "The document could not be read"
    if entry.section is None:
        return "Not sorted into sales or purchases"
    if entry.kind == "debit_note":
        return "A debit note can raise or lower an amount, so it is not counted"
    if entry.kind == "proforma":
        return "A proforma invoice or quotation is not a sale or purchase yet"
    if entry.date is None:
        return "The invoice date could not be read"
    if entry.total is None:
        return "The total could not be read"
    if entry.currency == MIXED:
        return "The page shows more than one currency"
    if entry.currency not in (None, currency):
        return f"The amounts are in {entry.currency} and this report is in {currency}"
    if entry.tax is None:
        return "The tax could not be read, so the amount before tax is not known"
    if Decimal(entry.tax) > Decimal(entry.total):
        return "The tax read is larger than the total"
    return None


def _code(number: str | None) -> str:
    return "".join(c for c in number or "" if c.isalnum()).upper()


def _same_seller(a: Entry, b: Entry) -> bool:
    """Not shown to be two different sellers: a detail that is missing on one side settles nothing."""
    if a.seller_gstin and b.seller_gstin:
        return a.seller_gstin == b.seller_gstin
    if a.seller and b.seller:
        return normalise_name(a.seller) == normalise_name(b.seller)
    return True


def _section_warning(entry: Entry, profile: dict) -> str | None:
    def mine(name: str | None, gstin: str | None = None) -> bool:
        if gstin and profile["gstin"]:
            return gstin == profile["gstin"]
        return bool(name and profile["name"]) and normalise_name(name) == normalise_name(profile["name"])

    if not profile["name"]:
        return None
    seller_is_me = mine(entry.seller, entry.seller_gstin)
    if entry.section == "purchase":
        return "The seller on this invoice is you. Is it a sale?" if seller_is_me else None
    if seller_is_me or not (entry.seller or entry.seller_gstin):
        return None
    if mine(entry.buyer):
        return "The buyer on this invoice is you. Is it a purchase?"
    return f"The seller on this invoice is {entry.seller or entry.seller_gstin}, not you"


def judge(entries: list[Entry], profile: dict | None) -> list[Judged]:
    """Each document (oldest first) with the reason it is left out, if any. Of two copies of an invoice the first one
    that can be counted counts, so a better scan replaces an unreadable one."""
    profile = {**DEFAULT_PROFILE, **(profile or {})}
    out: list[Judged] = []
    by_file: dict[str, Entry] = {}
    by_number: dict[tuple, list[Entry]] = {}
    for entry in entries:
        reason = _reason(entry, profile["currency"])
        if reason:
            out.append(Judged(entry, reason))
            continue
        same_number = [
            e for e in by_number.get((entry.section, entry.kind, _code(entry.number)), [])
            if entry.section == "sale" or _same_seller(e, entry)
        ] if _code(entry.number) else []
        original = by_file.get(entry.content_hash or "") or next(
            (e for e in same_number if e.date == entry.date and Decimal(e.total) == Decimal(entry.total)), None
        )
        if original:
            out.append(Judged(entry, f"The same invoice as {original.filename}", duplicate_of=original.id))
            continue
        warning = _section_warning(entry, profile)
        if warning is None and (other := next((e for e in same_number if Decimal(e.total) != Decimal(entry.total)), None)):
            warning = f"{other.filename} has the same invoice number but a different amount"
        if entry.content_hash:
            by_file[entry.content_hash] = entry
        by_number.setdefault((entry.section, entry.kind, _code(entry.number)), []).append(entry)
        sign = -1 if entry.kind == "credit_note" else 1
        tax = Decimal(entry.tax)
        out.append(Judged(entry, warning=warning, net=sign * (Decimal(entry.total) - tax), tax=sign * tax))
    return out


def as_rows(judged: list[Judged]) -> list[dict]:
    """The list of invoices for the page: what was read, the section, and what the report makes of it."""
    return [
        {
            **{k: getattr(j.entry, k) for k in ("id", "filename", "created_at", "processing", "section", "kind", "currency",
                                                "number", "date", "total")},
            "party": j.entry.buyer if j.entry.section == "sale" else j.entry.seller,
            "net": _money(j.net) if j.reason is None else None,
            "reason": j.reason, "warning": j.warning, "duplicate_of": j.duplicate_of,
        }
        for j in judged
    ]


# --- the report ------------------------------------------------------------------------------------------------------

def _year_of(day: str, start_month: int) -> int:
    """The financial year an ISO date or month falls in, named by the calendar year it starts in."""
    year, month = int(day[:4]), int(day[5:7])
    return year if month >= start_month else year - 1


def _label(year: int, start_month: int) -> str:
    return str(year) if start_month == 1 else f"{year}-{(year + 1) % 100:02}"


def _months(year: int, start_month: int) -> list[str]:
    return [f"{year + (start_month - 1 + i) // 12}-{(start_month - 1 + i) % 12 + 1:02}" for i in range(12)]


def _money(value: Decimal) -> str:
    return str(value.quantize(Decimal("0.01")))


def _figures(items: list[Judged]) -> dict:
    net, tax = sum((j.net for j in items), Decimal(0)), sum((j.tax for j in items), Decimal(0))
    return {
        "net": _money(net), "tax": _money(tax), "total": _money(net + tax), "count": len(items),
        "ids": [j.entry.id for j in items],
    }


def _change_of(new: Decimal | None, old: Decimal | None) -> str | None:
    """The change in percent, one decimal. None when either is unknown or the earlier one is zero."""
    if new is None or not old:
        return None
    return str(((new - old) / abs(old) * 100).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP))


def _change(now: list[Judged], before: list[Judged]) -> str | None:
    """None when either month has no invoices or the earlier one nets to zero."""
    if not now or not before:
        return None
    return _change_of(sum((j.net for j in now), Decimal(0)), sum((j.net for j in before), Decimal(0)))


def _back(month: str, months: int) -> str:
    index = int(month[:4]) * 12 + int(month[5:7]) - 1 - months
    return f"{index // 12}-{index % 12 + 1:02}"


def invoices_of(judged: list[Judged], profile: dict | None, year: int) -> list[Judged]:
    """The documents a year's report speaks about: dated in it, or with no date anyone could read."""
    start = (profile or DEFAULT_PROFILE)["year_start_month"]
    return [j for j in judged if j.entry.date is None or _year_of(j.entry.date, start) == year]


def build_report(entries: list[Entry], profile: dict | None, year: int | None, today: date) -> dict:
    """The figures of one financial year, month by month, before tax, with the invoices behind each and every document
    that was left out. `year` is the calendar year it starts in; None = the newest year that has invoices."""
    profile = {**DEFAULT_PROFILE, **(profile or {})}
    start = profile["year_start_month"]
    judged = judge(entries, profile)
    counted = [j for j in judged if j.reason is None]
    cells: dict[tuple[str, str], list[Judged]] = {}
    for j in counted:
        cells.setdefault((SIDES[j.entry.section], j.entry.date[:7]), []).append(j)
    this_month = today.isoformat()[:7]
    this_year = _year_of(this_month, start)
    with_data = {_year_of(j.entry.date, start) for j in counted}
    if year is None:
        year = max(with_data, default=this_year)

    def side(name: str, months: list[str]) -> list[Judged]:
        return [j for m in months for j in cells.get((name, m), [])]

    def summary(of: int) -> dict:
        months = _months(of, start)
        sales, purchases = _figures(side("sales", months)), _figures(side("purchases", months))
        return {
            "label": _label(of, start), "sales": sales, "purchases": purchases,
            "difference": _money(Decimal(sales["net"]) - Decimal(purchases["net"])),
            "tax_difference": _money(Decimal(sales["tax"]) - Decimal(purchases["tax"])),
        }

    rows = []
    for month in _months(year, start):
        state = "past" if month < this_month else "current" if month == this_month else "future"
        row: dict = {"month": month, "state": state}
        for name in SIDES.values():
            items = cells.get((name, month), [])
            compare = items if state == "past" else []  # a month still running always looks like a fall
            row[name] = {**_figures(items), "change": {
                "previous_month": _change(compare, cells.get((name, _back(month, 1)), [])),
                "last_year": _change(compare, cells.get((name, _back(month, 12)), [])),
            }}
        row["difference"] = _money(Decimal(row["sales"]["net"]) - Decimal(row["purchases"]["net"]))
        rows.append(row)

    listed = invoices_of(judged, profile, year)
    totals = summary(year)
    return {
        "business": profile["name"], "currency": profile["currency"], "year": year, "label": totals["label"],
        "years": sorted(with_data | {year, this_year}, reverse=True), "months": rows, "totals": totals,
        "previous_year": summary(year - 1),
        "left_out": [
            {"id": j.entry.id, "filename": j.entry.filename, "section": j.entry.section, "reason": j.reason}
            for j in listed if j.reason
        ],
        "warnings": [
            {"id": j.entry.id, "filename": j.entry.filename, "section": j.entry.section, "warning": j.warning}
            for j in listed if j.warning
        ],
    }
