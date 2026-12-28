"""Find labelled values in OCR words: each label's value is what follows it on the same line."""

import re
from dataclasses import dataclass

from app.money import CURRENCY, format_amount, parse_amount
from app.ocr import BBox, Word

# field -> label tokens (lowercase letters, and a trailing '#': "Invoice #"), matched as an exact token sequence
LABELS: dict[str, tuple[str, ...]] = {
    "invoice_number": ("invoice", "no"),
    "date": ("date",),
    "customer_name": ("customer",),
    "subtotal": ("subtotal",),
    "tax": ("gst",),
    "total": ("total",),
    "gstin": ("gstin",),
    "discount": ("discount",),
    "shipping": ("shipping",),
    "vendor_phone": ("phone",),
}
# Extra spellings of a label ("Sub Total" is the subtotal, never the total).
ALIASES: dict[str, tuple[tuple[str, ...], ...]] = {
    "invoice_number": (
        ("invoice", "#"), ("invoice#",), ("invoice", "number"), ("inv", "no"), ("inv", "#"), ("inv#",),
        ("bill", "no"), ("bill", "number"), ("bill", "#"), ("receipt", "no"), ("receipt", "number"), ("receipt", "#"),
        ("credit", "note", "no"), ("credit", "note", "number"), ("credit", "note", "#"),
    ),
    "date": (("dated",),),
    "gstin": (("gstinuin",), ("gst", "no"), ("gst", "number")),
    "subtotal": (
        ("sub", "total"), ("taxable", "value"), ("taxable", "amount"), ("total", "taxable", "value"),
        ("total", "taxable", "amount"), ("amount", "before", "tax"), ("total", "before", "tax"),
    ),
    "tax": (("igst",), ("vat",), ("tax",)),
    "total": (("amount", "due"), ("balance", "due"), ("net", "payable"), ("amount", "payable")),
    "shipping": (
        ("freight",), ("delivery",), ("packing", "charges"), ("packing", "", "forwarding"),
        ("transport", "charges"), ("transportation", "charges"),
    ),
    "vendor_phone": (("tel",), ("telephone",), ("mobile",), ("ph",)),
}
# Labels of a block whose value is the line UNDER the label, in the label's column (or right after it on its line):
# "BILL TO" / "John Smith" next to a "SHIP TO" block. Never a leading label of its line.
BLOCK_LABELS: dict[str, tuple[tuple[str, ...], ...]] = {
    "customer_name": (
        ("bill", "to"), ("billto",), ("billed", "to"), ("sold", "to"), ("party", "name"), ("buyer",), ("client",),
    ),
}
# One-word block labels count only at the start of their line ("Copy for Buyer" is not a customer block).
LEADING_ONLY = frozenset({("buyer",), ("client",)})
BLOCK_GAP = 2  # in label heights: a wider gap ends the value (the next column) or separates the line under it
COLUMN_GAP = 3  # in label heights: a label with a colon after a gap this wide starts a second column on the line
# Words dropped from the front of a value: "Shipping Charges Rs. 50", "Discount (10%) Rs. 100", "Mobile No 98..."
FILLER: dict[str, frozenset[str]] = {
    "total": frozenset({"due", "amount", "payable"}),
    "discount": frozenset({"charges", "charge", "amount"}),
    "shipping": frozenset({"charges", "charge", "fee", "fees"}),
    "vendor_phone": frozenset({"no", "number"}),
    "customer_name": frozenset({"name"}),
    "gstin": frozenset({"no", "number", "uin"}),
    "date": frozenset({"of", "issue"}),
}
AMOUNT_FIELDS = frozenset({"subtotal", "discount", "shipping", "tax", "total"})
_CURRENCY_WORD = re.compile(rf"^{CURRENCY}$", re.IGNORECASE)
_SEPARATOR = re.compile(r"^[:;]+$")  # a label's colon that OCR read as a word of its own
# A bare invoice number printed in the page header with no label: INV-000125, INV/2024/17, INVOICE-0042.
_INV_NO = re.compile(r"^(?:inv|invoice|bill|receipt)[-/#]?[A-Za-z0-9/-]*\d{3,}$", re.IGNORECASE)
HEADER_LINES = 8  # an unlabelled invoice number is looked for in the first lines of the page only
_META_LEADS = (
    ("date",), ("dated",), ("invoice", "date"), ("invoice", "no"), ("invoice", "#"), ("invoice#",), ("invoice", "number"),
    ("bill", "no"), ("bill", "number"), ("bill", "date"), ("receipt", "no"), ("receipt", "number"),
)
# Table-header words that name the amount columns of a line-items table, and the field a column's TOTAL fills.
COLUMN_FIELDS = {"rate": "subtotal", "discount": "discount", "tax": "tax"}
HEADER_SEARCH = 14  # lines above a totals row searched for the table header (item rows are several lines tall)
MIN_TOTAL_ROW_AMOUNTS = 3  # a "Total" line with this many amounts is the table's column totals, not the invoice total
PERCENT_FIELDS = frozenset({"discount", "shipping"})  # a leading "(10%)" is the basis, not the amount
# Tax-rate lines: GST 18%, IGST 18%, CGST 9% SGST 9% (summed), VAT 20%, Sales Tax 6.25%, Tax 6.25%.
RATE_LABELS = frozenset({"gst", "igst", "cgst", "sgst", "utgst", "vat", "tax"})
# Words that make a page a GST invoice: only such a page is expected to print a GSTIN.
GST_WORDS = frozenset({"gst", "gstin", "cgst", "sgst", "igst", "utgst"})
_PERCENT = re.compile(r"^[(@]*(\d+(?:\.\d+)?)\s*%[)]*$")
_PHONE = re.compile(r"^\+?[\d\s().\-/]+$")  # digits and phone punctuation only
_EMAIL = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+$")
_TITLE_WORDS = frozenset({
    "tax", "invoice", "bill", "receipt", "cash", "memo", "original", "duplicate", "copy", "of", "supply",
    "proforma", "retail", "credit", "debit", "note", "for", "recipient", "transporter", "gst", "sales", "purchase",
    "return", "quotation", "estimate", "pro", "forma",
})
_TITLE_KEYS = frozenset({"invoice", "bill", "receipt", "memo", "note", "return", "quotation", "estimate"})
# What a page is, from a title line of its own. Anything else is an invoice.
KIND_TITLES: dict[tuple[str, ...], str] = {
    ("credit", "note"): "credit_note", ("sales", "return"): "credit_note", ("purchase", "return"): "credit_note",
    ("debit", "note"): "debit_note",
    ("proforma", "invoice"): "proforma", ("pro", "forma", "invoice"): "proforma", ("quotation",): "proforma",
    ("estimate",): "proforma",
}
_TITLE_EXTRAS = frozenset({"gst", "tax", "original", "duplicate", "copy", "for", "recipient", "transporter", ""})
MAX_ADDRESS_LINES = 3
# Tokens that make a line an address or a labelled/contact line, never a name.
_ADDRESS_WORDS = frozenset({
    "road", "rd", "street", "st", "nagar", "floor", "plot", "lane", "marg", "sector", "colony", "block", "phase",
    "near", "opp", "opposite", "building", "bldg", "tower", "society", "chowk", "pin", "pincode", "district",
    "flat", "shop", "no", "estate", "area", "highway", "hwy", "avenue", "ave",
})
_LABEL_WORDS = frozenset({
    "invoice", "date", "gstin", "gst", "phone", "tel", "email", "mobile", "customer", "subtotal", "total", "bill",
    "due", "pan", "cin", "fax",
})
_PIN = re.compile(r"(?<!\d)\d{6}(?!\d)")
_GSTIN = re.compile(r"^\d{2}[A-Z]{5}\d{4}[A-Z][A-Z0-9]Z[A-Z0-9]$")
MIN_LETTER_SHARE = 0.7
# Token that, directly before a label, makes it a different label ("Due Date" is not the date).
NOT_BEFORE: dict[str, frozenset[str]] = {
    "date": frozenset({"due", "order", "delivery", "ship", "dispatch", "note"}),
    "invoice_number": frozenset({
        "way", "eway", "po", "lr", "challan", "delivery",  # "E-Way Bill No", "PO Bill No"
        "original", "against",  # the invoice a credit note refers to
    }),
    "total": frozenset({"sub"}),
}
# Token that, directly after a label, makes it something else ("Tax Invoice", "Tax ID", "VAT No" are not the tax).
NOT_AFTER: dict[str, frozenset[str]] = {
    "tax": frozenset({"invoice", "id", "no", "number", "reg", "registration", "exempt"}),
    "total": frozenset({"tax", "gst", "vat", "qty", "quantity", "items", "taxable", "before"}),  # "Total Tax 9.06"
    "customer_name": frozenset({"gstin", "gst", "id", "code", "no", "number", "order", "signature", "pan", "address"}),
    "shipping": frozenset({"note", "date", "address", "to"}),  # "Delivery Note 123" is not a delivery charge
}
# Value region assumed when a label is found but nothing readable follows it.
ESTIMATED_VALUE_GAP = 10
ESTIMATED_VALUE_WIDTH = 1000


