"""Fill a vendor/customer detail from earlier documents of the SAME workspace.

Only values with status `verified` (read directly) in earlier documents are evidence; `healed`,
`derived` and `from_history` values never are (`load_history` drops them). Only the six fields in
`FILLABLE` may be filled, never an invoice number, date, amount, quantity or rate.

Matching an earlier document to the current one (`docs` are newest first):
- tax_id: the current GSTIN is clearly read and equals the document's GSTIN. One such document is enough.
- name_address / name_phone: the normalised vendor name is equal AND the address (or phone) is equal after
  normalising; at least TWO matching documents must carry the field. A document whose GSTIN differs from a
  clearly read current GSTIN never matches (same name, different company), and two deciding documents whose own
  GSTINs differ never fill (two companies with the same name).
In both cases the NEWEST TWO matching documents that carry the field decide: if they agree the newest value
is the fill (so a changed address is picked up once two documents show it), if they disagree there is no fill.

The current document's `current` dict holds what it read; a value is "unclear" when it is None, empty or has a
`?` (an unreadable character, see `fits`), otherwise "clearly read". A clearly read value always wins: if it
differs from the history value the answer is None, if it agrees the history value is returned (it corroborates).
An unclear value only restricts the candidate to values that `fits` its visible characters. An unclear
identifying field is simply not used to match.

When the field being filled is itself an identifier it is left out of the matching and the others are used:
- gstin: matched by name AND (address or phone), >= 2 documents.
- vendor_name: matched by the GSTIN (1 document), else by phone AND address together (>= 2 documents). Without a
  name there is one fewer identifier, so two independent ones must agree. Reported as rule "name_address".
- vendor_address / vendor_phone: the other of the two is the second identifier next to the name.
"""

from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

from .schema import FieldStatus

if TYPE_CHECKING:  # db imports business, which uses normalise_name from here
    from .db import Store

FILLABLE = ("vendor_name", "vendor_address", "vendor_phone", "vendor_email", "gstin", "customer_name")
_NOISE = {"pvt", "private", "ltd", "limited", "llp", "inc", "co", "company"}


@dataclass(frozen=True)
class HistoryDoc:
    doc_id: str
    fields: dict[str, str]  # only `verified` values of one earlier document


@dataclass(frozen=True)
class HistoryFill:
    value: str
    source_documents: list[str]
    rule: Literal["tax_id", "name_address", "name_phone"]


def _words(text: str) -> list[str]:
    return "".join(c.lower() if c.isalnum() else " " for c in text).split()


def normalise_name(s: str) -> str:
    """Lower case, no punctuation, no pvt/private/ltd/limited/llp/inc/co/company, single spaces."""
    return " ".join(w for w in _words(s) if w not in _NOISE)


def fits(partial: str, candidate: str) -> bool:
    """True when `candidate` has the same length as `partial` and agrees on every character except at a `?`."""
    return len(partial) == len(candidate) and all(p in ("?", c) for p, c in zip(partial, candidate))


def _digits(text: str) -> str:
    return "".join(c for c in text if c in "0123456789")


def _fold(field: str, value: str) -> str:
    """The form in which two values of one field are compared. Keeps `?` so an unclear value can be `fits`-matched."""
    if field == "gstin":
        return "".join(value.split()).upper()
    if field == "vendor_email":
        return value.strip().lower()
    if field == "vendor_phone":
        return "".join(c for c in value if c.isdigit() or c == "?")
    tokens = "".join(c.lower() if c.isalnum() or c == "?" else " " for c in value).split()
    if field in ("vendor_name", "customer_name"):
        tokens = [t for t in tokens if t not in _NOISE]
    return "".join(tokens)


def _clear(value: str | None) -> bool:
    return bool(value and value.strip() and "?" not in value)


