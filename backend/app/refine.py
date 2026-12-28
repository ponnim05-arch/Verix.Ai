"""Second look at what `extract` found, using how invoices are laid out: a value UNDER its label (the boxes of a Tally invoice),
a value with something else beside it (a time after the date), several totals, the buyer's GSTIN next to the seller's.

It only chooses WHICH printed words belong to a field. Nothing is corrected or completed here, and what it picks still has to
pass the verification gate like any other reading.
"""

import re
from dataclasses import dataclass

from app.extract import (
    ALIASES, AMOUNT_FIELDS, BLOCK_GAP, BLOCK_LABELS, LABELS, Candidate, _ADDRESS_WORDS, _TITLE_WORDS, _candidate, _center, _has_digit, _height, _is_amount, _looks_like_name, _run, _token, _union, address_under,
)
from app.money import CURRENCY, parse_amount
from app.ocr import Word
from app.rules import parse_date

Lines = list[list[Word]]

# --- dates -----------------------------------------------------------------------------------------------------------

_MONTH = r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?"
_DATE = re.compile(
    rf"(?<![\w/.-])(?:\d{{4}}[-/]\d{{1,2}}[-/]\d{{1,2}}|\d{{1,2}}[-/.]\d{{1,2}}[-/.]\d{{4}}|\d{{2}}[-/.]\d{{2}}[-/.]\d{{2}}"
    rf"|\d{{1,2}}[ -]?{_MONTH}[ ,'-]*(?:\d{{4}}|\d{{2}})|{_MONTH} ?\d{{1,2}} ?,? ?\d{{4}})(?![\d/-])",
    re.IGNORECASE,
)
_NOT_THIS_DATE = frozenset({"due", "order", "delivery", "ship", "dispatch", "expiry", "exp", "valid", "until", "payment", "ack", "birth", "po"})
_OWN_DATE = (("invoice", "date"), ("bill", "date"), ("receipt", "date"), ("date", "of", "issue"), ("issue", "date"), ("tax", "invoice", "date"))


def _spans(words: list[Word]) -> tuple[str, list[tuple[int, int]]]:
    text, spans = "", []
    for w in words:
        start = len(text) + bool(text)
        text += (" " if text else "") + w.text
        spans.append((start, len(text)))
    return text, spans


def date_in(words: list[Word]) -> Candidate | None:
    """The first real calendar date written in `words`, without what stands before or after it."""
    return next(iter(dates_in(words)), None)


def dates_in(words: list[Word]) -> list[Candidate]:
    out = []
    text, spans = _spans(words)
    for m in _DATE.finditer(text):
        written = re.sub(r"\s+,", ",", m.group(0)).strip()
        if parse_date(written) is None:
            continue
        used = [w for w, (a, b) in zip(words, spans) if a < m.end() and b > m.start()]
        out.append(Candidate("date", written, sum(w.conf for w in used) / len(used), _union(used)))
    return out


def _date(lines: Lines, tokens: list[list[str]], found: dict[str, Candidate]) -> None:
    for line, toks in zip(lines, tokens):  # "Invoice Date" says it plainly: it wins over a bare "Date"
        for label in _OWN_DATE:
            for at in _places(toks, label):
                if (value := date_in(line[at + len(label):][:6])) is not None:
                    found["date"] = value
                    return
    held = found.get("date")
    if held is not None and held.text and parse_date(held.text) is None:
        value = date_in(_inside(lines, held.bbox))
        if value is not None:
            found["date"] = value
    if (held := found.get("date")) is not None and held.text and parse_date(held.text) is not None:
        return
    if (value := _under(lines, tokens, (("dated",), ("date",), *_OWN_DATE), date_in, _NOT_THIS_DATE)) is not None:
        found["date"] = value
        return
    if held is not None and _has_digits(held.text):
        return  # a date is printed at its label but could not be read: another date on the page is not it
    loose = [d for line, toks in zip(lines, tokens) if not _NOT_THIS_DATE & set(toks) for d in dates_in(line)]
    if loose and len({parse_date(d.text) for d in loose}) == 1:  # a till receipt prints its date without a label
        best = max(loose, key=lambda d: d.conf)
        found["date"] = Candidate("date", best.text, best.conf, best.bbox, "the only date printed on the page")


