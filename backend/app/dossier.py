"""Everything the assistant may read, as text: the reports, every document, customers, suppliers, expenses, recovery results.

The owner decided on 2026-12-25 that the assistant has full access to the files and reports of the person who asks (before,
it saw totals only). Only text goes to the model, never a page image, and only from the asker's own workspace.
"""

import re
from collections import defaultdict
from collections.abc import Iterable
from decimal import Decimal

from app.business import Entry, Judged, _code, _label, _year_of
from app.history import normalise_name
from app.insights import MONTHS, month_name
from app.schema import DocumentResult

MAX_LIST = 60_000  # characters of the document list; totals always cover every document
MAX_DETAILS = 5
MAX_NAMES = 80  # customers, suppliers, products per year
_TOKEN = re.compile(r"[A-Za-z0-9][A-Za-z0-9/_.-]*")


def day_name(iso: str) -> str:
    return f"{int(iso[8:10])} {month_name(iso)}"


def party_of(entry: Entry) -> str | None:
    return entry.buyer if entry.section == "sale" else entry.seller


def named_in(text: str, judged: list[Judged]) -> list[Judged]:
    """The documents a text names by invoice number or file name, in the order of `judged`."""
    codes = {_code(t) for t in _TOKEN.findall(text)}

    def is_named(code: str) -> bool:  # "A1" is a number someone means; "7" alone is not
        return code in codes and (len(code) >= 3 or (len(code) == 2 and code[0].isalpha() and code[1].isdigit()))

    low = text.lower()
    return [j for j in judged
            if is_named(_code(j.entry.number))
            or re.search(rf"(?<![\w.-]){re.escape(j.entry.filename.lower())}(?!\w)", low)]


def about(question: str, judged: list[Judged]) -> list[str]:
    """Ids of the documents to show in full: the named ones, then the newest of a customer or supplier that is named."""
    words = {w.lower() for w in re.findall(r"[^\W\d_]{4,}", question)}
    ids = [j.entry.id for j in named_in(question, judged)]
    for j in reversed(judged):
        first = next(iter(re.findall(r"[^\W\d_]{4,}", (party_of(j.entry) or "").lower())), None)
        if first in words:
            ids.append(j.entry.id)
    return list(dict.fromkeys(ids))[:MAX_DETAILS]


def months_asked(question: str) -> list[int]:
    """Calendar months (1 to 12) a question names."""
    low = question.lower()
    return [n for n, m in enumerate(MONTHS, 1) if re.search(rf"\b({m.lower()}|{m[:3].lower()})\b", low)]


def year_asked(question: str, years: list[int], start: int) -> int | None:
    """The financial year (named by the year it starts in) a question speaks about, when there are figures for it."""
    found = re.search(r"\b((?:19|20)\d\d)\b", question)
    if not found:
        return None
    months = months_asked(question)
    year = _year_of(f"{found.group(1)}-{months[0]:02}", start) if months else int(found.group(1))
    return year if year in years else None


def parties(judged: list[Judged], section: str, start: int) -> dict[int, list[dict]]:
    """{financial year: customers or suppliers, largest first, each {"name", "count", "net", "by_month"}} of counted invoices."""
    out: dict[int, dict[str, dict]] = defaultdict(dict)
    for j in judged:
        name = party_of(j.entry)
        if j.reason is None and j.entry.section == section and name:
            row = out[_year_of(j.entry.date, start)].setdefault(
                normalise_name(name), {"name": name, "count": 0, "net": Decimal(0), "by_month": defaultdict(Decimal)})
            row["count"] += 1
            row["net"] += j.net
            row["by_month"][j.entry.date[:7]] += j.net
    return {year: sorted(rows.values(), key=lambda r: -r["net"]) for year, rows in sorted(out.items(), reverse=True)}


def _line(j: Judged, counts: dict[str, tuple[int, int]]) -> str:
    e = j.entry
    side = {"sale": "sale to", "purchase": "purchase from"}.get(e.section or "", "not sorted,")
    parts = [f"{e.filename}: {e.kind.replace('_', ' ')} {e.number or '(number not read)'}", f"{side} {party_of(e) or 'unknown'}",
             day_name(e.date) if e.date else "date not read"]
    if j.reason is None:
        parts.append(f"before tax {j.net:.2f}, tax {j.tax:.2f}")
    if e.total is not None:
        parts.append(f"total {e.total}{f' {e.currency}' if e.currency else ''}")
    if e.items:
        parts.append("items: " + "; ".join(" ".join(filter(None, (n, q and f"x {q}", q and u, f"= {net}"))) for n, q, u, net in e.items))
    if j.reason:
        parts.append(f"NOT COUNTED: {j.reason}")
    if j.warning:
        parts.append(f"worth a look: {j.warning}")
    recovered, lost = counts.get(e.id, (0, 0))
    if recovered:
        parts.append(f"{recovered} values recovered by VERIX")
    if lost:
        parts.append(f"{lost} values could not be recovered")
    return ", ".join(parts)


