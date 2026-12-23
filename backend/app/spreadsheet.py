"""Invoices from an Excel (.xlsx) or CSV file: one row per item, or one row per invoice.

The columns are found by their headings. Rows with the same invoice number, date and party are one invoice. A row whose
date or amount cannot be read, or whose numbers contradict each other, is reported and not imported. The result is
ordinary documents (method "spreadsheet"), so sections, duplicates, reports and deleting work as for a scanned invoice.
"""

import csv
import hashlib
import io
import re
import uuid
import zipfile
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal

from app.items import _QUANTITY, MAX_NAME
from app.money import format_amount, parse_amount
from app.rules import amounts_agree, parse_date
from app.schema import DocumentResult, Event, FieldRecord, FieldStatus, Item

MAX_ROWS, MAX_INVOICES, MAX_UNPACKED = 5000, 500, 60 * 1024 * 1024
SUFFIXES = (".xlsx", ".csv")
COLUMNS: dict[str, tuple[str, ...]] = {
    "date": ("date", "invoice date", "bill date", "dated", "voucher date"),
    "number": ("invoice number", "invoice no", "invoice", "bill no", "bill number", "voucher no", "number", "inv no"),
    "party": ("customer", "supplier", "party", "party name", "customer name", "supplier name", "vendor", "vendor name", "name", "buyer", "seller"),
    "item": ("item", "product", "description", "particulars", "item name", "product name", "goods"),
    "quantity": ("quantity", "qty", "nos"),
    "unit": ("unit", "uom"),
    "rate": ("rate", "price", "unit price", "item rate"),
    "net": ("amount", "taxable value", "taxable amount", "amount before tax", "before tax", "net amount", "value", "subtotal"),
    "tax": ("tax", "gst", "tax amount", "gst amount"),
    "total": ("total", "invoice total", "total amount", "grand total", "amount with tax"),
}


class SpreadsheetError(ValueError):
    """The file cannot be used; the message is for the person."""


@dataclass
class _Group:
    number: str
    day: date
    party: str
    lines: list[tuple[int, str, Decimal | None, str, Decimal | None, Decimal, Decimal]] = field(default_factory=list)


def _heading(cell: object) -> str:
    return " ".join(re.sub(r"[^a-z ]", " ", str(cell or "").lower()).split())


def _cells(data: bytes, suffix: str) -> list[list[object]]:
    if suffix == ".csv":
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = data.decode("cp1252", errors="replace")
        try:
            dialect = csv.Sniffer().sniff(text[:4096], delimiters=",;\t")
        except csv.Error:
            dialect = csv.excel
        rows = csv.reader(io.StringIO(text), dialect)
        return [list(r) for _, r in zip(range(MAX_ROWS + 2), rows)]
    import openpyxl  # here: only this import needs it

    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            if sum(i.file_size for i in archive.infolist()) > MAX_UNPACKED:
                raise SpreadsheetError("That spreadsheet is too large.")
        book = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True, keep_links=False)
        sheet = book.worksheets[0]
        return [list(r) for r in sheet.iter_rows(max_row=MAX_ROWS + 2, max_col=40, values_only=True)]
    except SpreadsheetError:
        raise
    except Exception as exc:  # a damaged or disguised file: openpyxl raises many kinds
        raise SpreadsheetError("That file could not be opened as an Excel (.xlsx) file.") from exc


def _amount(cell: object) -> Decimal | None:
    if isinstance(cell, bool) or cell is None:
        return None
    if isinstance(cell, (int, float, Decimal)):
        value = Decimal(str(cell))
        return value.quantize(Decimal("0.01")) if value.is_finite() and abs(value) < 10**12 else None
    return parse_amount(str(cell))


def _day(cell: object) -> date | None:
    if isinstance(cell, datetime):
        return cell.date()
    return cell if isinstance(cell, date) else parse_date(str(cell or "").strip())


def _text(cell: object) -> str:
    if isinstance(cell, float) and cell.is_integer():
        cell = int(cell)  # an invoice number typed as a number
    return " ".join("".join(c if c.isprintable() else " " for c in str(cell if cell is not None else "")).split())[:MAX_NAME]