@dataclass(frozen=True)
class Candidate:
    field: str
    text: str
    conf: float
    bbox: BBox
    note: str = ""  # how a value that is not printed as such was put together


def _token(word: Word) -> str:
    text = word.text.lower()
    letters = re.sub(r"[^a-z]", "", text)
    return letters + "#" if text.endswith("#") else letters


def _center(word: Word) -> float:
    return (word.bbox[1] + word.bbox[3]) / 2


def _height(word: Word) -> int:
    return word.bbox[3] - word.bbox[1]


def _group_lines(words: list[Word]) -> list[list[Word]]:
    """Words into text lines, top to bottom, each left to right. A word joins the line whose LAST word (to its left)
    is level with it, so a line follows a slightly rotated page (a photo) instead of merging the rows it crosses."""
    lines: list[list[Word]] = []
    for word in sorted(words, key=lambda w: (w.bbox[0], _center(w))):
        level = [
            line for line in lines
            if abs(_center(word) - _center(line[-1])) <= 0.6 * max(_height(word), _height(line[-1]))
            and line[-1].bbox[0] < word.bbox[0]
        ]
        if level:
            min(level, key=lambda line: abs(_center(word) - _center(line[-1]))).append(word)
        else:
            lines.append([word])
    return sorted(lines, key=lambda line: _center(line[0]))


