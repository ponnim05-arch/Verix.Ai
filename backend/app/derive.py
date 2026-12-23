"""Calculate a missing amount from other amounts of the same document.

The caller passes ONLY values whose status is verified or healed. A derived value is never verified by
the equation that produced it, so the caller stores it as `derived` with the formula and inputs below.
`discount` and `shipping` are inputs like any other: a caller that knows the page prints no such line
passes "0.00" for it; a key that is missing (or None) is an unknown, and the answer is then None.
The tax rate is the one standard GST slab that reproduces the printed tax on the subtotal (before or after the
discount); no slab, or more than one, is None.
Dates, text and the GSTIN are never derived. The tax comes from the printed amounts (total - subtotal + discount
- shipping) when they are given, else from the printed rate; when both are given and differ by more than 1.00 the
answer is ambiguous and None.
"""

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

from .extract import parse_rate
from .money import format_amount, parse_amount
from .rules import PRINTED_RATES, amounts_agree


AGREEMENT = Decimal("1.00")  # two formulas agree within this (the totals check's tolerance)


@dataclass(frozen=True)
class Derived:
    value: str
    formula: str
    inputs: dict[str, str]


def _amount(text: str | None) -> Decimal | None:
    return parse_amount(text) if text else None


def _rate(text: str | None) -> Decimal | None:
    """A printed rate: "18%", "9% 9%" (CGST + SGST) or a bare "18"."""
    if not text:
        return None
    found = parse_rate(text)
    if found is not None:
        return Decimal(str(found))
    return _amount(text)


def _derive_rate(values: dict[str, str | None], inclusive: bool) -> Derived | None:
    tax, subtotal, discount = (_amount(values.get(n)) for n in ("tax", "subtotal", "discount"))
    if tax is None or subtotal is None or discount is None:
        return None
    found: dict[Decimal, tuple[str, tuple[str, ...]]] = {}
    for label, base, names in (
        ("subtotal", subtotal, ("tax", "subtotal")),
        ("(subtotal - discount)", subtotal - discount, ("tax", "subtotal", "discount")),
    ):
        if base <= 0:
            continue
        for slab in PRINTED_RATES:
            expected = base * slab / (100 + slab if inclusive else 100)
            if amounts_agree(expected.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP), tax):
                divisor = f"({label} - tax)" if inclusive else label
                found.setdefault(slab, (f"tax_rate = tax / {divisor} * 100", names))
    if len(found) != 1:  # 9% (CGST alone), 17% or two possible slabs: not certain, so no value
        return None
    slab, (formula, names) = next(iter(found.items()))
    return Derived(f"{slab:g}%", formula, {n: values[n] for n in names})  # type: ignore[misc]


def derive(field: str, values: dict[str, str | None], *, inclusive: bool = False) -> Derived | None:
    def read(name: str) -> Decimal | None:
        return (_rate if name == "tax_rate" else _amount)(values.get(name))

    def build(formula: str, names: tuple[str, ...], compute) -> Derived | None:
        numbers = {n: read(n) for n in names}
        if any(v is None for v in numbers.values()):
            return None
        result = compute(**numbers)
        if result is None or result < 0:
            return None
        result = result.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        return Derived(format_amount(result), formula, {n: values[n] for n in names})  # type: ignore[misc]

    if field == "tax_rate":
        return _derive_rate(values, inclusive)
    if field == "total" and inclusive:
        return build("total = subtotal - discount + shipping", ("subtotal", "discount", "shipping"),
                     lambda subtotal, discount, shipping: subtotal - discount + shipping)
    if field == "total":
        return build("total = subtotal - discount + shipping + tax", ("subtotal", "discount", "shipping", "tax"),
                     lambda subtotal, discount, shipping, tax: subtotal - discount + shipping + tax)
    if field == "tax" and inclusive:
        return build("tax = total * tax_rate / (100 + tax_rate)", ("total", "tax_rate"),
                     lambda total, tax_rate: total * tax_rate / (100 + tax_rate))
    if field == "tax":
        by_total = build("tax = total - subtotal + discount - shipping", ("total", "subtotal", "discount", "shipping"),
                         lambda total, subtotal, discount, shipping: total - subtotal + discount - shipping)
        by_rate = build("tax = (subtotal - discount) * tax_rate / 100", ("subtotal", "discount", "tax_rate"),
                        lambda subtotal, discount, tax_rate: (subtotal - discount) * tax_rate / 100)
        if read("shipping"):  # delivery may or may not be taxed with the goods: the rate alone gives two answers
            by_rate = None
        if by_total and by_rate and abs(parse_amount(by_total.value) - parse_amount(by_rate.value)) > AGREEMENT:
            return None  # the printed amounts and the printed rate give two answers: no single value
        return by_total or by_rate
    if field == "subtotal" and inclusive:
        return build("subtotal = total + discount - shipping", ("total", "discount", "shipping"),
                     lambda total, discount, shipping: total + discount - shipping)
    if field == "subtotal":
        return build("subtotal = total - tax + discount - shipping", ("total", "tax", "discount", "shipping"),
                     lambda total, tax, discount, shipping: total - tax + discount - shipping)
    return None