# --- finding words ---------------------------------------------------------------------------------------------------

def _has_digits(text: str) -> bool:
    return any(c.isdigit() for c in text)


def _places(tokens: list[str], label: tuple[str, ...]) -> list[int]:
    n = len(label)
    return [i for i in range(len(tokens) - n + 1) if tuple(tokens[i : i + n]) == label]


def _inside(lines: Lines, bbox: tuple) -> list[Word]:
    x0, y0, x1, y1 = bbox
    return [w for line in lines for w in line if x0 <= (w.bbox[0] + w.bbox[2]) / 2 <= x1 and y0 <= _center(w) <= y1]


def _under(lines: Lines, tokens: list[list[str]], labels, shape, not_before: frozenset[str] = frozenset()) -> Candidate | None:
    """The value printed in the box of a label, on the row below it. The box ends where the next heading of the same row starts."""
    for index, (line, toks) in enumerate(zip(lines, tokens)):
        for label in sorted(labels, key=len, reverse=True):
            for at in _places(toks, label):
                if at and toks[at - 1] in not_before:
                    continue
                own = line[at : at + len(label)]
                height, bottom = max(_height(w) for w in own), max(w.bbox[3] for w in own)
                after = line[at + len(label):]
                edge = next((w.bbox[0] for prev, w in zip([own[-1], *after], after) if w.bbox[0] - prev.bbox[2] > height), None)
                limit = edge if edge is not None else own[-1].bbox[2] + 14 * height
                for below in lines[index + 1 : index + 6]:
                    cell = [w for w in below if own[0].bbox[0] - height <= w.bbox[0] < limit
                            and -0.3 * height <= w.bbox[1] - bottom <= 1.8 * height]
                    if cell:
                        if (value := shape(_run(cell, height))) is not None:
                            return value
                        break
    return None


# --- invoice number --------------------------------------------------------------------------------------------------

_NUMBER_LABELS = (
    ("invoice", "no"), ("invoice", "number"), ("invoice", "#"), ("invoice#",), ("bill", "no"), ("bill", "number"), ("inv", "no"),
    ("receipt", "no"), ("tax", "invoice", "no"), ("doc", "no"), ("document", "no"), ("receipt", "number"), ("receipt", "#"), ("receipt#",),
    ("invoice", "id"), ("cash", "bill", "no"), ("slip", "no"), ("trans", "no"),
)


def _number_in(words: list[Word]) -> Candidate | None:
    """The number itself: one word that holds a digit, or two that a space split, never a date or an amount beside it."""
    words = [w for w in words if any(c.isalnum() for c in w.text)]
    words = words[1:] if words and _token(words[0]) in ("no", "number") else words
    if not words or not _has_digit(words[0]) or parse_date(words[0].text) is not None:
        return None
    word = words[0]
    text = word.text.strip(":;,.#|")
    if len(text) < 3 or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9/._-]*", text):
        return None
    return Candidate("invoice_number", text, word.conf, word.bbox)


def _number(lines: Lines, tokens: list[list[str]], found: dict[str, Candidate]) -> None:
    held = found.get("invoice_number")
    if held is not None and _has_digits(held.text):
        words = _inside(lines, held.bbox)
        while words and not any(c.isalnum() for c in words[0].text):  # "# BLR_123": the sign belongs to the label
            words = words[1:]
        if words:
            words = _run(words, _height(words[0]))
            clock = next((i for i, w in enumerate(words) if i and (_token(w) in ("date", "dated", "time") or parse_date(w.text))), None)
            found["invoice_number"] = _candidate("invoice_number", words[:clock])
        return
    for line, toks in zip(lines, tokens):
        for label in _NUMBER_LABELS:
            for at in _places(toks, label):
                if at and toks[at - 1] in ("way", "po", "order", "challan", "original", "against", "eway"):
                    continue
                if (value := _number_in(line[at + len(label):])) is not None:
                    found["invoice_number"] = value
                    return
    for line, toks in zip(lines[:20], tokens):  # "Invoice INV/2023/03/0008"
        if toks[:1] == ["invoice"] and len(line) > 1 and sum(c.isdigit() for c in line[1].text) >= 3 and (value := _number_in(line[1:2])):
            found["invoice_number"] = value
            return
    value = _under(lines, tokens, _NUMBER_LABELS, _number_in, frozenset({"way", "po", "order", "challan", "original", "against", "eway"}))
    if value is not None:
        found["invoice_number"] = value


