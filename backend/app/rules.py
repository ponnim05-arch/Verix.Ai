"""Cross-field validation rules. Each returns a RuleResult; missing input never passes."""

import re
from datetime import date, datetime
from decimal import Decimal

from app.extract import parse_rate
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
_GST_RATES = (0, 5, 12, 18, 28, 40)  # 12 and 28 ended on 22 Sep 2025 (older invoices print them); 40 began then
# Rates an invoice may print (the tax_rate check); 0.25 and 3 are the special precious-goods slabs.
PRINTED_RATES = (Decimal("0"), Decimal("0.25"), Decimal("3"), Decimal("5"), Decimal("12"), Decimal("18"), Decimal("28"), Decimal("40"))
_GST_TOLERANCE_POINTS = Decimal("0.5")
# Day before month first; month/day/year (US) only when the day-first reading is impossible ("02/26/2019").
_DATE_FORMATS = (
    "%d/%m/%Y", "%d-%m-%Y", "%Y-%m-%d", "%d %b %Y", "%d %B %Y", "%d-%b-%Y", "%b %d, %Y", "%B %d, %Y",
    "%m/%d/%Y", "%d.%m.%Y", "%Y/%m/%d", "%d-%B-%Y", "%d%b%Y", "%b %d %Y", "%B %d %Y",
    "%d/%m/%y", "%d-%m-%y", "%d.%m.%y", "%d-%b-%y", "%d %b %y", "%d-%B-%y",  # two-digit years last
)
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


def _read_date(text: str, fmt: str) -> date | None:
    try:
        day = datetime.strptime(text, fmt).date()
    except ValueError:
        return None
    # "28/09/20" may be 28/09/2026 cut short, so a two-digit 19 or 20 is not taken as a year
    return None if fmt.endswith("%y") and day.year in (2019, 2020) else day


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


def amounts_agree(expected: Decimal, printed: Decimal) -> bool:
    """A computed amount and the amount printed on the page agree: within a paisa (rounding to 0.01), or, when the
    printed amount is a whole number, within half a rupee (the grand total rounded to the nearest rupee). A larger
    gap, such as a units digit one off, is a misread and never agrees."""
    gap = abs(expected - printed)
    return gap <= Decimal("0.01") or (printed == printed.to_integral_value() and gap <= Decimal("0.50"))