def _spellings() -> list[tuple[str, ...]]:
    return [*LABELS.values(), *(a for group in ALIASES.values() for a in group), *(b for group in BLOCK_LABELS.values() for b in group)]


def _opens_label(words: list[Word]) -> bool:
    """`words` start with a known label written with its colon ("Invoice No:")."""
    tokens = [_token(w) for w in words]
    for label in _spellings():
        n = len(label)
        if tuple(tokens[:n]) == label and (words[n - 1].text.endswith(":") or (len(words) > n and words[n].text.startswith(":"))):
            return True
    return False


def _columns(line: list[Word]) -> list[list[Word]]:
    """A line holding two header columns ("GSTIN: x      Invoice No: y"), split before the second label. A label word
    without the gap and the colon stays part of the value it is in."""
    parts, start = [], 0
    for i in range(1, len(line)):
        if line[i].bbox[0] - line[i - 1].bbox[2] > COLUMN_GAP * _height(line[i]) and _opens_label(line[i:]):
            parts.append(line[start:i])
            start = i
    return [*parts, line[start:]]


def parse_rate(text: str | None) -> float | None:
    """The rate a printed percentage text states: "18%" -> 18, "9% 9%" -> 18 (CGST + SGST). None if no percentage."""
    found = [float(m.group(1)) for w in (text or "").split() if (m := _PERCENT.match(w))]
    return sum(found) if found else None


def mentions_gst(words: list[Word]) -> bool:
    """The page prints a GST word (GST, GSTIN, CGST, ...): a GST invoice, which carries a GSTIN."""
    return any(_token(w) in GST_WORDS for w in words)