# --- amounts ---------------------------------------------------------------------------------------------------------

_UNITS = frozenset({"nos", "no", "pcs", "pc", "kg", "kgs", "g", "ltr", "l", "m", "mtr", "box", "boxes", "bag", "bags", "set", "sets", "units", "unit", "qty", "items", "item"})
_MONEY = re.compile(rf"^{CURRENCY}$", re.IGNORECASE)
_DECIMALS = re.compile(r"[.,]\d{2}\D*$")
_ID = re.compile(r"(?=.*[A-Za-z])(?=.*\d)[A-Za-z0-9]{8,}|\d{10,}")


def amount_in(field: str, words: list[Word]) -> Candidate | None:
    """The one amount in `words`: quantities ("40 nos"), dates and text beside it are left out. Two amounts and no way to
    tell them apart give nothing."""
    plain = []
    for i, w in enumerate(words):
        clean = w.text.strip("|()[]:;'\"“”‘’»«")
        if not _has_digits(clean) or (i + 1 < len(words) and _token(words[i + 1]) in _UNITS and not _DECIMALS.search(clean)):
            continue
        joined = None
        if i + 1 < len(words) and re.fullmatch(r"[.,]\d{2}", words[i + 1].text) and clean.isdigit():
            joined = clean + words[i + 1].text  # "15 ,50": one amount split by a space
        plain.append((i, joined or clean, joined is not None))
    amounts = [(i, t, j) for i, t, j in plain if parse_amount(t) is not None]
    exact = [a for a in amounts if _DECIMALS.search(a[1])]
    if len({parse_amount(t) for _, t, _ in exact}) > 1 and not any(_token(w) == "on" for w in words[: exact[-1][0]]):
        return None  # "15% on 112.90 16.94" names its base first; any other pair is ambiguous
    pick = exact[-1] if exact else (amounts[0] if len(amounts) == 1 == len(plain) else None)
    if pick is None:
        return None
    index, text, split = pick
    used = words[index : index + (2 if split else 1)]
    if index and _MONEY.match(words[index - 1].text.strip("()")):
        used, text = [words[index - 1], *used], f"{words[index - 1].text.strip('()')} {text}"
    scored = [w for w in used if _has_digit(w)]
    return Candidate(field, text, sum(w.conf for w in scored) / len(scored), _union(used))


_TOTAL_WORDS = (("total",), ("amount", "due"), ("balance", "due"), ("net", "payable"), ("amount", "payable"), ("nett",), ("net", "amount"), ("totals",))
_STRONG = frozenset({"grand", "nett", "net", "payable", "inclusive", "incl", "inc", "including", "rounded", "final"})
_NOT_TOTAL = frozenset({
    "sub", "subtotal", "excl", "excluding", "exclusive", "exc", "before", "qty", "quantity", "items", "item", "discount", "saving", "savings",
    "saved", "taxable", "points", "point", "less", "disc", "rounding", "adjustment", "adj",
})
_TAX_WORDS = frozenset({"tax", "gst", "vat", "cgst", "sgst", "igst", "sst"})
_BEFORE_TAX = frozenset({"excl", "excluding", "exclusive", "exc", "before"})


_TEXT_LABELS = tuple(
    label for field in LABELS if field not in AMOUNT_FIELDS
    for label in (LABELS[field], *ALIASES.get(field, ()), *BLOCK_LABELS.get(field, ()))
)


def _leads_with_text(tokens: list[str]) -> bool:
    """The line belongs to a customer, a number, a date...: a word "total" further along is text in its value, never a label."""
    return any(tuple(tokens[: len(label)]) == label for label in _TEXT_LABELS)


@dataclass(frozen=True)
class TotalLine:
    rank: int  # 3 grand / net / including tax, 2 a plain total, 1 only "due"
    line: int
    value: Candidate


