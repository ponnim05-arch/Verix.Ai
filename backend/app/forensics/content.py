"""Does the invoice agree with itself? Sums, the amount in words, dates, and earlier uploads of the same workspace.

These checks use what is PRINTED. When VERIX calculated a value because the printed one did not fit, it is the printed one
that is judged here: a changed total is exactly the case where the two differ.
"""

import re
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from app.business import Entry
from app.forensics.model import Finding, Outcome, flagged
from app.forensics.text import code
from app.history import normalise_name
from app.money import parse_amount
from app.rules import amounts_agree, parse_date
from app.schema import DocumentResult, FieldRecord, FieldStatus

SURE = 0.85


@dataclass(frozen=True)
class Printed:
    text: str | None
    sure: bool  # read from the PDF's own text, confirmed by a rule, or read with high confidence
    where: dict


def printed(result: DocumentResult, own_text: bool) -> dict[str, Printed]:
    out = {}
    for record in result.fields:
        read = record.status in (FieldStatus.VERIFIED, FieldStatus.HEALED)
        text = record.final_value if read else record.original_value
        first = record.recovery_history[0].confidence if record.recovery_history else None
        out[record.field] = Printed(text, bool(text) and (read or own_text or (first or 0) >= SURE), _where(record))
    return out


def _where(record: FieldRecord) -> dict:
    return {} if record.source is None else {"page": record.source.page, "bbox": list(record.source.bbox)}


_RATE = re.compile(r"^\s*\d{1,2}(?:\.\d+)?\s*%\s*:?\s*")


def _amount(text: str | None) -> Decimal | None:
    """The amount of a printed value; a rate in front of it ('18%: 1,800.00') is not part of it."""
    return parse_amount(_RATE.sub("", text or ""))


def arithmetic(values: dict[str, Printed], inclusive: bool) -> Outcome:
    amounts = {k: _amount(v.text) for k, v in values.items() if k in ("subtotal", "discount", "shipping", "tax", "total")}
    unread = [k for k, v in amounts.items() if v is None]
    if amounts.get("total") is None or amounts.get("subtotal") is None:
        return Outcome("arithmetic", "not_applicable", "The page does not show both a subtotal and a total that could be read.")
    if unread:
        return Outcome("arithmetic", "not_run", f"The sum could not be checked: {', '.join(unread)} could not be read.")
    tax = Decimal(0) if inclusive else amounts.get("tax", Decimal(0))
    expected = amounts["subtotal"] - amounts.get("discount", Decimal(0)) + amounts.get("shipping", Decimal(0)) + tax
    total = amounts["total"]
    if amounts_agree(expected, total):
        return Outcome("arithmetic", "passed", f"Subtotal, discount, delivery and tax add up to the total ({total}).")
    sure = all(values[k].sure for k in amounts)
    return flagged("arithmetic", f"The parts add up to {expected}, but the page says {total}.", [Finding(
        check="arithmetic", strength="moderate" if sure else "weak", field="total", title="The total does not fit the other amounts",
        detail=f"Subtotal, discount, delivery and tax give {expected}; the printed total is {total}."
        + ("" if sure else " Some of these amounts are hard to read, so this may be a reading error."),
        before=str(expected), after=str(total), **values["total"].where,
    )])


# --- the amount in words ---------------------------------------------------------------------------------------------

_UNITS = {w: i for i, w in enumerate(
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split())}
_TENS = {w: 10 * i for i, w in enumerate("twenty thirty forty fifty sixty seventy eighty ninety".split(), 2)} | {"fourty": 40}
_SCALES = {"thousand": 10**3, "lakh": 10**5, "lakhs": 10**5, "lac": 10**5, "lacs": 10**5, "million": 10**6, "crore": 10**7, "crores": 10**7}


def words_to_number(words: list[str]) -> int | None:
    """'four lakh twelve thousand five hundred' -> 412500. None when the words are not one well-formed number."""
    total = current = 0
    last_scale = None
    for word in words:
        if word in _UNITS:
            current += _UNITS[word]
        elif word in _TENS:
            current += _TENS[word]
        elif word == "hundred":
            if not 1 <= current <= 99:
                return None
            current *= 100
        elif word in _SCALES:
            scale = _SCALES[word]
            if current == 0 or (last_scale is not None and scale >= last_scale):
                return None
            total, current, last_scale = total + current * scale, 0, scale
        elif word != "and":
            return None
    return total + current if words else None


