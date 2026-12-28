"""Small helpers about printed values: is this token an amount, a date or a number that matters, and are two the same?"""

import re
from datetime import date, datetime

AMOUNT = re.compile(r"(?:\d{1,3}(?:[.,\s]\d{2,3})+|\d+)[.,]\d{2}|\d{1,3}(?:,\d{2,3})+")
DATE = re.compile(r"\d{1,2}[./-]\d{1,2}[./-]\d{2,4}|\d{4}-\d{2}-\d{2}")
_TRIM = " \t:;()[]*€$£₹|+-−–"
_FORMATS = ("%d.%m.%Y", "%d/%m/%Y", "%d-%m-%Y", "%Y-%m-%d", "%d.%m.%y", "%d/%m/%y", "%d-%m-%y", "%m/%d/%Y")


def core(token: str) -> str:
    return token.strip(_TRIM)


def value_kind(token: str) -> str | None:
    """What kind of value a printed token is: 'amount', 'date', 'number' (4 or more digits), or None for ordinary text."""
    text = core(token)
    if AMOUNT.fullmatch(text):
        return "amount"
    if DATE.fullmatch(text):
        return "date"
    return "number" if sum(c.isdigit() for c in text) >= 4 else None


def digits(text: str) -> str:
    return "".join(c for c in text if c.isdigit())


def code(text: str | None) -> str:
    """An invoice number or GSTIN with spaces and punctuation dropped, for comparing."""
    return "".join(c for c in text or "" if c.isalnum()).upper()


def as_date(text: str | None) -> date | None:
    for fmt in _FORMATS:
        try:
            return datetime.strptime((text or "").strip(), fmt).date()
        except ValueError:
            continue
    return None


def overlap(a: tuple, b: tuple) -> float:
    """The share of the smaller box that lies inside the other."""
    w, h = min(a[2], b[2]) - max(a[0], b[0]), min(a[3], b[3]) - max(a[1], b[1])
    if w <= 0 or h <= 0:
        return 0.0
    smaller = min((a[2] - a[0]) * (a[3] - a[1]), (b[2] - b[0]) * (b[3] - b[1]))
    return w * h / smaller if smaller > 0 else 0.0
