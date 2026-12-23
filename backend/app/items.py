"""The lines of an invoice's item table: product, quantity, rate, amount.

`read_table` finds the rows under a header line in one read of a page. `settle` keeps a list ONLY when its amounts add
up to an amount of the invoice that VERIX has already accepted; a list that does not is dropped with the reason. So a
misread, missing or extra line cannot get into a report. A quantity is kept only when quantity x rate gives the amount.
"""

import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal

from app.extract import _group_lines, _has_digit, _token, parse_rate
from app.money import parse_amount
from app.ocr import Word
from app.rules import amounts_agree
from app.schema import DocumentResult, FieldStatus, Item

MAX_ITEMS = 200
MAX_NAME = 120
SURE = 0.80  # mean OCR confidence of the name's words
TAX = frozenset({"tax", "gst", "igst", "cgst", "sgst", "utgst", "vat", "cess"})
# Column headings by the words they contain, the first match wins ("Item Rate" is a rate, "Tax Amount" a tax).
HEADINGS: tuple[tuple[str, frozenset[str]], ...] = (
    ("tax", TAX),
    ("discount", frozenset({"discount", "disc"})),
    ("rate", frozenset({"rate", "price", "cost", "mrp"})),
    ("amount", frozenset({"amount", "total", "value", "amt"})),
    ("quantity", frozenset({"qty", "quantity"})),
    ("code", frozenset({"hsn", "sac", "hsnsac", "code", "sku"})),
    ("name", frozenset({"description", "item", "items", "particulars", "product", "products", "goods", "service", "services", "details"})),
    ("unit", frozenset({"unit", "uom", "per"})),
    ("serial", frozenset({"sl", "sr", "sno", "slno", "srno", "no", "s"})),
)
NUMERIC = frozenset({"tax", "discount", "rate", "amount", "quantity"})
# A line that starts like this ends the table.
STOPS = frozenset({
    "subtotal", "total", "grand", "taxable", "cgst", "sgst", "igst", "utgst", "gst", "vat", "tax", "discount", "shipping",
    "freight", "round", "rounding", "amount", "net", "balance", "less", "bank", "terms", "notes", "note", "thank", "authorised",
    "authorized", "declaration", "delivery", "packing",
})
_QUANTITY = re.compile(r"^\(?(\d+(?:,\d{3})*(?:\.\d+)?)\)?\s*([A-Za-z]{1,8})?\.?$")
_PERCENT = re.compile(r"^\(?(\d+(?:\.\d+)?)\s*%\)?$")
_EDGE = re.compile(r"^[\s|.,:;*\-_]+|[\s|,:;*\-_]+$")
PAISA = Decimal("0.01")


@dataclass
class Row:
    y: float
    words: list[Word] = field(default_factory=list)  # of the name
    cells: dict[int, str] = field(default_factory=dict)  # column index -> text

    @property
    def name(self) -> str:
        return _EDGE.sub("", " ".join(w.text for w in self.words))[:MAX_NAME]


@dataclass
class Table:
    kinds: list[str]  # of each column, left to right
    rows: list[Row]


def _middle(word: Word) -> float:
    return (word.bbox[1] + word.bbox[3]) / 2


def _headings(line: list[Word]) -> list[tuple[str, int, int]]:
    """(kind, left, right) of each heading of a table's header line; [] when the line is not one."""
    groups: list[list[Word]] = []
    for word in line:
        height = word.bbox[3] - word.bbox[1]
        if groups and word.bbox[0] - groups[-1][-1].bbox[2] < 0.9 * height:
            groups[-1].append(word)
        else:
            groups.append([word])
    found = []
    for group in groups:
        tokens = {_token(w).rstrip("#") for w in group}
        kind = next((k for k, words in HEADINGS if tokens & words), None)
        if kind:
            found.append((kind, group[0].bbox[0], group[-1].bbox[2]))
    kinds = [k for k, _, _ in found]
    good = "name" in kinds and "amount" in kinds and len(line) <= 24
    return found if good and kinds.index("name") < len(kinds) - 1 - kinds[::-1].index("amount") else []


