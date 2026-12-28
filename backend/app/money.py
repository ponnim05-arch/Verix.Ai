"""Amount parsing. Returns None rather than guessing when text is not a clean number."""

import re
from decimal import Decimal, InvalidOperation

# A currency written before the amount: rupees, dollars, euros, pounds (symbol or code).
CURRENCY = r"(?:rs\.?|inr|usd|eur|gbp|rm|myr|₹|\$|€|£)"
# Tesseract cannot read the rupee sign: it comes back as % & © ® * = ¢ ¥ (a label's colon may also stay on the value).
# Such a glyph, or a colon, in front of the number stands for the currency; the digits are never touched.
_STRAY = r"[:;%&©®*=¢¥~#]"
_PREFIX = re.compile(rf"^\s*(?:{_STRAY}\s*)*(?:{CURRENCY}\s*)?(?:{_STRAY}\s*)*", re.IGNORECASE)
_SUFFIX = re.compile(r"\s*(?:/[-=]|€|EUR)\s*$")
# Digits are ASCII only, and commas must be real digit grouping: Western (1,234,567) or Indian
# (12,34,567). A comma anywhere else (a decimal point read as a comma, stray commas) is a
# misread, so the text is rejected instead of being turned into a different number.
_NUMBER = re.compile(
    r"^(?:[0-9]{1,3}(?:,[0-9]{3})+|[0-9]{1,2}(?:,[0-9]{2})+,[0-9]{3}|[0-9]+)(?:\.[0-9]{1,2})?$"
)


# European style: dots group the thousands, the comma is the decimal point, always with two decimals ("1.234,56").
# OCR turning 174.00 into "174,00" gives the same number. Any other comma is still a misread.
_COMMA_DECIMAL = re.compile(r"^(?:[0-9]{1,3}(?:\.[0-9]{3})+|[0-9]+),[0-9]{2}$")


def parse_amount(text: str) -> Decimal | None:
    cleaned = _SUFFIX.sub("", _PREFIX.sub("", text or ""))
    cleaned = cleaned.replace(" ", "")
    if _COMMA_DECIMAL.match(cleaned):
        cleaned = cleaned.replace(".", "").replace(",", ".")
    elif not _NUMBER.match(cleaned):
        return None
    try:
        return Decimal(cleaned.replace(",", ""))
    except InvalidOperation:
        return None


def format_amount(amount: Decimal) -> str:
    """The canonical text of a calculated amount: two decimals, Western digit grouping ("1,180.00"). parse_amount reads it back."""
    return f"{amount:,.2f}"