def _detail(doc: DocumentResult) -> list[str]:
    lines = [f"Everything VERIX read on {doc.filename}:"]
    for f in doc.fields:
        how = f.status.value.replace("_", " ") + (f" by {f.method}" if f.method else "")
        level = f", confidence {f.confidence.level}" if f.confidence else ""
        value = f.final_value if f.final_value is not None else f"no value ({f.reason or 'not readable'})"
        first = f", first read as {f.original_value}" if f.original_value and f.original_value != f.final_value else ""
        lines.append(f"{doc.filename} {f.field.replace('_', ' ')}: {value} [{how}{level}{first}]")
    lines += [f"{doc.filename} item {i.name}: quantity {i.quantity or 'not known'} {i.unit or ''}, rate {i.rate or 'not known'}, value before tax {i.net}"
              for i in doc.items]
    if doc.items_note:
        lines.append(f"{doc.filename} items: {doc.items_note}")
    lines += [f"{doc.filename} failed check: {v.label}. {v.reason}" for v in doc.validations if v.status == "failed"]
    lines += [f"{doc.filename} note: {w}" for w in doc.warnings]
    return lines


def write(
    judged: list[Judged], profile: dict, profit: dict, product_rows: list[dict], expenses: Iterable[dict], stats: dict,
    counts: dict[str, tuple[int, int]], details: list[DocumentResult], first: Iterable[str] = (),
) -> tuple[str, set[str]]:
    """(the text beside `assistant.figures`, the names an amount can belong to). `first`: ids to list before the others."""
    start = profile["year_start_month"]
    lines = [f"The business is {profile['name'] or 'not named yet'}" + (f", GSTIN {profile['gstin']}." if profile["gstin"] else ".")]
    lines.append(f"The library holds {len(judged)} documents; {sum(j.reason is None for j in judged)} are counted in the reports. "
                 f"Values: {stats['verified']} verified, {stats['healed']} healed, {stats['filled']} worked out, {stats['not_recoverable']} not recoverable.")
    names: set[str] = set()
    for section, what in (("sale", "Customer"), ("purchase", "Supplier")):
        for year, rows in parties(judged, section, start).items():
            lines.append(f"{what}s in {_label(year, start)}, the largest first ({len(rows)} in all):")
            for r in rows[:MAX_NAMES]:
                names.add(r["name"])
                by_month = "; ".join(f"{month_name(m)} {v:.2f}" for m, v in sorted(r["by_month"].items()))
                lines.append(f"{what} {r['name']}: {r['count']} invoices, {r['net']:.2f} before tax ({by_month})")
    for p in product_rows[:MAX_NAMES]:
        lines.append(f"Product {p['name']}, all years: sold {p['sold']}, bought {p['bought']}")
    lines += [f"{g['name']} was bought for {g['value']} and never sold under that name: counted as a cost" for g in profit["never_sold"][:MAX_NAMES]]
    lines += [f"More of {n} was sold than the invoices show was bought" for n in profit["short"]]
    lines += [f"How much of {n} is left cannot be worked out, so it is not counted as stock" for n in profit["unclear"]]
    lines += [f"Expense on {day_name(e['date'])}: {e['category']} {e['amount']}{' (' + e['note'] + ')' if e.get('note') else ''}" for e in expenses]

    wanted = {i: n for n, i in enumerate(first)}
    order = sorted(judged, key=lambda j: j.entry.date or j.entry.created_at, reverse=True)
    order.sort(key=lambda j: wanted.get(j.entry.id, len(wanted)))
    listed, size = [], 0
    for j in order:
        text = _line(j, counts)
        size += len(text) + 1
        if size > MAX_LIST:
            break
        listed.append(text)
    left = len(order) - len(listed)
    lines.append("Every document, the newest first:" if not left else f"{len(listed)} of {len(order)} documents (the other {left} are only in the totals):")
    lines += listed
    for doc in details:
        lines += _detail(doc)
    names |= {n for j in judged for n in (party_of(j.entry), j.entry.number, j.entry.filename) if n and len(n) >= 3}
    names |= {p["name"] for p in product_rows}
    return "\n".join(lines), names