def read(
    data: bytes, filename: str, suffix: str, section: str, business: str | None, currency: str, today: date, at: str
) -> tuple[list[DocumentResult], list[dict]]:
    """(the invoices of the file, the rows that were not used as {"row", "reason"})."""
    rows = _cells(data, suffix)
    known = {name: field for field, names in COLUMNS.items() for name in names}
    start = next((n for n, r in enumerate(rows[:20]) if len({known[h] for c in r if (h := _heading(c)) in known}) >= 3), None)
    if start is None:
        raise SpreadsheetError("No headings were found. The first rows need headings such as Date, Invoice No, Customer, Item, Qty, Rate, Amount.")
    at_column: dict[str, int] = {}
    for n, cell in enumerate(rows[start]):
        if (h := _heading(cell)) in known:
            at_column.setdefault(known[h], n)
    if "date" not in at_column or not {"net", "total"} & at_column.keys():
        raise SpreadsheetError("The file needs a Date column and an Amount or Total column.")
    if len(rows) - start - 1 > MAX_ROWS:
        raise SpreadsheetError(f"A file can have at most {MAX_ROWS:,} rows. Split it into smaller files.")

    groups: dict[tuple, _Group] = {}
    skipped: list[dict] = []
    for n, row in enumerate(rows[start + 1 :], start + 2):
        def cell(name: str, row=row):
            i = at_column.get(name)
            return row[i] if i is not None and i < len(row) else None

        if not any(_text(c) for c in row):
            continue
        problem, line = _line(cell, today)
        if problem:
            skipped.append({"row": n, "reason": problem})
            continue
        day, item, quantity, unit, rate, net, tax = line
        number, party = _text(cell("number")), _text(cell("party"))
        group = groups.setdefault((number or n, day, party.lower()), _Group(number, day, party))
        group.lines.append((n, item, quantity, unit, rate, net, tax))
    if len(groups) > MAX_INVOICES:
        raise SpreadsheetError(f"A file can hold at most {MAX_INVOICES} invoices. Split it into smaller files.")
    whole = hashlib.sha256(data).hexdigest()
    return [_document(g, filename, section, business, currency, whole, at) for g in groups.values()], skipped


def _line(cell, today: date) -> tuple[str | None, tuple]:
    day = _day(cell("date"))
    if day is None:
        return "The date could not be read", ()
    if day > today:
        return "The date is in the future", ()
    quantity_text = _text(cell("quantity"))
    found = _QUANTITY.match(quantity_text)
    quantity = Decimal(found.group(1).replace(",", "")) if found else None
    unit = (_text(cell("unit")) or (found.group(2) if found else "") or "").lower()[:8]
    values = {}
    for name in ("rate", "net", "tax", "total"):
        raw = cell(name)
        values[name] = _amount(raw)
        if values[name] is None and re.match(r"^\s*[-(]\s*[^\s\d]{0,3}\s*\d", str(raw if raw is not None else "")):
            values[name] = Decimal(-1)  # "-10", "(10.00)": negative, whatever the amount
        if _text(raw) and values[name] is None:
            return f"The {'amount' if name == 'net' else name} could not be read", ()
        if values[name] is not None and values[name] < 0:
            return "An amount is negative. Enter returns as a separate credit note", ()
    rate, net, tax, total = values["rate"], values["net"], values["tax"], values["total"]
    if net is None and total is not None:
        net = total - (tax or 0)
    if net is None or net < 0:
        return "There is no amount", ()
    if total is not None and not amounts_agree(net + (tax or 0), total):
        if tax is not None or total < net:
            return "The amount and the tax do not add up to the total", ()
        tax = total - net  # a sheet with an amount and a total but no tax column
    if quantity and rate is not None and abs(quantity * rate - net) > Decimal("0.01") + quantity * Decimal("0.005") and not amounts_agree(quantity * rate, net):
        return "Quantity times rate does not give the amount", ()
    return None, (day, _text(cell("item")), quantity or None, unit, rate, net, tax or Decimal(0))


def _document(g: _Group, filename: str, section: str, business: str | None, currency: str, whole: str, at: str) -> DocumentResult:
    net, tax = sum((x[5] for x in g.lines), Decimal(0)), sum((x[6] for x in g.lines), Decimal(0))
    first = g.lines[0][0]

    def record(name: str, value: str) -> FieldRecord:
        return FieldRecord(
            field=name, original_value=value, final_value=value, status=FieldStatus.VERIFIED, method="spreadsheet",
            checks_passed=[f"read from row {first} of the spreadsheet"],
        )

    seller, buyer = (business, g.party) if section == "sale" else (g.party, business)
    values = {
        "invoice_number": g.number, "date": g.day.strftime("%d-%m-%Y"), "vendor_name": seller, "customer_name": buyer,
        "subtotal": format_amount(net), "tax": format_amount(tax), "total": format_amount(net + tax),
    }
    key = f"{whole}:{g.number or first}:{g.day}:{g.party.lower()}"
    return DocumentResult(
        id=uuid.uuid4().hex, filename=f"{filename}, {g.number or f'row {first}'}", rule_results=[],
        fields=[record(k, v) for k, v in values.items() if v], section=section, currency=currency,
        items=[
            Item(name=item, quantity=None if q is None else f"{q.normalize():f}", unit=unit or None,
                 rate=None if rate is None else str(rate), amount=str(value), net=str(value))
            for _, item, q, unit, rate, value, _ in g.lines if item
        ] if all(x[1] for x in g.lines) else [],
        content_hash=hashlib.sha256(key.encode()).hexdigest(), processing="done",
        events=[Event(at=at, kind="upload", message=f"Read from a spreadsheet, {len(g.lines)} row(s)")],
    )
