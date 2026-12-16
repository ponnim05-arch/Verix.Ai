"""Small, safe parsing of the verification settings read from the environment.

`VERIX_RULES`: comma list of validation rules to run (default: all). A disabled rule is reported
as `not_applicable`, never `passed`. `VERIX_REQUIRED_FIELDS`: comma list of fields that must be
present (default: invoice_number,date,total). Names are case-insensitive; unknown names and
duplicates are ignored; a value with no known name falls back to the default, so a typo can never
silently switch every check off.
"""

import os
from collections.abc import Mapping

FIELDS = [
    "invoice_number", "date", "vendor_name", "vendor_address", "vendor_phone", "vendor_email", "gstin",
    "customer_name", "subtotal", "discount", "shipping", "tax_rate", "tax", "total",
]
# A record exists for these only when their label was found on the page; absence is not a failure.
OPTIONAL_FIELDS = ("discount", "shipping", "vendor_address", "vendor_phone", "vendor_email", "tax_rate")
RULE_NAMES = ("totals", "gst_rate", "date", "gstin", "required", "invoice_number")
DEFAULT_REQUIRED = ("invoice_number", "date", "total")


def _names(raw: str | None, known: tuple[str, ...] | list[str]) -> list[str]:
    seen: list[str] = []
    for part in (raw or "").split(","):
        name = part.strip().lower()
        if name in known and name not in seen:
            seen.append(name)
    return seen


def rules_from_env(env: Mapping[str, str] | None = None) -> frozenset[str]:
    env = os.environ if env is None else env
    return frozenset(_names(env.get("VERIX_RULES"), RULE_NAMES) or RULE_NAMES)


def required_fields_from_env(env: Mapping[str, str] | None = None) -> tuple[str, ...]:
    env = os.environ if env is None else env
    return tuple(_names(env.get("VERIX_REQUIRED_FIELDS"), FIELDS)) or DEFAULT_REQUIRED
