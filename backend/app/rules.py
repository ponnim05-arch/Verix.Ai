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
# Optional inputs of a rule: they take part only when the document prints that label (the key is in `texts`).
OPTIONAL_INPUTS: dict[str, tuple[str, ...]] = {"totals": ("discount", "shipping"), "gst_rate": ("discount",)}
AMOUNT_FIELDS = {"subtotal", "tax", "total", "discount", "shipping"}
_GST_RATES = (0, 5, 12, 18, 28)
# Rates an invoice may print (the tax_rate check); 0.25 and 3 are the special precious-goods slabs.
_PRINTED_RATES = (Decimal("0"), Decimal("0.25"), Decimal("3"), Decimal("5"), Decimal("12"), Decimal("18"), Decimal("28"))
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
    discount: Decimal | None,
    shipping: Decimal | None,
    tax: Decimal | None,
    total: Decimal | None,
    inclusive: bool = False,
    tolerance: Decimal = Decimal("1.00"),
) -> RuleResult:
    """total == subtotal - discount + shipping + tax (inclusive prices: the tax is already inside the subtotal).

    `discount` and `shipping` are None when the document prints no such line (they count as 0); the caller
    passes a value only for a line that was printed. An unreadable printed line must not reach here as None:
    run_rule reports it as a missing input instead.
    """
    fields = ["subtotal", "tax", "total"]
    absent = _missing("totals", fields, subtotal=subtotal, total=total, **({} if inclusive else {"tax": tax}))
    if absent:
        return absent
    off, ship = discount or Decimal(0), shipping or Decimal(0)
    expected = subtotal - off + ship + (Decimal(0) if inclusive else tax)
    parts = f"subtotal {subtotal}" + (f" - discount {off}" if discount is not None else "")
    parts += f" + shipping {ship}" if shipping is not None else ""
    parts += " (tax included)" if inclusive else f" + tax {tax}"
    if abs(expected - total) <= tolerance:
        return RuleResult(name="totals", passed=True, detail=f"{parts} = {expected} matches total {total}", fields=fields)
    return RuleResult(name="totals", passed=False, detail=f"expected total {expected} ({parts}) but read {total}", fields=fields)


def check_tax_rate(rate: Decimal | None) -> RuleResult:
    """A printed tax rate is one of the standard slabs. Format only: it says nothing about the tax amount."""
    fields = ["tax_rate"]
    absent = _missing("tax_rate", fields, tax_rate=rate)
    if absent:
        return absent
    if rate in _PRINTED_RATES:
        return RuleResult(name="tax_rate", passed=True, detail=f"{rate:g}% is a standard GST slab", fields=fields)
    return RuleResult(name="tax_rate", passed=False, detail=f"{rate:g}% is not a standard GST slab", fields=fields)


def check_gst_rate(
    subtotal: Decimal | None,
    tax: Decimal | None,
    discount: Decimal | None = None,
    inclusive: bool = False,
) -> RuleResult:
    """Plausibility hint: tax over the taxable base is a standard slab. The base is the subtotal less any
    discount (and, when prices include tax, less the tax itself)."""
    fields = ["subtotal", "tax"]
    absent = _missing("gst_rate", fields, subtotal=subtotal, tax=tax)
    if absent:
        return absent
    base = subtotal - (discount or Decimal(0)) - (tax if inclusive else Decimal(0))
    if base == 0:
        return RuleResult(
            name="gst_rate", passed=False, detail="subtotal is zero", fields=fields
        )
    rate = tax / base * 100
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


def rule_inputs(name: str, texts: dict[str, str | None], inclusive: bool = False) -> tuple[str, ...]:
    """The fields a rule reads on this document: its fixed inputs plus the optional ones the page printed.
    With tax-inclusive prices the totals check does not read the tax (so it never confirms it)."""
    fixed = tuple(f for f in RULE_INPUTS[name] if not (inclusive and name == "totals" and f == "tax"))
    return fixed + tuple(f for f in OPTIONAL_INPUTS.get(name, ()) if f in texts)


def run_rule(
    name: str, texts: dict[str, str | None], today: date, *, inclusive: bool = False
) -> RuleResult:
    """Evaluate the named rule on field texts (amounts are parsed here). One implementation for everyone.

    A key in `texts` means the document printed that label: an unreadable discount or shipping line
    (None or unparseable) makes the totals check fail on a missing input rather than count as 0.
    """

    def amount(field: str) -> Decimal | None:
        value = texts.get(field)
        return parse_amount(value) if value else None

    def optional(field: str) -> tuple[Decimal | None, bool]:
        """(value, unreadable): absent label -> (None, False); printed but unreadable -> (None, True)."""
        if field not in texts:
            return None, False
        value = amount(field)
        return value, value is None

    if name == "totals":
        discount, bad_discount = optional("discount")
        shipping, bad_shipping = optional("shipping")
        unreadable = [f for f, bad in (("discount", bad_discount), ("shipping", bad_shipping)) if bad]
        if unreadable:
            return RuleResult(
                name="totals", passed=False, detail="missing input: " + ", ".join(unreadable),
                fields=["subtotal", "tax", "total"],
            )
        return check_totals(amount("subtotal"), discount, shipping, amount("tax"), amount("total"), inclusive)
    if name == "gst_rate":
        discount, bad_discount = optional("discount")
        if bad_discount:
            return RuleResult(
                name="gst_rate", passed=False, detail="missing input: discount", fields=["subtotal", "tax"]
            )
        return check_gst_rate(amount("subtotal"), amount("tax"), discount, inclusive)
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