def _column(word: Word, columns: list[tuple[str, int, int]]) -> int:
    left, _, right, _ = word.bbox
    centre = (left + right) / 2
    return min(range(len(columns)), key=lambda i: (max(columns[i][1] - right, left - columns[i][2], 0), abs(centre - (columns[i][1] + columns[i][2]) / 2)))


def read_table(words: list[Word]) -> Table | None:
    """The first item table of one page's words (one read by one engine)."""
    lines = _group_lines(words)
    start = next((i for i, line in enumerate(lines) if _headings(line)), None)
    if start is None:
        return None
    columns = _headings(lines[start])
    kinds = [k for k, _, _ in columns]
    name_at = kinds.index("name")
    amounts = [i for i, k in enumerate(kinds) if k == "amount"]
    rows: list[Row] = []
    loose: list[tuple[float, list[Word]]] = []  # name words on a line with no amount: part of the nearest row
    for line in lines[start + 1 :]:
        first = next((t for w in line if len(t := _token(w)) >= 2), "")
        if first in STOPS:
            break
        name: list[Word] = []
        cells: dict[int, list[str]] = {}
        for word in line:
            at = _column(word, columns)
            follows = name and word.bbox[0] - name[-1].bbox[2] < 1.2 * (word.bbox[3] - word.bbox[1])
            if at == name_at or (follows and not (kinds[at] in NUMERIC and _has_digit(word) and columns[at][1] - 20 <= word.bbox[2])):
                name.append(word)
            elif kinds[at] == "unit" or _has_digit(word) or (kinds[at] == "quantity" and cells.get(at)):
                cells.setdefault(at, []).append(word.text.strip("|[]{}'`_"))  # a table's rules read as characters
        texts = {i: " ".join(parts) for i, parts in cells.items()}
        if any(i in texts for i in amounts):
            rows.append(Row(sum(map(_middle, line)) / len(line), name, texts))
        elif name:
            loose.append((sum(map(_middle, name)) / len(name), name))
        if len(rows) > MAX_ITEMS:
            return None
    if not rows:
        return None
    for y, name in loose:
        row = min(rows, key=lambda r: abs(r.y - y))
        row.words = [*name, *row.words] if y < row.y else [*row.words, *name]
    return Table(kinds, rows)


def read_tables(words: list[Word]) -> Table | None:
    """The item table of a whole document: the pages' tables with the same columns, one after another."""
    whole: Table | None = None
    for number in sorted({w.page for w in words}):
        table = read_table([w for w in words if w.page == number])
        if table and whole is None:
            whole = table
        elif table and whole and table.kinds == whole.kinds:
            whole.rows += table.rows
    return whole


def _quantity(row: Row, kinds: list[str]) -> tuple[Decimal | None, str | None]:
    text = next((row.cells[i] for i, k in enumerate(kinds) if k == "quantity" and i in row.cells), "")
    unit = next((row.cells[i] for i, k in enumerate(kinds) if k == "unit" and i in row.cells), None)
    found = _QUANTITY.match(text.strip())
    if not found:
        return None, unit
    value = Decimal(found.group(1).replace(",", ""))
    return (value if value > 0 else None), (found.group(2) or unit or "").lower() or None


def _cell_amount(row: Row, kinds: list[str], kind: str) -> Decimal | None:
    return next((v for i, k in enumerate(kinds) if k == kind and (v := parse_amount(row.cells.get(i, ""))) is not None), None)


def _confirmed(quantity: Decimal, rate: Decimal, amount: Decimal, row: Row, kinds: list[str]) -> bool:
    """quantity x rate gives the amount, with the line's own discount and tax when it prints them."""
    slack = PAISA + quantity * Decimal("0.005")  # the rate is rounded to a paisa
    before = [quantity * rate]
    off = _cell_amount(row, kinds, "discount")
    if off is not None:
        before.append(before[0] - off)
    for i, k in enumerate(kinds):
        if k == "discount" and (percent := _PERCENT.match(row.cells.get(i, "").strip())):
            before.append(before[0] * (100 - Decimal(percent.group(1))) / 100)
    totals = list(before)
    tax = _cell_amount(row, kinds, "tax")
    for i, k in enumerate(kinds):
        if k == "tax" and (percent := _PERCENT.match(row.cells.get(i, "").strip())):
            totals += [b * (100 + Decimal(percent.group(1))) / 100 for b in before]
    if tax is not None:
        totals += [b + tax for b in before]
    return any(abs(t - amount) <= slack or amounts_agree(t, amount) for t in totals)