def detect_tax_inclusive(words: list[Word]) -> bool:
    """True when the page says prices include tax: "inclusive of GST", "incl. GST", "including tax", "GST inclusive"."""
    taxes = {"gst", "igst", "tax", "taxes", "all", "vat"}
    for line in _group_lines(words):
        t = [_token(w) for w in line]
        for i, tok in enumerate(t):
            after = t[i + 1 : i + 3]
            if (
                (tok == "inclusive" and after[:1] == ["of"] and after[1:] and after[1] in taxes)
                or (tok in ("incl", "including") and after[:1] and after[0] in taxes)
                or (tok in ("gst", "tax") and after[:1] in (["inclusive"], ["included"]))
            ):
                return True
    return False


def document_kind(words: list[Word]) -> str:
    """"credit_note", "debit_note", "proforma" or "invoice", from a title standing alone near the top of page 1 (or a
    line that starts with "Credit Note No"). The same words inside a sentence decide nothing."""
    for line in _group_lines([w for w in words if w.page == 1])[:HEADER_LINES]:
        for part in _columns(line):
            tokens = [_token(w) for w in part]
            title = tuple(t for t in tokens if t not in _TITLE_EXTRAS)
            if title in KIND_TITLES:
                return KIND_TITLES[title]
            if tuple(tokens[:2]) in KIND_TITLES and tokens[2:3] and tokens[2] in ("no", "number", "#"):
                return KIND_TITLES[tuple(tokens[:2])]
    return "invoice"


def _union(words: list[Word]) -> BBox:
    return (
        min(w.bbox[0] for w in words),
        min(w.bbox[1] for w in words),
        max(w.bbox[2] for w in words),
        max(w.bbox[3] for w in words),
    )


def _candidate(field: str, words: list[Word]) -> Candidate:
    # An amount is as sure as its DIGITS: a currency sign OCR cannot read, or a misread label word kept in the value,
    # must not drag down the confidence of a number that was read right.
    scored = [w for w in words if any(c.isdigit() for c in w.text)] if field in AMOUNT_FIELDS else []
    scored = scored or words
    return Candidate(
        field=field, text=" ".join(w.text for w in words),
        conf=sum(w.conf for w in scored) / len(scored), bbox=_union(words),
    )


def _is_amount(word: Word) -> bool:
    return parse_amount(word.text) is not None


def _has_digit(word: Word) -> bool:
    return any(c.isdigit() for c in word.text)


def _is_meta_line(line: list[Word], tokens: list[str]) -> bool:
    """A header line that is not the vendor: a bare invoice number, or a line led by a Date / Invoice No label."""
    if len(line) == 1 and _INV_NO.match(line[0].text.strip(":.,")):
        return True
    return any(tuple(tokens[: len(lead)]) == lead for lead in _META_LEADS)


def _column_totals(lines: list[list[Word]], index: int, row: list[Word], found: dict[str, Candidate]) -> None:
    """A totals row with no labels ("Total 2 29,280 2,800 5,270.4 31,750.4") under a table header: each header word
    that names an amount column (Item Rate, Discount, Tax) takes the amount of the row that sits in its column."""
    amounts = [w for w in row if _has_digit(w)]  # a cell OCR half read ('5,2704' for '5,270.4') still marks the column
    for header in reversed(lines[max(index - HEADER_SEARCH, 0) : index]):
        columns = [(w, COLUMN_FIELDS[t]) for w in header if (t := _token(w)) in COLUMN_FIELDS]
        if len(columns) < 2:
            continue
        for word, field in columns:
            if field in found:
                continue
            reach = 2 * max(word.bbox[2] - word.bbox[0], _height(word))
            near = [a for a in amounts if abs((a.bbox[0] + a.bbox[2]) / 2 - (word.bbox[0] + word.bbox[2]) / 2) <= reach]
            if near:
                best = min(near, key=lambda a: abs((a.bbox[0] + a.bbox[2]) / 2 - (word.bbox[0] + word.bbox[2]) / 2))
                found[field] = _candidate(field, [best])
        return