def total_lines(lines: Lines, tokens: list[list[str]] | None = None) -> list[TotalLine]:
    """Every line that states the invoice total, not a subtotal, a total before tax, a tax total or a table's column totals."""
    out = []
    for index, line in enumerate(lines):
        toks = tokens[index] if tokens else [_token(w) for w in line]
        at = next(((i, len(label)) for label in _TOTAL_WORDS for i in _places(toks, label)), None)
        if at is None or _NOT_TOTAL & set(toks) or (at[0] and _leads_with_text(toks)):
            continue
        start, size = at
        strong = bool(_STRONG & set(toks))
        nearby = toks[max(start - 1, 0) : start + size + 1]
        if _TAX_WORDS & set(nearby) and not _STRONG & set(toks):
            continue  # "Total GST", "GST total"
        rest = line[start + size :]
        if sum(bool(_DECIMALS.search(w.text)) for w in rest) >= 2 and len({parse_amount(w.text) for w in rest if _is_amount(w)}) > 1:
            continue  # the totals row of a table
        if (value := amount_in("total", rest)) is not None:
            out.append(TotalLine(3 if strong else 1 if "total" not in toks and "totals" not in toks else 2, index, value))
    return out


def _amounts(lines: Lines, tokens: list[list[str]], found: dict[str, Candidate]) -> None:
    for field in AMOUNT_FIELDS:
        held = found.get(field)
        if held is None or not held.text or held.note or parse_amount(held.text) is not None:
            continue
        words = _inside(lines, held.bbox)
        value = amount_in(field, words)
        if value is not None:
            found[field] = value
        elif field == "tax" and any(_ID.fullmatch(w.text.strip(":#")) for w in words):
            del found[field]  # "Service Tax # AAACW8725FSD001" is a registration number, not a tax amount
    held = found.get("total")
    if held is not None and any(_NOT_TOTAL & set(toks) for toks in _tokens_at(lines, tokens, held)):
        del found["total"]  # "Total excluding GST", "Total discount": not what the invoice asks for
    totals = total_lines(lines, tokens)
    if totals:
        best = max(t.rank for t in totals)
        held = found.get("total")
        same = [t for t in totals if t.rank == best]
        pick = same[-1] if best == 3 else same[0]
        keep = held is not None and parse_amount(held.text) is not None and (
            parse_amount(held.text) == parse_amount(pick.value.text) or not _on_total_line(lines, tokens, held) or best < 3)
        if not keep:
            found["total"] = pick.value
    if "subtotal" not in found or parse_amount(found["subtotal"].text) is None:
        for line, toks in zip(lines, tokens):
            if "total" in toks and _BEFORE_TAX & set(toks) and (value := amount_in("subtotal", line)) is not None:
                found["subtotal"] = value
                break
    held = found.get("subtotal")
    if held is not None and held.text:  # sections with a subtotal each: the last one before the total sums them up
        floor = found["total"].bbox[3] if "total" in found and found["total"].text else float("inf")
        subs = [v for line, toks in zip(lines, tokens) if ("subtotal" in toks or _places(toks, ("sub", "total")))
                and (v := amount_in("subtotal", line)) is not None and v.bbox[1] <= floor]
        if len(subs) > 1:
            found["subtotal"] = subs[-1]
    total, sub = found.get("total"), found.get("subtotal")
    if total is not None and sub is not None and total.text and _overlap(total.bbox, sub.bbox):
        del found["subtotal"]  # one printed amount cannot be both, and would "confirm" itself in the sum


def _tokens_at(lines: Lines, tokens: list[list[str]], held: Candidate) -> list[list[str]]:
    y = (held.bbox[1] + held.bbox[3]) / 2
    return [toks for line, toks in zip(lines, tokens) if _union(line)[1] <= y <= _union(line)[3]]


def _on_total_line(lines: Lines, tokens: list[list[str]], held: Candidate) -> bool:
    return any(_places(toks, label) for toks in _tokens_at(lines, tokens, held) for label in _TOTAL_WORDS)


def _overlap(a: tuple, b: tuple) -> bool:
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


# --- who sells, who buys ---------------------------------------------------------------------------------------------

_BUYER = (("bill", "to"), ("billed", "to"), ("buyer",), ("consignee",), ("ship", "to"), ("shipped", "to"), ("sold", "to"), ("customer",),
          ("billing", "address"), ("shipping", "address"), ("recipient",), ("to",), ("delivery", "address"), ("receiver",), ("client",))
