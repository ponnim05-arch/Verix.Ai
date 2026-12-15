"""Find labelled values in OCR words: each label's value is what follows it on the same line."""

import re
from dataclasses import dataclass

from app.ocr import BBox, Word

# field -> label tokens (lowercase letters only), matched as an exact token sequence
LABELS: dict[str, tuple[str, ...]] = {
    "invoice_number": ("invoice", "no"),
    "date": ("date",),
    "customer_name": ("customer",),
    "subtotal": ("subtotal",),
    "tax": ("gst",),
    "total": ("total",),
    "gstin": ("gstin",),
}
# Extra spellings of a label ("Sub Total" is the subtotal, never the total).
ALIASES: dict[str, tuple[tuple[str, ...], ...]] = {"subtotal": (("sub", "total"),)}
# Token that, directly before a label, makes it a different label ("Due Date" is not the date).
NOT_BEFORE: dict[str, frozenset[str]] = {
    "date": frozenset({"due"}),
    "total": frozenset({"sub"}),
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
    return re.sub(r"[^a-z]", "", word.text.lower())


def _center(word: Word) -> float:
    return (word.bbox[1] + word.bbox[3]) / 2


def _group_lines(words: list[Word]) -> list[list[Word]]:
    lines: list[list[Word]] = []
    for word in sorted(words, key=_center):
        height = word.bbox[3] - word.bbox[1]
        if lines and abs(_center(word) - _center(lines[-1][-1])) <= 0.6 * height:
            lines[-1].append(word)
        else:
            lines.append([word])
    for line in lines:
        line.sort(key=lambda w: w.bbox[0])
    return lines


def _union(words: list[Word]) -> BBox:
    return (
        min(w.bbox[0] for w in words),
        min(w.bbox[1] for w in words),
        max(w.bbox[2] for w in words),
        max(w.bbox[3] for w in words),
    )


def extract_candidates(words: list[Word]) -> dict[str, Candidate]:
    found: dict[str, Candidate] = {}
    for line in _group_lines(words):
        tokens = [_token(w) for w in line]
        spellings = [(field, label) for field, label in LABELS.items()]
        spellings += [(field, alias) for field, aliases in ALIASES.items() for alias in aliases]
        for field, label in spellings:
            if field in found:
                continue
            for start in range(len(line) - len(label) + 1):
                if tuple(tokens[start : start + len(label)]) != label:
                    continue
                if start > 0 and tokens[start - 1] in NOT_BEFORE.get(field, frozenset()):
                    continue
                label_words = line[start : start + len(label)]
                right = max(w.bbox[2] for w in label_words)
                value = [w for w in line[start + len(label) :] if w.bbox[0] >= right]
                if value:
                    found[field] = Candidate(
                        field=field,
                        text=" ".join(w.text for w in value),
                        conf=sum(w.conf for w in value) / len(value),
                        bbox=_union(value),
                    )
                else:
                    _, y0, _, y1 = _union(label_words)
                    x0 = right + ESTIMATED_VALUE_GAP
                    found[field] = Candidate(
                        field=field, text="", conf=0.0,
                        bbox=(x0, y0, x0 + ESTIMATED_VALUE_WIDTH, y1),
                    )
                break
    return found