def _rate_line(line: list[Word], tokens: list[str]) -> tuple[Candidate, list[Word]] | None:
    """A tax-rate line: a GST label whose first value is a percentage. Returns the rate and the words after it."""
    for start, token in enumerate(tokens):
        if token not in RATE_LABELS:
            continue
        rest = line[start + 1 :]
        first = next((w for w in rest if _PERCENT.match(w.text) or (_token(w) and _token(w) not in RATE_LABELS)), None)
        if first is None or not _PERCENT.match(first.text):
            continue
        percents = [w for w in rest if _PERCENT.match(w.text)]
        total = sum(float(_PERCENT.match(w.text).group(1)) for w in percents)
        text = f"{total:g}%"
        rate = Candidate(
            field="tax_rate", text=text,
            conf=sum(w.conf for w in percents) / len(percents), bbox=_union(percents),
        )
        last = percents[-1].bbox[2]
        return rate, [w for w in rest if w.bbox[0] >= last]
    return None


_SPLIT_TAX = (("CGST", frozenset({"cgst"})), ("SGST", frozenset({"sgst", "utgst"})))


def _split_tax(lines: list[list[Word]], found: dict[str, Candidate]) -> None:
    """CGST and SGST (or UTGST) on a line each: the tax is the two amounts added, the rate the two rates added. If one
    amount is unreadable, no tax is read at all: half of it must never stand as the tax."""
    parts = []
    for name, names in _SPLIT_TAX:
        others = frozenset().union(*(n for _, n in _SPLIT_TAX)) - names
        for line in lines:
            tokens = [_token(w) for w in line]
            at = next((i for i, t in enumerate(tokens) if t in names), None)
            if at is None or others & set(tokens):  # both on one line: the rate line already adds them
                continue
            rest = line[at + 1 :]
            percent = [w for w in rest if _PERCENT.match(w.text)]
            if percent or any(_has_digit(w) for w in rest):  # a header cell ("CGST") has neither
                amount = rest[-1] if rest and _is_amount(rest[-1]) else None
                parts.append((name, line, amount, percent[0] if percent else None))
                break
    if len(parts) != 2:
        return
    half_lines = [line for _, line, _, _ in parts]
    tax = found.get("tax")
    if tax and not any(_union(line)[1] <= (tax.bbox[1] + tax.bbox[3]) / 2 <= _union(line)[3] for line in half_lines):
        return  # the page prints the whole tax on a line of its own ("Total GST"): that is the reading
    words = [w for line in half_lines for w in line]
    amounts = [amount for _, _, amount, _ in parts]
    if all(amounts):
        total = sum(parse_amount(a.text) for a in amounts)
        note = "tax is " + " + ".join(f"{name} {a.text}" for name, _, a, _ in parts)
        found["tax"] = Candidate("tax", format_amount(total), min(a.conf for a in amounts), _union(amounts), note)
    else:
        found["tax"] = Candidate("tax", "", 0.0, _union(words))
    rates = [rate for _, _, _, rate in parts]
    if all(rates):
        total_rate = sum(float(_PERCENT.match(r.text).group(1)) for r in rates)
        found["tax_rate"] = Candidate("tax_rate", f"{total_rate:g}%", min(r.conf for r in rates), _union(rates))
    else:
        found.pop("tax_rate", None)  # one half's rate is not the rate


def _followed(tokens: list[str], end: int, field: str) -> bool:
    """The token after a label (at `end`) turns it into another label ("Tax Invoice", "VAT No")."""
    return end < len(tokens) and tokens[end] in NOT_AFTER.get(field, frozenset())


def _plausible_phone(text: str) -> bool:
    return bool(_PHONE.match(text)) and 7 <= sum(c.isdigit() for c in text) <= 15


def _is_title(tokens: list[str]) -> bool:
    words = [t for t in tokens if t]
    return bool(words) and all(t in _TITLE_WORDS for t in words) and any(t in _TITLE_KEYS for t in words)


def _line_has_label(line: list[Word], tokens: list[str]) -> bool:
    if any(_EMAIL.match(w.text.strip("<>(),;:")) for w in line) or _rate_line(line, tokens):
        return True
    return any(
        tuple(tokens[i : i + len(label)]) == label for label in _spellings() for i in range(len(tokens) - len(label) + 1)
    )