_SELLER = (("sold", "by"), ("seller",), ("supplier",), ("vendor",), ("from",), ("billed", "by"), ("bill", "from"), ("issued", "by"))
# a whole word: 15 characters out of a longer company number (CIN U72900KA2009PTC0...) are not a GSTIN
_GSTIN = re.compile(r"(?<![0-9A-Z])\d{2}[A-Z]{5}\d{4}[A-Z][0-9A-Z]Z[0-9A-Z](?![0-9A-Z])")
_GSTIN_LIKE = re.compile(r"(?<![0-9A-Z])\d{2}(?=[0-9A-Z]*[A-Z]{3})[0-9A-Z]{13}(?![0-9A-Z])")


def _blocks(lines: Lines, tokens: list[list[str]]) -> list[tuple[str, Word]]:
    """Where a seller's or a buyer's block starts. A one-word label counts only at the start of its run of words."""
    out = []
    for line, toks in zip(lines, tokens):
        for side, labels in (("buyer", _BUYER), ("seller", _SELLER)):
            for label in labels:
                for at in _places(toks, label):
                    first = line[at]
                    opens = at == 0 or first.bbox[0] - line[at - 1].bbox[2] > BLOCK_GAP * _height(first)
                    if opens and (len(label) > 1 or first.text.endswith(":") or label[0] in ("buyer", "consignee")):
                        out.append((side, first))
    return out


def _side(word: Word, blocks: list[tuple[str, Word]]) -> str | None:
    """The block a word stands in: the nearest label above it (or before it on its line) in its column."""
    near = []
    for side, label in blocks:
        h = _height(label)
        dy, dx = _center(word) - _center(label), word.bbox[0] - label.bbox[0]
        if -0.6 * h <= dy <= 12 * h and dx >= -2 * h:
            near.append((dy + 0.5 * max(dx, 0), side))
    return min(near)[1] if near else None


def _gstin(lines: Lines, tokens: list[list[str]], blocks: list, found: dict[str, Candidate]) -> None:
    numbers = []
    for line in lines:
        for w in line:
            text = re.sub(r"[^0-9A-Z]", " ", w.text.upper())
            m = _GSTIN.search(re.sub(r"GSTIN|UIN|NO", " ", text)) or _GSTIN_LIKE.search(text)
            if m:
                numbers.append((Candidate("gstin", m.group(0), w.conf, w.bbox), _side(w, blocks)))
    if not numbers:
        if "gstin" in found and found["gstin"].text and not _has_digits(found["gstin"].text):
            del found["gstin"]  # the next heading ("CIN") or a remark, not a number that was read badly
        return
    own = [c for c, side in numbers if side != "buyer"]
    if own:
        found["gstin"] = own[0]
    else:  # only the buyer's could be read: it is not the seller's number
        found.pop("gstin", None)


COMPANY = frozenset({
    "ltd", "limited", "llp", "pvt", "inc", "llc", "gmbh", "corp", "corporation", "co", "company", "bhd", "traders", "trading", "enterprise",
    "enterprises", "stores", "store", "mart", "agencies", "agency", "industries", "solutions", "services", "restaurant", "restoran", "hardware",
    "supermarket", "textiles", "electricals", "electronics", "pharmacy", "medicals", "sons", "brothers", "associates", "holdings", "group",
    "hotel", "cafe", "bakery", "motors", "steels", "foods", "retail",
})
_NOT_A_NAME = frozenset({
    "invoice", "invoices", "bill", "receipt", "statement", "tax", "original", "duplicate", "copy", "page", "cash", "helped", "served", "cashier",
    "welcome", "thank", "thanks", "date", "time", "table", "order", "summary", "account", "gstin", "gst", "customer", "buyer", "declaration",
    "payment", "recipient", "details", "information", "terms", "charges", "description", "particulars",
})


def _name(field: str, words: list[Word]) -> Candidate | None:
    words = [w for w in words if any(c.isalnum() for c in w.text) or w.text == "&"]
    bare = [Word(re.sub(r"[.()&,'-]", "", w.text), w.conf, w.bbox) for w in words]  # "MR. D.I.Y. (M) SDN BHD" is all letters
    if not words or any("@" in w.text for w in words) or not _looks_like_name([w for w in bare if w.text]) or _NOT_A_NAME & {_token(w) for w in words}:
        return None
    if any(re.fullmatch(r"[A-Za-z]+:", w.text) for w in words):  # "Helped by: Mark" is a labelled line
        return None
    if not any(len(_token(w)) >= 3 for w in words):
        return None
    got = _candidate(field, words)
    # a name is only as sure as its least clear word: 'HARBWARE' hides in a good average
    return Candidate(field, got.text.strip(" ,;:-"), min(w.conf for w in words if len(_token(w)) >= 2 or len(words) == 1), got.bbox)


