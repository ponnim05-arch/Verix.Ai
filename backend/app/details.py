"""More of what an Indian invoice prints: the buyer's GSTIN and address, due date, CGST / SGST / IGST, the amount in words,
bank details. They stand beside the 14 main fields and never change them.

Every detail keeps what was read first (`original_value`) apart from the accepted `value`. It is `confirmed` only when
something besides the reading itself proves it (a check character, a sum, a second reading); otherwise it is `unsure` and
shown as such. A detail that is not printed has no entry: nothing is filled in.
"""

import re
from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal

from app.extract import BLOCK_GAP, Candidate, _group_lines, _height, _run, _token, _union, address_under
from app.money import parse_amount
from app.ocr import Word
from app.refine import Lines, _blocks, _GSTIN, _GSTIN_LIKE, _places, _side, _under, amount_in, date_in
from app.rules import check_gstin, parse_date
from app.schema import Detail, DocumentResult, FieldStatus, Source
from app.wording import NUMBER_WORDS, amount_in_words

CLEAR = 0.85  # the reading confidence the main fields need when no rule checks them
LABELS = {
    "customer_gstin": "Buyer's GSTIN", "customer_address": "Buyer's address", "due_date": "Due date", "cgst": "CGST", "sgst": "SGST",
    "igst": "IGST", "amount_in_words": "Amount in words", "bank_name": "Bank", "bank_account": "Bank account", "ifsc": "IFSC",
}
_IFSC = re.compile(r"(?<![A-Z0-9])[A-Z]{4}0[A-Z0-9]{6}(?![A-Z0-9])")
_ACCOUNT = re.compile(r"\d{9,18}")


@dataclass(frozen=True)
class Read:
    """One reading of the whole page: `name` says in plain words which."""

    name: str
    words: list[Word]


@dataclass
class _Page:
    name: str
    lines: Lines
    tokens: list[list[str]]
    blocks: list


Proof = Callable[[str], str | None]  # the accepted value -> why it is right, or None


# --- finding ---------------------------------------------------------------------------------------------------------

def _customer_gstin(page: _Page) -> list[Candidate]:
    """GSTINs in the buyer's block; without such a block, the second different one of the page."""
    found = []
    for line in page.lines:
        for word in line:
            text = re.sub(r"GSTIN|UIN", " ", re.sub(r"[^0-9A-Z]", " ", word.text.upper()))
            if m := _GSTIN.search(text) or _GSTIN_LIKE.search(text):
                found.append((Candidate("customer_gstin", m.group(0), word.conf, word.bbox), _side(word, page.blocks)))
    buyers = [c for c, side in found if side == "buyer"]
    others = [c for c, _ in found if c.text != found[0][0].text]
    return buyers[:1] or others[:1]


_BUYER_LABELS = (("bill", "to"), ("billed", "to"), ("sold", "to"), ("buyer",), ("customer",), ("consignee",), ("to",), ("ship", "to"))


def _customer_address(page: _Page) -> list[Candidate]:
    """The address lines under the buyer's name, read in the buyer's column only."""
    for side, label in page.blocks:
        if side != "buyer":
            continue
        left, height = label.bbox[0], _height(label)
        column = []
        for line in page.lines:
            inside = [w for w in line if w.bbox[0] >= left - height and w.bbox[1] >= label.bbox[1] - height and w.bbox[1] <= label.bbox[3] + 9 * height]
            if inside and inside[0].bbox[0] - left <= 8 * height:
                column.append(_run(inside, height))
        while column and all(_token(w) in ("bill", "billed", "to", "buyer", "ship", "sold", "customer", "consignee", "details", "of", "address", "")
                             for w in column[0]):
            column = column[1:]
        if len(column) >= 2 and (address := address_under(column, 0)) is not None:
            return [address]
    return []


def _due_date(page: _Page) -> list[Candidate]:
    labels = (("due", "date"), ("payment", "due", "date"), ("due", "on"), ("payment", "due"), ("due", "by"), ("pay", "by"))
    for line, toks in zip(page.lines, page.tokens):
        for label in labels:
            for at in _places(toks, label):
                if (value := date_in(line[at + len(label):][:6])) is not None:
                    return [value]
    value = _under(page.lines, page.tokens, labels, date_in)
    return [value] if value else []


