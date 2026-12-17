"""Find labelled values in OCR words: each label's value is what follows it on the same line."""

import re
from dataclasses import dataclass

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
    "invoice_number": (("invoice", "#"), ("invoice#",), ("invoice", "number"), ("inv", "no"), ("inv", "#"), ("inv#",)),
    "subtotal": (("sub", "total"),),
    "tax": (("igst",), ("vat",), ("tax",)),
    "total": (("amount", "due"), ("balance", "due")),
    "shipping": (("freight",), ("delivery",)),
    "vendor_phone": (("tel",), ("telephone",), ("mobile",), ("ph",)),
}
# Labels of a block whose value is the line UNDER the label, in the label's column (or right after it on its line):
# "BILL TO" / "John Smith" next to a "SHIP TO" block. Never a leading label of its line.
BLOCK_LABELS: dict[str, tuple[tuple[str, ...], ...]] = {
    "customer_name": (("bill", "to"), ("billto",), ("billed", "to"), ("sold", "to")),
}
BLOCK_GAP = 2  # in label heights: a wider gap ends the value (the next column) or separates the line under it
# Words dropped from the front of a value: "Shipping Charges Rs. 50", "Discount (10%) Rs. 100", "Mobile No 98..."
FILLER: dict[str, frozenset[str]] = {
    "total": frozenset({"due", "amount", "payable"}),
    "discount": frozenset({"charges", "charge", "amount"}),
    "shipping": frozenset({"charges", "charge", "fee", "fees"}),
    "vendor_phone": frozenset({"no", "number"}),
}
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
    "proforma", "retail", "credit", "debit", "note", "for", "recipient", "transporter",
})
_TITLE_KEYS = frozenset({"invoice", "bill", "receipt", "memo"})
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
    "date": frozenset({"due"}),
    "total": frozenset({"sub"}),
}
# Token that, directly after a label, makes it something else ("Tax Invoice", "Tax ID", "VAT No" are not the tax).
NOT_AFTER: dict[str, frozenset[str]] = {
    "tax": frozenset({"invoice", "id", "no", "number", "reg", "registration", "exempt"}),
    "total": frozenset({"tax", "gst", "vat", "qty", "quantity", "items"}),  # "Total Tax 9.06" is the tax line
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


def _union(words: list[Word]) -> BBox:
    return (
        min(w.bbox[0] for w in words),
        min(w.bbox[1] for w in words),
        max(w.bbox[2] for w in words),
        max(w.bbox[3] for w in words),
    )


def _candidate(field: str, words: list[Word]) -> Candidate:
    return Candidate(
        field=field, text=" ".join(w.text for w in words),
        conf=sum(w.conf for w in words) / len(words), bbox=_union(words),
    )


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
    spellings = [label for label in LABELS.values()] + [a for aliases in ALIASES.values() for a in aliases]
    spellings += [b for blocks in BLOCK_LABELS.values() for b in blocks]
    return any(
        tuple(tokens[i : i + len(label)]) == label for label in spellings for i in range(len(tokens) - len(label) + 1)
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
    return _plausible_phone(text) or any(t in _LABEL_WORDS for t in tokens) or any(_GSTIN.match(w.text) for w in line)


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
    start = next((w for w in below if left - height <= w.bbox[0] <= right), None)
    return _run([w for w in below if w.bbox[0] >= start.bbox[0]], height) if start else None


def _block_candidates(lines: list[list[Word]], found: dict[str, Candidate]) -> None:
    for field, labels in BLOCK_LABELS.items():
        if field in found:
            continue
        for index, line in enumerate(lines):
            tokens = [_token(w) for w in line]
            at = next(((s, n) for n in (len(b) for b in labels) for s in range(len(tokens) - n + 1)
                       if tuple(tokens[s : s + n]) in labels), None)
            if at is None:
                continue
            value = _block_value(lines, index, line[at[0] : at[0] + at[1]])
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
        if not any(len(t) >= 2 for t in tokens) or _is_title(tokens):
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
    if address:
        texts = [" ".join(w.text for w in line) for line in address]
        joined = texts[0]
        for text in texts[1:]:
            joined += (" " if joined.endswith(",") else ", ") + text
        flat = [w for line in address for w in line]
        out["vendor_address"] = Candidate(
            field="vendor_address", text=joined, conf=sum(w.conf for w in flat) / len(flat), bbox=_union(flat)
        )
    return out


def extract_candidates(words: list[Word]) -> dict[str, Candidate]:
    found: dict[str, Candidate] = {}
    lines = _group_lines(words)
    for line in lines:
        for word in line:
            email = word.text.strip("<>(),;:")
            if "vendor_email" not in found and _EMAIL.match(email):
                found["vendor_email"] = Candidate("vendor_email", email, word.conf, word.bbox)
    for line in lines:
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
            if field in found:
                continue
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
                ):
                    value = value[1:]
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
                    found[field] = Candidate(
                        field=field, text="", conf=0.0,
                        bbox=(x0, y0, x0 + ESTIMATED_VALUE_WIDTH, y1),
                    )
                break
    _block_candidates(lines, found)
    for name, candidate in _vendor_header(lines).items():
        found.setdefault(name, candidate)
    return found