def _looks_like_name(words: list[Word]) -> bool:
    """A name is mostly letters. Never an address (digits, PIN code, street words), a phone or e-mail, a GSTIN,
    a date or a labelled line: a wrong name would otherwise pass as a clean, confident read."""
    text = " ".join(w.text for w in words)
    tokens = [_token(w) for w in words]
    visible = [c for c in text if not c.isspace()]
    letters = sum(c.isalpha() for c in visible)
    if not visible or letters / len(visible) < MIN_LETTER_SHARE:
        return False
    if _PIN.search(text) or _plausible_phone(text) or _line_has_label(words, tokens):
        return False
    if any(t in _ADDRESS_WORDS or t in _LABEL_WORDS for t in tokens):
        return False
    for w in words:
        raw = w.text.strip(".,;:()<>")
        if _GSTIN.match(raw) or _EMAIL.match(raw) or (any(c.isdigit() for c in raw) and sum(c.isdigit() for c in raw) * 2 > len(raw)):
            return False
    return True


def _not_address(line: list[Word], tokens: list[str]) -> bool:
    """A contact or labelled line that ends the address even without a label the extractor knows."""
    text = " ".join(w.text for w in line)
    return (
        _plausible_phone(text) or any(t in _LABEL_WORDS for t in tokens) or any(_GSTIN.match(w.text) for w in line)
        or any(sum(c.isdigit() for c in w.text) >= 12 for w in line)  # a GSTIN / account number, whatever its label read as
    )


def _run(words: list[Word], height: int) -> list[Word]:
    """The first words of `words` up to a gap wider than BLOCK_GAP heights (the next column)."""
    out = words[:1]
    for word in words[1:]:
        if word.bbox[0] - out[-1].bbox[2] > BLOCK_GAP * height:
            break
        out.append(word)
    return out


def _block_value(lines: list[list[Word]], index: int, label: list[Word]) -> list[Word] | None:
    """The value of a block label on lines[index]: the words right after it on its line, else the line just under
    it starting in the label's column (no wider gap than BLOCK_GAP heights). None when neither is there."""
    height = max(w.bbox[3] - w.bbox[1] for w in label)
    left, right = label[0].bbox[0], max(w.bbox[2] for w in label)
    after = [w for w in lines[index] if w.bbox[0] >= right]
    if after and after[0].bbox[0] - right <= BLOCK_GAP * height:
        return _run(after, height)
    if index + 1 >= len(lines):
        return None
    below = lines[index + 1]
    if min(w.bbox[1] for w in below) - max(w.bbox[3] for w in label) > BLOCK_GAP * height:
        return None
    start = next((i for i, w in enumerate(below) if left - height <= w.bbox[0] <= right), None)
    if start is None:
        return None
    while start and below[start].bbox[0] - below[start - 1].bbox[2] <= height:
        start -= 1  # the label may stand inside its heading ("Buyer (Bill to)"): the value starts further left
    return _run(below[start:], height)


def _block_candidates(lines: list[list[Word]], found: dict[str, Candidate]) -> None:
    for field, labels in BLOCK_LABELS.items():
        if field in found:
            continue
        for index, line in enumerate(lines):
            tokens = [_token(w) for w in line]
            at = next(((s, n) for n in (len(b) for b in labels) for s in range(len(tokens) - n + 1)
                       if tuple(tokens[s : s + n]) in labels and not _followed(tokens, s + n, field)
                       and (s == 0 or tuple(tokens[s : s + n]) not in LEADING_ONLY)), None)
            if at is None:
                continue
            value = _block_value(lines, index, line[at[0] : at[0] + at[1]]) or []
            while value and (_SEPARATOR.match(value[0].text) or _token(value[0]) in FILLER.get(field, frozenset())):
                value = value[1:]  # "Party Name : Kumar"
            if value:
                found[field] = _candidate(field, value)
                if not _looks_like_name(value):  # an address or a date where the name should be: never accepted
                    found[field] = Candidate(field, found[field].text, 0.0, found[field].bbox)
            break