def _same(field: str, a: str | None, b: str | None) -> bool:
    """Both clearly read and equal once folded. Phones compare their last ten digits (a country code may differ)."""
    if not (_clear(a) and _clear(b)):
        return False
    x, y = _fold(field, a), _fold(field, b)  # type: ignore[arg-type]
    if field == "vendor_phone":
        x, y = x[-10:], y[-10:]
    return x != "" and x == y


def _decide(field: str, matching: list[tuple[HistoryDoc, str]], needed: int) -> tuple[str, list[str], str] | None:
    """The newest two matching documents that carry `field` decide. None if fewer than `needed` or they disagree."""
    carrying = [(d, rule) for d, rule in matching if (d.fields.get(field) or "").strip()]
    if len(carrying) < needed:
        return None
    newest = carrying[:2]
    if len(newest) == 2 and not _same(field, newest[0][0].fields[field], newest[1][0].fields[field]):
        return None
    return newest[0][0].fields[field], [d.doc_id for d, _ in newest], newest[0][1]


def lookup(docs: list[HistoryDoc], current: dict[str, str | None], field: str) -> HistoryFill | None:
    if field not in FILLABLE or not docs:
        return None
    gstin = current.get("gstin")

    def same_company(d: HistoryDoc) -> bool:
        """False only when both GSTINs are known and differ."""
        theirs = d.fields.get("gstin")
        return not (field != "gstin" and _clear(gstin) and theirs and not _same("gstin", gstin, theirs))

    def name_rule(d: HistoryDoc) -> str | None:
        if not same_company(d):
            return None
        if field == "vendor_name":  # no name to match on: phone AND address must both agree
            both = all(_same(f, current.get(f), d.fields.get(f)) for f in ("vendor_phone", "vendor_address"))
            return "name_address" if both else None
        if not _same("vendor_name", current.get("vendor_name"), d.fields.get("vendor_name")):
            return None
        if field != "vendor_address" and _same("vendor_address", current.get("vendor_address"), d.fields.get("vendor_address")):
            return "name_address"
        if field != "vendor_phone" and _same("vendor_phone", current.get("vendor_phone"), d.fields.get("vendor_phone")):
            return "name_phone"
        return None

    decided = None
    if field != "gstin" and _clear(gstin):
        by_gstin = [(d, "tax_id") for d in docs if _same("gstin", gstin, d.fields.get("gstin"))]
        decided = _decide(field, by_gstin, 1)
        if decided is None and any((d.fields.get(field) or "").strip() for d, _ in by_gstin):
            return None  # documents of this GSTIN disagree: no weaker rule may override them
    if decided is None:
        by_name = [(d, rule) for d in docs if (rule := name_rule(d))]
        decided = _decide(field, by_name, 2)
        if decided is not None and field != "gstin":
            ids = set(decided[1])
            known = {_fold("gstin", g) for d, _ in by_name if d.doc_id in ids and _clear(g := d.fields.get("gstin"))}
            if len(known) > 1:
                return None  # the deciding documents are two companies with the same name: no fill
    if decided is None:
        return None
    value, sources, rule = decided
    read = current.get(field)
    if read and read.strip():
        if "?" in read:
            if not fits(_fold(field, read), _fold(field, value)):
                return None
        elif not _same(field, read, value):
            return None
    return HistoryFill(value, sources, rule)  # type: ignore[arg-type]


def load_history(store: "Store", workspace: str, exclude_id: str, limit: int) -> list[HistoryDoc]:
    """Verified fields of the newest `limit` documents of THIS workspace, newest first. A row that fails to load is skipped."""
    docs: list[HistoryDoc] = []
    for summary in [s for s in store.list(workspace) if s.id != exclude_id][: max(limit, 0)]:
        try:
            result = store.get(workspace, summary.id)
        except Exception:  # a corrupt or undecryptable row must not stop healing the current document
            continue
        if result is None:
            continue
        fields = {
            r.field: r.final_value
            for r in result.fields
            if r.status == FieldStatus.VERIFIED and r.final_value and r.final_value.strip()
        }
        docs.append(HistoryDoc(summary.id, fields))
    return docs