def _accepted(result: DocumentResult) -> dict[str, Decimal]:
    out = {}
    for f in result.fields:
        if f.status != FieldStatus.NOT_RECOVERABLE and f.field in ("subtotal", "discount", "shipping", "tax", "total"):
            value = parse_amount(f.final_value or "")
            if value is not None:
                out[f.field] = value
    return out


def _targets(result: DocumentResult) -> tuple[list[Decimal], Decimal | None]:
    """(what the item amounts may add up to, what the items are worth before tax and delivery)."""
    have = _accepted(result)
    off, ship = have.get("discount", Decimal(0)), have.get("shipping", Decimal(0))
    names = {f.field for f in result.fields}
    if {"discount", "shipping"} & (names - have.keys()):  # printed but unread: nothing certain to compare with
        return [], None
    tax = have.get("tax") if "tax" in names else Decimal(0)
    goods = have["total"] - ship - tax if "total" in have and tax is not None else None
    if goods is None and "subtotal" in have and not result.tax_inclusive:
        goods = have["subtotal"] - off
    targets = [t for t in (have.get("subtotal"), have["subtotal"] - off if "subtotal" in have else None) if t is not None]
    one_rate = any(f.field == "tax_rate" and f.final_value and parse_rate(f.final_value) is not None for f in result.fields)
    if "total" in have and (one_rate or tax == 0):  # amounts with tax inside: shares are right only at one tax rate
        targets.append(have["total"] - ship)
    return targets, goods if goods is not None and goods > 0 else None


def settle(tables: Iterable[Table | None], result: DocumentResult) -> tuple[list[Item], str | None]:
    """The item list of the invoice, or [] and why not. `tables`: one per read, the most trusted first."""
    found = [t for t in tables if t is not None]
    if not found:
        return [], "No item table was found on the page."
    targets, goods = _targets(result)
    if not targets or goods is None:
        return [], "The invoice amounts could not be read, so the item list cannot be checked."
    sums = []
    for table in found:
        for at in [i for i, k in reversed(list(enumerate(table.kinds))) if k == "amount"]:
            amounts = [parse_amount(r.cells.get(at, "")) for r in table.rows]
            if any(a is None for a in amounts) or not all(r.name for r in table.rows):
                continue
            total = sum(amounts, Decimal(0))
            if total <= 0 or not any(amounts_agree(t, total) or amounts_agree(total, t) for t in targets):
                sums.append(total)
                continue
            return _items(table, amounts, total, goods), None  # type: ignore[arg-type]
    if sums:
        return [], f"The item amounts add up to {sums[0]:,.2f}, which is not an amount of this invoice, so the list is not used."
    return [], "A line of the item table could not be read, so the list is not used."


def _items(table: Table, amounts: list[Decimal], total: Decimal, goods: Decimal) -> list[Item]:
    out, left = [], goods.quantize(PAISA, rounding=ROUND_HALF_UP)
    for n, (row, amount) in enumerate(zip(table.rows, amounts)):
        net = left if n == len(amounts) - 1 else (goods * amount / total).quantize(PAISA, rounding=ROUND_HALF_UP)
        left -= net
        quantity, unit = _quantity(row, table.kinds)
        rate = _cell_amount(row, table.kinds, "rate")
        if quantity is None or rate is None or not _confirmed(quantity, rate, amount, row, table.kinds):
            quantity = None  # one of the two may be misread: the value stands, the count does not
        conf = sum(w.conf for w in row.words) / len(row.words)
        out.append(Item(
            name=row.name, quantity=None if quantity is None else f"{quantity.normalize():f}", unit=unit,
            rate=None if rate is None else str(rate), amount=str(amount), net=str(net), sure=conf >= SURE,
        ))
    return out
