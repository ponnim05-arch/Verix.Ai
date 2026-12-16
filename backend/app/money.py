"""Amount parsing. Returns None rather than guessing when text is not a clean number."""

import re
from decimal import Decimal, InvalidOperation

_PREFIX = re.compile(r"^\s*(?:rs\.?|inr|₹)\s*", re.IGNORECASE)
_SUFFIX = re.compile(r"\s*/[-=]\s*$")
# Digits are ASCII only, and commas must be real digit grouping: Western (1,234,567) or Indian
# (12,34,567). A comma anywhere else (a decimal point read as a comma, stray commas) is a
# misread, so the text is rejected instead of being turned into a different number.
_NUMBER = re.compile(
    r"^(?:[0-9]{1,3}(?:,[0-9]{3})+|[0-9]{1,2}(?:,[0-9]{2})+,[0-9]{3}|[0-9]+)(?:\.[0-9]{1,2})?$"
)


def parse_amount(text: str) -> Decimal | None:
    cleaned = _SUFFIX.sub("", _PREFIX.sub("", text or ""))
    cleaned = cleaned.replace(" ", "")
    if not _NUMBER.match(cleaned):
        return None
    try:
        return Decimal(cleaned.replace(",", ""))
    except InvalidOperation:
        return None


def format_amount(amount: Decimal) -> str:
    """The canonical text of a calculated amount: two decimals, Western digit grouping ("1,180.00"). parse_amount reads it back."""
    return f"{amount:,.2f}"