def check_totals(
    subtotal: Decimal | None,
    discount: Decimal | None,
    shipping: Decimal | None,
    tax: Decimal | None,
    total: Decimal | None,
    inclusive: bool = False,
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
    if amounts_agree(expected, total):
        return RuleResult(name="totals", passed=True, detail=f"{parts} = {expected} matches total {total}", fields=fields)
    return RuleResult(name="totals", passed=False, detail=f"expected total {expected} ({parts}) but read {total}", fields=fields)


def check_tax_rate(rate: Decimal | None) -> RuleResult:
    """A printed tax rate is one of the standard slabs. Format only: it says nothing about the tax amount."""
    fields = ["tax_rate"]
    absent = _missing("tax_rate", fields, tax_rate=rate)
    if absent:
        return absent
    if rate in PRINTED_RATES:
        return RuleResult(name="tax_rate", passed=True, detail=f"{rate:g}% is a standard GST slab", fields=fields)
    return RuleResult(name="tax_rate", passed=False, detail=f"{rate:g}% is not a standard GST slab", fields=fields)


def check_gst_rate(
    subtotal: Decimal | None,
    tax: Decimal | None,
    discount: Decimal | None = None,
    inclusive: bool = False,
    printed: Decimal | None = None,
    shipping: Decimal | None = None,
) -> RuleResult:
    """Plausibility hint: tax over the taxable base is a standard GST slab or, when the page prints a rate
    (`printed`: 'Sales Tax 6.25%', 'VAT 20%'), that printed rate. The base is the subtotal less any discount (and,
    when prices include tax, less the tax itself). It can only fail a reading, never confirm one."""
    fields = ["subtotal", "tax"]
    absent = _missing("gst_rate", fields, subtotal=subtotal, tax=tax)
    if absent:
        return absent
    # Tax is charged on the discounted base, or (a common layout) on the subtotal before a discount that is taken off
    # afterwards: either base may carry the slab. The first base is the discounted one, so every older result stays.
    taken = tax if inclusive else Decimal(0)
    bases = [subtotal - (discount or Decimal(0)) - taken]
    if discount:
        bases.append(subtotal - taken)
    if shipping:  # delivery billed by the seller is taxed with the goods
        bases.append(bases[0] + shipping)
    if bases[0] == 0:
        return RuleResult(
            name="gst_rate", passed=False, detail="subtotal is zero", fields=fields
        )
    verdicts = []
    for base in (b for b in bases if b != 0):
        rate = tax / base * 100
        if printed is not None and printed > 0 and abs(rate - printed) <= _GST_TOLERANCE_POINTS:
            return RuleResult(
                name="gst_rate", passed=True,
                detail=f"tax is {rate:.2f}% of subtotal (matches the printed {printed:g}%)", fields=fields,
            )
        nearest = min(_GST_RATES, key=lambda r: abs(rate - r))
        if nearest == 0:
            passed = tax == 0  # a small non-zero tax is a misread, not a 0% invoice
        else:
            passed = abs(rate - nearest) <= _GST_TOLERANCE_POINTS
        verdicts.append((passed, rate, nearest))
    passed, rate, nearest = next((v for v in verdicts if v[0]), verdicts[0])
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
        parsed = _read_date(candidate, fmt)
        if parsed is None:
            continue
        if parsed > today:
            return RuleResult(
                name="date", passed=False, detail=f"{parsed} is in the future", fields=fields
            )
        note = ""
        if fmt == "%d/%m/%Y":
            try:
                other = datetime.strptime(candidate, "%m/%d/%Y").date()
            except ValueError:
                other = parsed
            if other != parsed:
                note = f" (day/month order is ambiguous: read day first; month first would be {other})"
        return RuleResult(
            name="date", passed=True, detail=f"{parsed} is a valid past date{note}", fields=fields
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
    With tax-inclusive prices, or no "tax" key (a bill that prints no tax), the totals check does not read the tax."""
    no_tax = name == "totals" and (inclusive or "tax" not in texts)
    fixed = tuple(f for f in RULE_INPUTS[name] if not (no_tax and f == "tax"))
    return fixed + tuple(f for f in OPTIONAL_INPUTS.get(name, ()) if f in texts)


def rule_applies(name: str, texts: dict[str, str | None]) -> bool:
    """A page that prints no GST word has no GSTIN record, and one that prints no tax has no tax record: nothing to check."""
    return {"gstin": "gstin", "gst_rate": "tax"}.get(name, "") in ("", *texts)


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
        tax = amount("tax") if "tax" in texts else Decimal(0)  # no key: the page prints no tax
        return check_totals(amount("subtotal"), discount, shipping, tax, amount("total"), inclusive)
    if name == "gst_rate":
        discount, bad_discount = optional("discount")
        if bad_discount:
            return RuleResult(
                name="gst_rate", passed=False, detail="missing input: discount", fields=["subtotal", "tax"]
            )
        printed = parse_rate(texts.get("tax_rate"))
        return check_gst_rate(
            amount("subtotal"), amount("tax"), discount, inclusive, Decimal(f"{printed:g}") if printed is not None else None,
            amount("shipping"),
        )
    if name == "date":
        return check_date(texts.get("date") or None, today)
    return check_gstin(texts.get("gstin") or None)


def parse_date(text: str | None) -> date | None:
    """The calendar date `text` writes in one of the accepted formats, else None (never a guess)."""
    candidate = (text or "").strip()
    if not candidate.isascii():  # strptime would accept non-ASCII digits
        return None
    for fmt in _DATE_FORMATS:
        if (day := _read_date(candidate, fmt)) is not None:
            return day
    return None



def check_rate_consistency(
    rate: Decimal | None,
    *,
    subtotal: Decimal | None = None,
    tax: Decimal | None = None,
    total: Decimal | None = None,
    discount: Decimal | None = None,
    shipping: Decimal | None = None,
    inclusive: bool = False,
) -> RuleResult:
    """The printed tax rate independently supports two printed amounts (a confirming rule, unlike the gst_rate hint).

    It is used only where the totals check cannot run (no readable subtotal, tax or total: a receipt prints no
    subtotal) and never when the totals check runs and fails. The caller passes the rate only when the printed
    rate itself passed `check_tax_rate`, and exactly two of subtotal, tax, total. With the taxable base
    B = subtotal - discount and shipping untaxed:

    - tax and total (a receipt): tax == (total - shipping) * r / (100 + r), the same as
      tax == (total - shipping - tax) * r / 100 for prices without tax and tax-inclusive totals alike;
    - subtotal and tax: tax == B * r / 100 (inclusive prices: B * r / (100 + r));
    - subtotal and total (prices without tax): total == B * (100 + r) / 100 + shipping.

    Each agreeing as in the totals check (`amounts_agree`). A pass confirms both amounts: two numbers read from the
    page agree through a third printed number. A missing amount never passes.
    """
    given = {name: value for name, value in (("subtotal", subtotal), ("tax", tax), ("total", total)) if value is not None}
    fields = list(given)
    if rate is None:
        return RuleResult(name="rate_consistency", passed=False, detail="missing input: tax_rate", fields=fields)
    if len(given) != 2:
        return RuleResult(name="rate_consistency", passed=False, detail="missing input: two of subtotal, tax, total", fields=fields)
    off, ship = discount or Decimal(0), shipping or Decimal(0)
    if subtotal is None:
        expected, actual, what = (total - ship) * rate / (100 + rate), tax, f"tax at {rate:g}% inside total {total}"
    elif total is None:
        base = subtotal - off
        expected = base * rate / ((100 + rate) if inclusive else 100)
        actual, what = tax, f"tax at {rate:g}% of {base}"
    elif inclusive:  # prices include tax: the rate says nothing about subtotal against total
        return RuleResult(name="rate_consistency", passed=False, detail="missing input: tax", fields=fields)
    else:
        base = subtotal - off
        expected, actual, what = base * (100 + rate) / 100 + ship, total, f"total of {base} plus {rate:g}% tax"
    expected = expected.quantize(Decimal("0.01"))
    passed = amounts_agree(expected, actual)
    verdict = "matches" if passed else "does not match"
    return RuleResult(
        name="rate_consistency", passed=passed,
        detail=f"{what} is {expected}, which {verdict} the printed {actual}", fields=fields,
    )


def rate_consistency_rule(
    field: str, texts: dict[str, str | None], rate: str | None, inclusive: bool = False
) -> RuleResult | None:
    """`check_rate_consistency` for `field` on these readings, or None when it does not apply.

    `rate` is the printed rate text, given only when it was verified. Pairs, in order of preference: tax with
    the subtotal (else the total); subtotal with the tax (else the total); total with the tax (else the subtotal).
    A printed discount or shipping line that cannot be read makes it fail on a missing input.
    """
    if field not in ("subtotal", "tax", "total") or not rate or not present(field, texts):
        return None
    number = parse_rate(rate)
    if number is None:
        return None
    partners = {"tax": ("subtotal", "total"), "subtotal": ("tax", "total"), "total": ("tax", "subtotal")}[field]
    partner = next((p for p in partners if present(p, texts)), None)
    if partner is None:
        return None
    for optional in ("discount", "shipping"):
        if optional in texts and not present(optional, texts):
            return RuleResult(name="rate_consistency", passed=False, detail=f"missing input: {optional}", fields=[field, partner])

    def amount(name: str) -> Decimal | None:
        return parse_amount(texts[name]) if name in texts and texts[name] else None

    pair = {field: amount(field), partner: amount(partner)}
    return check_rate_consistency(
        Decimal(f"{number:g}"), discount=amount("discount"), shipping=amount("shipping"), inclusive=inclusive, **pair,
    )


# --- the text fields no cross-field rule checks ------------------------------------------------------------------
# Characters OCR prints for a glyph it could not read (and stray marks no invoice text holds): a reading with one is
# not a reading of the field. A name may hold . , & ( ) - ' / and the like; never these.
UNREAD_GLYPHS = frozenset("?|~`^{}[]\\<>")
# The invoice number is the one such field with a real format: letters, digits and - / . # _ in tokens separated by
# single spaces (never next to a separator), 3 to 40 characters, at least one digit.
_INVOICE_TOKEN = r"[A-Za-z0-9#/._-]+"
_INVOICE_NUMBER = re.compile(rf"{_INVOICE_TOKEN}(?: {_INVOICE_TOKEN})*", re.ASCII)
FORMAT_FIELDS = frozenset({"invoice_number"})


def text_problem(field: str, value: str) -> str | None:
    """Why `value` cannot be a reading of the text field `field` (an unread glyph, a control character, or for the
    invoice number a broken format), or None when it is well formed."""
    bad = sorted({c for c in value if c in UNREAD_GLYPHS or ord(c) < 32 or ord(c) == 127})
    if bad:
        return "it holds an unread glyph (" + " ".join(repr(c) for c in bad) + ")"
    if field != "invoice_number":
        return None
    if not 3 <= len(value) <= 40:
        return f"it has {len(value)} characters (3 to 40 expected)"
    if not any(c.isdigit() for c in value):
        return "it has no digit"
    if not _INVOICE_NUMBER.fullmatch(value) or re.search(r"[-/.] | [-/.]", value):
        return "it holds characters an invoice number does not (letters, digits, - / . # _ and single spaces only)"
    return None