def _tax_part(names: tuple[str, ...], page: _Page) -> list[Candidate]:
    """The amount on each line that starts with the tax's name, and their sum when a page lists one per rate."""
    parts = []
    for line, toks in zip(page.lines, page.tokens):
        at = next((i for i, t in enumerate(toks[:4]) if t in names), None)
        if at is None or sum(t in ("cgst", "sgst", "utgst", "igst") for t in toks) > 1:
            continue  # a heading of several taxes, or two taxes on one line
        rest = [w for w in line[at + 1:] if not re.fullmatch(r"[(@]*\d+(?:\.\d+)?\s*%[)]*", w.text)]
        if (value := amount_in("tax", rest)) is not None and parse_amount(value.text) is not None:
            parts.append(value)
    if len(parts) > 1 and len({p.text for p in parts}) > 1:
        whole = sum((parse_amount(p.text) for p in parts), Decimal(0))
        parts.insert(0, Candidate("tax", f"{whole:.2f}", min(p.conf for p in parts), _union([Word(p.text, p.conf, p.bbox) for p in parts]),
                                  " + ".join(p.text for p in parts)))
    return parts[:4]


def _in_words(page: _Page) -> list[Candidate]:
    best: list[Word] = []
    for line, toks in zip(page.lines, page.tokens):
        run: list[Word] = []
        for word, _ in zip(line, toks):
            parts = re.findall(r"[a-z]+", word.text.lower())
            if parts and all(p in NUMBER_WORDS for p in parts):
                run.append(word)
                continue
            best, run = max(best, run, key=len), []
        best = max(best, run, key=len)
    if len(best) < 2 or amount_in_words(" ".join(w.text for w in best)) is None:
        return []
    return [Candidate("amount_in_words", " ".join(w.text for w in best), min(w.conf for w in best), _union(best))]


def _after_label(page: _Page, labels: tuple[tuple[str, ...], ...], shape: Callable[[list[Word]], Candidate | None]) -> list[Candidate]:
    for line, toks in zip(page.lines, page.tokens):
        for label in labels:
            for at in _places(toks, label):
                rest = [w for w in line[at + len(label):] if any(c.isalnum() for c in w.text)]
                if rest and (value := shape(rest)) is not None:
                    return [value]
    value = _under(page.lines, page.tokens, labels, shape)
    return [value] if value else []


def _account_in(words: list[Word]) -> Candidate | None:
    for i, word in enumerate(words[:3]):
        if _ACCOUNT.fullmatch(clean := re.sub(r"[^0-9A-Za-z]", "", word.text)):
            return Candidate("bank_account", clean, word.conf, word.bbox)
        joined = re.sub(r"\D", "", "".join(w.text for w in words[i:i + 4]))
        if word.text.isdigit() and all(w.text.isdigit() for w in words[i:i + 4]) and _ACCOUNT.fullmatch(joined):
            return Candidate("bank_account", joined, min(w.conf for w in words[i:i + 4]), _union(words[i:i + 4]))
    return None


def _bank_in(words: list[Word]) -> Candidate | None:
    run = _run(words, _height(words[0]))
    letters = [w for w in run if any(c.isalpha() for c in w.text)]
    if {"account", "ac", "no", "number", "ifsc", "branch", "details", "code"} & {_token(w) for w in run}:
        return None  # the next label, not a name
    if not letters or len(letters) < len(run) or sum(len(w.text) for w in run) < 3:
        return None
    return Candidate("bank_name", " ".join(w.text for w in run).strip(" ,;:-"), min(w.conf for w in run), _union(run))


def _ifsc(page: _Page) -> list[Candidate]:
    """Only beside a label: eleven characters of another code can have the same form."""
    for line, toks in zip(page.lines, page.tokens):
        if any("ifs" in t for t in toks):
            for word in line:
                if m := _IFSC.search(re.sub(r"[^A-Z0-9]", " ", word.text.upper())):
                    return [Candidate("ifsc", m.group(0), word.conf, word.bbox)]
    return []


_ACCOUNT_LABELS = (("account", "no"), ("account", "number"), ("ac", "no"), ("ac", "number"), ("bank", "account", "no"), ("ac",), ("account",))
FINDERS: dict[str, Callable[[_Page], list[Candidate]]] = {
    "customer_gstin": _customer_gstin,
    "customer_address": _customer_address,
    "due_date": _due_date,
    "cgst": lambda page: _tax_part(("cgst",), page),
    "sgst": lambda page: _tax_part(("sgst", "utgst", "sgstutgst"), page),
    "igst": lambda page: _tax_part(("igst",), page),
    "amount_in_words": _in_words,
    "bank_name": lambda page: _after_label(page, (("bank", "name"), ("name", "of", "bank"), ("bank",)), _bank_in),
    "bank_account": lambda page: _after_label(page, _ACCOUNT_LABELS, _account_in),
    "ifsc": _ifsc,
}


# --- proving ---------------------------------------------------------------------------------------------------------

