"""Suggestions: candidate values that are NEVER final. Only a person can accept one; only a rule can verify a value.

Two kinds, both deterministic and both refusing to guess:
- format correction: a GSTIN where exactly one single-character swap among the usual look-alikes
  (O/0, I/1, S/5, B/8) makes the whole GSTIN valid (layout and check character); a date whose only fault is
  its separators or look-alike characters and that has exactly one possible reading.
- arithmetic: a missing or unreadable amount that follows from the other two amounts, but only when those two
  are VERIFIED (a rule has confirmed them). The result is derived, not read from the document, so it is
  labelled `not_checked`: the totals rule built it, so it cannot independently confirm it.
"""

from datetime import date
from decimal import Decimal

from app.money import parse_amount
from app.rules import AMOUNT_FIELDS, check_date, check_gstin, parse_date
from app.schema import FieldRecord, FieldStatus, Suggestion, ValidationState

_LOOKALIKE = {"O": "0", "0": "O", "I": "1", "1": "I", "S": "5", "5": "S", "B": "8", "8": "B"}
_VERIFIED = (FieldStatus.VERIFIED, FieldStatus.RECOVERED_VERIFIED)


def suggest_gstin(text: str | None) -> tuple[str, str] | None:
    """(value, basis) when exactly one look-alike swap makes `text` a valid GSTIN, else None."""
    value = (text or "").strip()
    if not value or check_gstin(value).passed:
        return None
    fixes: dict[str, str] = {}
    for index, char in enumerate(value):
        swap = _LOOKALIKE.get(char)
        if swap is None:
            continue
        candidate = value[:index] + swap + value[index + 1:]
        if check_gstin(candidate).passed:
            fixes.setdefault(candidate, f"character {index + 1}: {char!r} to {swap!r}")
    if len(fixes) != 1:
        return None
    fixed, change = next(iter(fixes.items()))
    return fixed, f"Changing {change} gives a GSTIN with a valid layout and check character. It is a suggestion, not a read value."


def suggest_date(text: str | None, today: date) -> tuple[str, str] | None:
    """(dd/mm/yyyy, basis) when `text` has exactly one possible reading as a real, non-future date, else None."""
    raw = (text or "").strip()
    if not raw or not raw.isascii() or check_date(raw, today).passed:
        return None
    cleaned = raw.translate(str.maketrans({"O": "0", "o": "0", "I": "1", "l": "1", "S": "5", "B": "8"}))
    for sep in (".", " "):
        cleaned = cleaned.replace(sep, "/")
    parts = [p for p in cleaned.replace("-", "/").split("/")]
    if len(parts) != 3 or not all(p.isdigit() for p in parts):
        return None
    a, b, c = parts
    readings: set[date] = set()
    if len(c) == 4 and len(a) <= 2 and len(b) <= 2:  # day-month-year or month-day-year
        for day, month in ((a, b), (b, a)):
            parsed = parse_date(f"{int(day):02d}/{int(month):02d}/{c}")
            if parsed is not None:
                readings.add(parsed)
    elif len(a) == 4 and len(b) <= 2 and len(c) <= 2:  # year-month-day
        parsed = parse_date(f"{a}-{int(b):02d}-{int(c):02d}")
        if parsed is not None:
            readings.add(parsed)
    readings = {d for d in readings if d <= today}
    if len(readings) != 1:
        return None
    only = next(iter(readings))
    return (
        only.strftime("%d/%m/%Y"),
        f"Only one reading of {raw!r} is a real past date; its separators or look-alike characters were normalised.",
    )


def _verified_amount(records: dict[str, FieldRecord], name: str) -> Decimal | None:
    record = records.get(name)
    if record is None or record.status not in _VERIFIED or record.final_value is None:
        return None
    return parse_amount(record.final_value)


def suggest_arithmetic(field: str, records: dict[str, FieldRecord]) -> tuple[str, str] | None:
    """(amount, basis) for a missing or unreadable amount that follows from the other two VERIFIED amounts."""
    if field not in AMOUNT_FIELDS:
        return None
    record = records.get(field)
    if record is None or (record.original_value and parse_amount(record.original_value) is not None):
        return None  # it was read fine: a wrong reading is a recovery matter, not something to overwrite
    subtotal, tax, total = (_verified_amount(records, n) for n in ("subtotal", "tax", "total"))
    if field == "total" and subtotal is not None and tax is not None:
        value, basis = subtotal + tax, "the verified subtotal plus the verified tax"
    elif field == "subtotal" and total is not None and tax is not None:
        value, basis = total - tax, "the verified total minus the verified tax"
    elif field == "tax" and total is not None and subtotal is not None:
        value, basis = total - subtotal, "the verified total minus the verified subtotal"
    else:
        return None
    if value < 0:
        return None
    sample = next(
        (records[n].final_value or "" for n in AMOUNT_FIELDS if records.get(n) and records[n].status in _VERIFIED), ""
    )
    prefix = "Rs. " if sample.lower().startswith("rs") else ""
    return (
        f"{prefix}{value:,.2f}",
        f"Computed as {basis}; it was not read from the document. The totals check cannot independently confirm a "
        "value the same check produced.",
    )


def make_suggestion(
    record: FieldRecord, records: dict[str, FieldRecord], today: date, at: str
) -> Suggestion | None:
    """A suggestion for a needs_review field, or None. The record is never changed."""
    if record.status != FieldStatus.NEEDS_REVIEW:
        return None
    if record.field == "gstin":
        fix = suggest_gstin(record.original_value)
        method, validation = "format_correction", None
        if fix:
            validation = "passed" if check_gstin(fix[0]).passed else "failed"
    elif record.field == "date":
        fix = suggest_date(record.original_value, today)
        method, validation = "format_correction", None
        if fix:
            validation = "passed" if check_date(fix[0], today).passed else "failed"
    else:
        fix = suggest_arithmetic(record.field, records)
        method, validation = "arithmetic", "not_checked"
    if fix is None:
        return None
    state: ValidationState = validation  # type: ignore[assignment]
    return Suggestion(value=fix[0], method=method, validation=state, basis=fix[1][:300], at=at)