def _company(name: Candidate) -> bool:
    return any(re.sub(r"[^a-z]", "", part) in COMPANY for part in name.text.lower().split())


def _middle(c: Candidate) -> float:
    return (c.bbox[1] + c.bbox[3]) / 2


def _seller_name(lines: Lines, tokens: list[list[str]], blocks: list, found: dict[str, Candidate]) -> None:
    for line, toks in zip(lines, tokens):
        for label in (("sold", "by"), ("seller",), ("supplier",), ("billed", "by"), ("issued", "by")):
            for at in _places(toks, label):
                rest = [w for w in line[at + len(label):] if any(c.isalnum() for c in w.text)]
                if rest and (at == 0 or line[at - 1].bbox[2] < line[at].bbox[0] - _height(line[at])):
                    if (name := _name("vendor_name", _run(rest, _height(rest[0])))) is not None:
                        found["vendor_name"] = name
                        return
    held = found.get("vendor_name")
    clean = _name("vendor_name", _inside(lines, held.bbox)) if held is not None else None
    good = clean is not None
    if good and _company(held):
        found["vendor_name"] = Candidate("vendor_name", held.text, clean.conf, held.bbox)
        return
    seen = []
    for line in lines[:14]:
        run = _run(line, _height(line[0]))
        if _side(run[0], blocks) == "buyer":
            continue
        if (name := _name("vendor_name", run)) is not None:
            seen.append(name)
    named = next((n for n in seen if _company(n)), None)
    if named is not None:
        found["vendor_name"] = named
    elif not good:
        if held is not None:
            del found["vendor_name"]
        if seen and seen[0].conf >= 0.6:
            found["vendor_name"] = seen[0]
    name = found.get("vendor_name")
    if name is not None and (held is None or name.bbox != held.bbox):  # a mark above the name had been taken for it
        index = next((i for i, line in enumerate(lines) if any(w.bbox[1] <= _middle(name) <= w.bbox[3] and w.bbox[0] == name.bbox[0] for w in line)), None)
        address = address_under(lines, index) if index is not None else None
        found.pop("vendor_address", None)
        if address is not None:
            found["vendor_address"] = address
    if name is not None and not _company(name) and not _stands_as_seller(name, lines, found):
        found["vendor_name"] = Candidate("vendor_name", name.text, min(name.conf, UNSURE_ROLE), name.bbox)


UNSURE_ROLE = 0.59  # below heal.CLEAR_READING: two readings agree on the TEXT, but its being the seller is only a guess


def _stands_as_seller(name: Candidate, lines: Lines, found: dict[str, Candidate]) -> bool:
    """A line at the top that is no company by its words is the seller only when an address follows it, or the page names it
    again ("for Asha Rao", at the signature)."""
    below = found["vendor_address"].text.split(", ")[0] if "vendor_address" in found else ""
    above = {t for line in lines for w in line if w.bbox[3] < name.bbox[1] and w.conf >= 0.5 and len(t := _token(w)) >= 3}
    if above - _TITLE_WORDS:
        below = ""  # other text stands above it (a name that could not be read, labelled details): it is not the letterhead
    if _has_digits(below) or any(re.sub(r"[^a-z]", "", part) in _ADDRESS_WORDS for part in below.lower().split()):
        return True
    want = "".join(c for c in name.text.lower() if c.isalnum())
    text = ["".join(c for w in line for c in w.text.lower() if c.isalnum()) for line in lines]
    return sum(want in t for t in text) >= 2


def refine(words: list[Word], lines: Lines, found: dict[str, Candidate]) -> dict[str, Candidate]:
    tokens = [[_token(w) for w in line] for line in lines]
    blocks = _blocks(lines, tokens)
    _date(lines, tokens, found)
    _number(lines, tokens, found)
    _amounts(lines, tokens, found)
    _gstin(lines, tokens, blocks, found)
    _seller_name(lines, tokens, blocks, found)
    return found