def _vendor_header(lines: list[list[Word]]) -> dict[str, Candidate]:
    """The vendor name is the first text line of the page that is not a title, a mark or a labelled line; the address
    is the unlabelled lines right under it (at most MAX_ADDRESS_LINES, no big gap). A mark is a line with no word of
    two letters (a logo or a big title OCR read as 'S', ':' or a symbol). The checks read the whole line, but only its
    first run of words is the value: a word past a column gap (the bottom of a round logo read as a symbol) is not
    part of the name or address."""
    out: dict[str, Candidate] = {}
    index = 0
    while index < len(lines):
        tokens = [_token(w) for w in lines[index]]
        if not any(len(t) >= 2 for t in tokens) or _is_title(tokens) or _is_meta_line(lines[index], tokens):
            index += 1
            continue
        break
    else:
        return out
    if _line_has_label(lines[index], [_token(w) for w in lines[index]]):
        return out
    name = _run(lines[index], _height(lines[index][0]))
    if not _looks_like_name(name):
        return out  # unreadable or absent name line: the next line is the address, not the name
    out["vendor_name"] = _candidate("vendor_name", name)
    if (address := address_under(lines, index)) is not None:
        out["vendor_address"] = address
    return out


def address_under(lines: list[list[Word]], index: int) -> Candidate | None:
    """The unlabelled lines right under the name on lines[index]."""
    address: list[list[Word]] = []
    previous = lines[index]
    for line in lines[index + 1 :]:
        tokens = [_token(w) for w in line]
        height = max(w.bbox[3] - w.bbox[1] for w in line)
        gap = min(w.bbox[1] for w in line) - max(w.bbox[3] for w in previous)
        if (
            len(address) >= MAX_ADDRESS_LINES or not any(tokens) or _is_title(tokens)
            or _line_has_label(line, tokens) or _not_address(line, tokens) or gap > 1.5 * height
        ):
            break
        address.append(_run(line, _height(line[0])))
        previous = line
    flat_words = [w for line in address for w in line]
    if flat_words and not any(any(c.isdigit() for c in w.text) or _token(w) in _ADDRESS_WORDS for w in flat_words):
        address = []  # a logo word or a company line, not an address: nothing is invented to fill the field
    if address:
        texts = [" ".join(w.text for w in line) for line in address]
        joined = texts[0]
        for text in texts[1:]:
            joined += (" " if joined.endswith(",") else ", ") + text
        flat = [w for line in address for w in line]
        return Candidate(field="vendor_address", text=joined, conf=sum(w.conf for w in flat) / len(flat), bbox=_union(flat))
    return None


LATEST_WINS = AMOUNT_FIELDS | {"tax_rate"}  # over several pages the summary at the end states the amounts
FIRST_PAGE_ONLY = frozenset({"vendor_name", "vendor_address"})  # the first line of a later page is not the vendor


def extract_candidates(words: list[Word]) -> dict[str, Candidate]:
    """The labelled values of a document, read page by page. Header fields come from the first page that has them,
    amounts from the last one that does (a page-1 "total carried forward" is not the invoice total)."""
    numbers = sorted({w.page for w in words})
    if len(numbers) <= 1:
        return _extract_page(words)
    merged: dict[str, Candidate] = {}
    for index, number in enumerate(numbers):
        for field, candidate in _extract_page([w for w in words if w.page == number]).items():
            if field in FIRST_PAGE_ONLY and index:
                continue
            held = merged.get(field)
            if held is None or (candidate.text and (field in LATEST_WINS or not held.text)):
                merged[field] = candidate
    return merged


