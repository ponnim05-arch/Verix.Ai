"""Cross-field validation rules. Each returns a RuleResult; missing input never passes."""

import re
from datetime import date, datetime
from decimal import Decimal

from app.money import parse_amount
from app.schema import RuleResult

# Which fields feed each cross-field rule.
RULE_INPUTS: dict[str, tuple[str, ...]] = {
    "totals": ("subtotal", "tax", "total"),
    "gst_rate": ("subtotal", "tax"),
    "date": ("date",),
    "gstin": ("gstin",),
}
AMOUNT_FIELDS = {"subtotal", "tax", "total"}
_GST_RATES = (0, 5, 12, 18, 28)
_GST_TOLERANCE_POINTS = Decimal("0.5")
_DATE_FORMATS = ("%d/%m/%Y", "%d-%m-%Y", "%Y-%m-%d")
# ASCII only: \d would also match Devanagari, Arabic-Indic and full-width digits, which are not GSTIN characters.
_GSTIN = re.compile(r"[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]", re.ASCII)
_GSTIN_ALPHABET = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"


def gstin_check_char(first14: str) -> str:
    """The GSTIN check character: mod-36 over the first 14 characters, weights 1,2,1,2,..."""
    total = 0
    for i, ch in enumerate(first14):
        product = _GSTIN_ALPHABET.index(ch) * (1 if i % 2 == 0 else 2)
        total += product // 36 + product % 36
    return _GSTIN_ALPHABET[(36 - total % 36) % 36]


def _missing(name: str, fields: list[str], **inputs: object) -> RuleResult | None:
    absent = [label for label, value in inputs.items() if value is None]
    if absent:
        return RuleResult(
            name=name,
            passed=False,
            detail="missing input: " + ", ".join(absent),
            fields=fields,
        )
    return None


def check_totals(
    subtotal: Decimal | None,
    tax: Decimal | None,
    total: Decimal | None,
    tolerance: Decimal = Decimal("1.00"),
) -> RuleResult:
    fields = ["subtotal", "tax", "total"]
    absent = _missing("totals", fields, subtotal=subtotal, tax=tax, total=total)
    if absent:
        return absent
    expected = subtotal + tax
    if abs(expected - total) <= tolerance:
        return RuleResult(
            name="totals",
            passed=True,
            detail=f"subtotal {subtotal} + tax {tax} = {expected} matches total {total}",
            fields=fields,
        )
    return RuleResult(
        name="totals",
        passed=False,
        detail=f"expected total {expected} (subtotal {subtotal} + tax {tax}) but read {total}",
        fields=fields,
    )


def check_gst_rate(subtotal: Decimal | None, tax: Decimal | None) -> RuleResult:
    fields = ["subtotal", "tax"]
    absent = _missing("gst_rate", fields, subtotal=subtotal, tax=tax)
    if absent:
        return absent
    if subtotal == 0:
        return RuleResult(
            name="gst_rate", passed=False, detail="subtotal is zero", fields=fields
        )
    rate = tax / subtotal * 100
    nearest = min(_GST_RATES, key=lambda r: abs(rate - r))
    if nearest == 0:
        passed = tax == 0  # a small non-zero tax is a misread, not a 0% invoice
    else:
        passed = abs(rate - nearest) <= _GST_TOLERANCE_POINTS
    return RuleResult(
        name="gst_rate",
        passed=passed,
        detail=f"tax is {rate:.2f}% of subtotal"
        + (f" (matches {nearest}% slab)" if passed else " (no standard GST slab)"),
        fields=fields,
    )


def check_date(text: str | None, today: date) -> RuleResult:
    fields = ["date"]
    absent = _missing("date", fields, date=text)
    if absent:
        return absent
    candidate = text.strip()
    for fmt in _DATE_FORMATS if candidate.isascii() else ():  # strptime would accept non-ASCII digits
        try:
            parsed = datetime.strptime(candidate, fmt).date()
        except ValueError:
            continue
        if parsed > today:
            return RuleResult(
                name="date", passed=False, detail=f"{parsed} is in the future", fields=fields
            )
        return RuleResult(
            name="date", passed=True, detail=f"{parsed} is a valid past date", fields=fields
        )
    return RuleResult(
        name="date", passed=False, detail=f"{text!r} is not a valid date", fields=fields
    )


def check_gstin(text: str | None) -> RuleResult:
    fields = ["gstin"]
    absent = _missing("gstin", fields, gstin=text)
    if absent:
        return absent
    value = text.strip()
    if _GSTIN.fullmatch(value):
        if gstin_check_char(value[:14]) != value[14]:
            return RuleResult(
                name="gstin",
                passed=False,
                detail=f"{text!r} has the right format but fails the GSTIN check character",
                fields=fields,
            )
        return RuleResult(
            name="gstin",
            passed=True,
            detail="matches GSTIN format and check character",
            fields=fields,
        )
    return RuleResult(
        name="gstin", passed=False, detail=f"{text!r} is not a valid GSTIN format", fields=fields
    )


def present(field: str, texts: dict[str, str | None]) -> bool:
    """A usable reading exists: non-empty text, and for an amount, text that parses as an amount."""
    value = texts.get(field)
    if field in AMOUNT_FIELDS:
        return bool(value) and parse_amount(value) is not None
    return bool(value)


def run_rule(name: str, texts: dict[str, str | None], today: date) -> RuleResult:
    """Evaluate the named rule on field texts (amounts are parsed here). One implementation for everyone."""

    def amount(field: str) -> Decimal | None:
        value = texts.get(field)
        return parse_amount(value) if value else None

    if name == "totals":
        return check_totals(amount("subtotal"), amount("tax"), amount("total"))
    if name == "gst_rate":
        return check_gst_rate(amount("subtotal"), amount("tax"))
    if name == "date":
        return check_date(texts.get("date") or None, today)
    return check_gstin(texts.get("gstin") or None)


def parse_date(text: str | None) -> date | None:
    """The calendar date `text` writes in one of the accepted formats, else None (never a guess)."""
    candidate = (text or "").strip()
    if not candidate.isascii():  # strptime would accept non-ASCII digits
        return None
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(candidate, fmt).date()
        except ValueError:
            continue
    return None