def amount_in_words(text: str) -> int | None:
    """The one amount written out in words on the page. None when there is none, or when it is not clear which it is."""
    known = {*_UNITS, *_TENS, *_SCALES, "hundred", "and"}
    runs, run = [], []
    for word in [*re.findall(r"[a-z]+", text.lower()), ""]:
        if word in known:
            run.append(word)
            continue
        while run and run[-1] == "and":
            run.pop()
        while run and run[0] == "and":
            run.pop(0)
        if len(run) >= 2 and any(w == "hundred" or w in _SCALES for w in run):
            runs.append(run)
        run = []
    values = {v for r in runs if (v := words_to_number(r)) is not None}
    return values.pop() if len(values) == 1 else None


def in_words(values: dict[str, Printed], text: str) -> Outcome:
    written, total = amount_in_words(text), values.get("total")
    amount = parse_amount(total.text or "") if total else None
    if written is None or amount is None:
        return Outcome("words", "not_applicable", "The page does not clearly write one amount in words.")
    if abs(amount - written) < 1:
        return Outcome("words", "passed", f"The amount in words is the printed total ({written}).")
    return flagged("words", f"The words say {written}, the total says {amount}.", [Finding(
        check="words", strength="moderate" if total.sure else "weak", field="total", title="The amount in words is not the printed total",
        detail=f"Written out, the amount is {written}; in figures it is {amount}.", before=str(written), after=str(amount), **total.where,
    )])


def dates(values: dict[str, Printed], today: date) -> Outcome:
    read = values.get("date")
    day = parse_date(read.text) if read and read.text else None
    if day is None:
        return Outcome("dates", "not_applicable", "No invoice date could be read.")
    if day > today + timedelta(days=1):
        return flagged("dates", f"The invoice is dated {day.isoformat()}, which has not come yet.", [Finding(
            check="dates", strength="moderate" if read.sure else "weak", field="date", title="The invoice date lies in the future",
            detail=f"It is dated {day.isoformat()} and was checked on {today.isoformat()}.", after=read.text, **read.where,
        )])
    return Outcome("dates", "passed", f"The invoice date ({day.isoformat()}) is not in the future.")


def duplicates(values: dict[str, Printed], sha256: str, own_id: str, others: list[Entry]) -> Outcome:
    """Only a help: the verdict on this invoice never depends on having seen another one."""
    earlier = [e for e in others if e.id != own_id]
    same = next((e for e in earlier if e.content_hash == sha256), None)
    if same:
        return flagged("duplicate", f"The very same file is already in your library as “{same.filename}”.", [Finding(
            check="duplicate", strength="info", title="This file was uploaded before",
            detail=f"“{same.filename}” has the same fingerprint. Take care not to pay it twice.",
        )])
    number, total, seller, gstin = (values.get(k) for k in ("invoice_number", "total", "vendor_name", "gstin"))
    key = code(number.text) if number and number.text else ""
    if len(key) < 3:
        return Outcome("duplicate", "not_applicable", "No invoice number was read, so earlier uploads could not be compared.")
    amount = parse_amount(total.text or "") if total else None
    for e in earlier:
        if code(e.number) != key:
            continue
        same_gstin = bool(gstin and gstin.text and e.seller_gstin and code(gstin.text) == code(e.seller_gstin))
        same_name = bool(seller and seller.text and e.seller and normalise_name(seller.text) == normalise_name(e.seller))
        if not (same_gstin or same_name) or amount is None or e.total is None:
            continue
        if abs(amount - Decimal(e.total)) <= 1:
            return flagged("duplicate", f"The same invoice is already in your library as “{e.filename}”.", [Finding(
                check="duplicate", strength="info", field="invoice_number", title="This invoice was uploaded before",
                detail=f"“{e.filename}” has the same seller, number and total. It may be another copy: take care not to pay it twice.",
            )])
        return flagged("duplicate", f"“{e.filename}” has the same seller and number but another total.", [Finding(
            check="duplicate", strength="moderate" if number.sure and total.sure else "weak", field="total",
            title="Another invoice with this number has a different total",
            detail=f"“{e.filename}” from the same seller carries number {number.text} with a total of {e.total}; this one says {amount}.",
            before=e.total, after=str(amount), **total.where,
        )])
    return Outcome("duplicate", "passed", "No earlier upload has this fingerprint, or this seller and number.")