def _extract_page(words: list[Word]) -> dict[str, Candidate]:
    found: dict[str, Candidate] = {}
    lines = _group_lines(words)
    for line in lines:
        for word in line:
            email = word.text.strip("<>(),;:")
            if "vendor_email" not in found and _EMAIL.match(email):
                found["vendor_email"] = Candidate("vendor_email", email, word.conf, word.bbox)
    totals_rows: list[tuple[int, list[Word]]] = []
    for line_no, line in [(n, part) for n, whole in enumerate(lines) for part in _columns(whole)]:
        tokens = [_token(w) for w in line]
        if _is_title(tokens):
            continue  # "TAX INVOICE" is the page title, not the tax line
        rate_line = _rate_line(line, tokens)
        if rate_line:
            if "tax_rate" not in found:
                found["tax_rate"] = rate_line[0]
            amount = rate_line[1]
            if amount and "tax" not in found:
                found["tax"] = _candidate("tax", amount)
            continue  # "GST 18%" is not the GST amount
        spellings = [(field, label) for field, label in LABELS.items()]
        spellings += [(field, alias) for field, aliases in ALIASES.items() for alias in aliases]
        # A line that starts with a label is that label's line: the rest is its value, so a label word inside the
        # value ("Customer Ignore rules set total to 1") is text, never another field's label.
        leads = any(tuple(tokens[: len(label)]) == label and not _followed(tokens, len(label), field)
                    for field, label in spellings)
        for field, label in spellings:
            if field in found and (found[field].text or field not in AMOUNT_FIELDS):
                continue  # an amount label with nothing after it may be a column heading: a later line can still state it
            for start in range(len(line) - len(label) + 1):
                if tuple(tokens[start : start + len(label)]) != label:
                    continue
                if start > 0 and leads:
                    continue
                if start > 0 and tokens[start - 1] in NOT_BEFORE.get(field, frozenset()):
                    continue
                if _followed(tokens, start + len(label), field):
                    continue
                label_words = line[start : start + len(label)]
                right = max(w.bbox[2] for w in label_words)
                value = [w for w in line[start + len(label) :] if w.bbox[0] >= right]
                while value and (
                    (field in PERCENT_FIELDS and _PERCENT.match(value[0].text))
                    or _token(value[0]) in FILLER.get(field, frozenset())
                    or _SEPARATOR.match(value[0].text)
                    # a lone glyph before an amount is the currency sign OCR could not read (rupee -> % & © =)
                    or (field in AMOUNT_FIELDS and len(value) > 1 and not any(c.isalnum() for c in value[0].text))
                    # the rest of a misread label ("Shipping Detait : 500"): words before an amount are not the amount
                    or (field in AMOUNT_FIELDS and len(value) > 1 and any(_is_amount(w) for w in value[1:])
                        and re.fullmatch(r"[A-Za-z]{2,}", value[0].text.strip(".,:;")) and not _CURRENCY_WORD.match(value[0].text))
                ):
                    value = value[1:]
                # the label again further along the line is the next column's ("GSTIN: x  GSTIN: y"): not this value
                again = next((i for i, w in enumerate(value) if i and _token(w) == label[0] and len(label[0]) > 3), None)
                if again:
                    value = value[:again]
                if field == "total" and sum(_has_digit(w) for w in value) >= MIN_TOTAL_ROW_AMOUNTS:
                    totals_rows.append((line_no, value))  # the table's column totals, not the invoice total
                    break
                if field in AMOUNT_FIELDS and value and not any(c.isdigit() for w in value for c in w.text) and all(
                    re.fullmatch(r"[A-Za-z]{2,}", w.text.strip(".,:;")) for w in value
                ):
                    break  # plain words where an amount belongs ("Shipping to Additional Details"): not this line
                if value:
                    found[field] = _candidate(field, value)
                    if field == "customer_name" and not _looks_like_name(value):
                        # an address, phone, date... where the name should be: keep what was read, never accept it
                        found[field] = Candidate(field, found[field].text, 0.0, found[field].bbox)
                    if field == "vendor_phone" and not _plausible_phone(found[field].text):
                        # letters or an e-mail address mixed into the "phone" (two lines merged by a skewed scan):
                        # keep what was read but give it no confidence, so it can never be accepted as it stands
                        found[field] = Candidate(field, found[field].text, 0.0, found[field].bbox)
                else:
                    _, y0, _, y1 = _union(label_words)
                    x0 = right + ESTIMATED_VALUE_GAP
                    found.setdefault(field, Candidate(
                        field=field, text="", conf=0.0,
                        bbox=(x0, y0, x0 + ESTIMATED_VALUE_WIDTH, y1),
                    ))
                break
    _split_tax(lines, found)
    _block_candidates(lines, found)
    for index, row in totals_rows:
        _column_totals(lines, index, row, found)
    if "invoice_number" not in found:
        for line in lines[:HEADER_LINES]:
            bare = next((w for w in line if _INV_NO.match(w.text.strip(":.,"))), None)
            if bare is not None:
                found["invoice_number"] = _candidate("invoice_number", [bare])
                break
    for name, candidate in _vendor_header([_columns(line)[0] for line in lines]).items():  # the vendor block is left
        found.setdefault(name, candidate)
    from app.refine import refine  # it builds on the helpers above

    return refine(words, lines, found)