def _proofs(result: DocumentResult, seen: dict[str, list[tuple[str, Candidate]]]) -> dict[str, Proof]:
    accepted = {f.field: f.final_value for f in result.fields if f.status in (FieldStatus.VERIFIED, FieldStatus.HEALED)}
    tax, total = parse_amount(accepted.get("tax") or ""), parse_amount(accepted.get("total") or "")
    issued = parse_date(accepted.get("date") or "")
    halves = {name: {parse_amount(c.text) for _, c in seen.get(name, [])} for name in ("cgst", "sgst")}

    def half(other: str) -> Proof:
        def proof(text: str) -> str | None:
            amount = parse_amount(text)
            if amount is None or amount not in halves[other]:
                return None
            if tax is not None and abs(2 * amount - tax) <= Decimal("0.02"):
                return "CGST and SGST are equal and add up to the tax."
            return "CGST and SGST are printed with the same amount." if tax is None else None
        return proof

    def igst(text: str) -> str | None:
        amount = parse_amount(text)
        return "It is the whole tax of this invoice." if amount is not None and tax is not None and abs(amount - tax) <= Decimal("0.01") else None

    def gstin(text: str) -> str | None:
        if text == (accepted.get("gstin") or ""):
            return None
        return "Its form and check character are right. That it is registered was not checked." if check_gstin(text).passed else None

    def words(text: str) -> str | None:
        written = amount_in_words(text)
        return "It is the printed total." if written is not None and total is not None and abs(total - written) < 1 else None

    def due(text: str) -> str | None:
        day = parse_date(text)
        return "It is not before the invoice date." if day and issued and 0 <= (day - issued).days <= 400 else None

    return {"cgst": half("sgst"), "sgst": half("cgst"), "igst": igst, "customer_gstin": gstin, "amount_in_words": words, "due_date": due}


RULED = frozenset({"cgst", "sgst", "igst", "customer_gstin", "amount_in_words"})  # without its proof such a value stays unsure


def _same(field: str, a: str, b: str) -> bool:
    if field in ("cgst", "sgst", "igst"):
        return parse_amount(a) == parse_amount(b)
    return re.sub(r"[^a-z0-9]", "", a.lower()) == re.sub(r"[^a-z0-9]", "", b.lower())


def _settle(field: str, seen: list[tuple[str, Candidate]], proof: Proof | None, page_of: Callable[[float], int]) -> Detail:
    first_name, first = seen[0]

    def made(value: Candidate, name: str, note: str) -> Detail:
        action = "Read once" if _same(field, value.text, first.text) else f"First read as “{first.text}”; the {name} gave the value that fits"
        if value.note:
            action = f"Added up from {value.note}"
        return Detail(field=field, label=LABELS[field], original_value=first.note or first.text, value=value.text, status="confirmed", note=note,
                      action=action, source=Source(page=page_of((value.bbox[1] + value.bbox[3]) / 2), bbox=[max(0, v) for v in value.bbox]))

    if proof is not None:
        for name, value in seen:
            if (why := proof(value.text)) is not None and (field in RULED or value.conf >= 0.6):
                return made(value, name, why)
    if field not in RULED:
        agree = {name for name, value in seen if _same(field, value.text, first.text)}
        rival = next((v for _, v in seen if not _same(field, v.text, first.text) and v.conf >= 0.6), None)
        if len(agree) > 1 and rival is None:
            return made(first, first_name, "Two readings of the page agree.")
        if first.conf >= CLEAR and rival is None and proof is None:
            return made(first, first_name, "Printed clearly.")
    return Detail(field=field, label=LABELS[field], original_value=first.note or first.text, value=None, status="unsure",
                  note="It was read, but nothing on the page confirms it. Compare it with the invoice.", action=None,
                  source=Source(page=page_of((first.bbox[1] + first.bbox[3]) / 2), bbox=[max(0, v) for v in first.bbox]))


def find_details(reads: list[Read], result: DocumentResult, page_of: Callable[[float], int] = lambda y: 1) -> list[Detail]:
    """`reads` in the order they were made. A detail nobody read is left out."""
    pages = []
    for read in reads:
        lines = _group_lines(read.words)
        if lines:
            tokens = [[_token(w) for w in line] for line in lines]
            pages.append(_Page(read.name, lines, tokens, _blocks(lines, tokens)))
    seen: dict[str, list[tuple[str, Candidate]]] = {}
    for field, finder in FINDERS.items():
        for page in pages:
            seen.setdefault(field, []).extend((page.name, c) for c in finder(page) if c.text)
    proofs = _proofs(result, seen)
    buyer = next((f.final_value for f in result.fields if f.field == "customer_name"), None)
    if buyer:  # an address block that starts with the name again
        seen["customer_address"] = [
            (name, Candidate(c.field, c.text[len(buyer):].lstrip(" ,"), c.conf, c.bbox) if c.text.startswith(buyer + ",") else c)
            for name, c in seen["customer_address"]
        ]
    return [_settle(field, found, proofs.get(field), page_of) for field, found in seen.items() if found]
