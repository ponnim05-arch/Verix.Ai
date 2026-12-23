"""The business side: what a report needs from each document, and the reports themselves. Pure functions, no AI.

`facts` is taken from a document's result at every write and stored encrypted next to it, so a report reads a few
hundred bytes per document instead of its whole result.
"""

from dataclasses import dataclass

from app.money import parse_amount
from app.rules import parse_date


@dataclass(frozen=True)
class Entry:
    """One stored document as the business part sees it. A value VERIX did not accept is None."""

    id: str
    filename: str
    created_at: str
    processing: str
    section: str | None = None  # "sale" | "purchase"; None = the person has not said
    kind: str = "invoice"
    currency: str | None = None
    content_hash: str | None = None
    number: str | None = None
    date: str | None = None  # ISO
    seller: str | None = None
    seller_gstin: str | None = None
    buyer: str | None = None
    tax: str | None = None  # plain decimal text; "0" = the page prints no tax
    total: str | None = None


def facts(result: dict) -> dict:
    """The Entry fields of a stored result (a DocumentResult as plain data)."""
    fields = {f["field"]: f.get("final_value") for f in result.get("fields") or []}

    def amount(name: str) -> str | None:
        value = parse_amount(fields.get(name) or "")
        return None if value is None else str(value)

    day = parse_date(fields.get("date"))
    return {
        **{name: result.get(name) for name in ("section", "currency", "content_hash")},
        "kind": result.get("kind") or "invoice",
        "number": fields.get("invoice_number"),
        "date": day.isoformat() if day else None,
        "seller": fields.get("vendor_name"),
        "seller_gstin": fields.get("gstin"),
        "buyer": fields.get("customer_name"),
        "tax": amount("tax") if "tax" in fields or not fields else "0",
        "total": amount("total"),
    }
