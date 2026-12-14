"""Amount parsing. Returns None rather than guessing when text is not a clean number."""

import re
from decimal import Decimal, InvalidOperation

_PREFIX = re.compile(r"^\s*(?:rs\.?|inr|₹)\s*", re.IGNORECASE)
_SUFFIX = re.compile(r"\s*/[-=]\s*$")
_NUMBER = re.compile(r"^\d+(?:\.\d+)?$")


def parse_amount(text: str) -> Decimal | None:
    cleaned = _SUFFIX.sub("", _PREFIX.sub("", text or ""))
    cleaned = cleaned.replace(",", "").replace(" ", "")
    if not _NUMBER.match(cleaned):
        return None
    try:
        return Decimal(cleaned)
    except InvalidOperation:
        return None
