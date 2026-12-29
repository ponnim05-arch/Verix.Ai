"""Amounts written out in words ('four lakh twelve thousand five hundred' -> 412500)."""

import re

_UNITS = {w: i for i, w in enumerate(
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split())}
_TENS = {w: 10 * i for i, w in enumerate("twenty thirty forty fifty sixty seventy eighty ninety".split(), 2)} | {"fourty": 40}
_SCALES = {"thousand": 10**3, "lakh": 10**5, "lakhs": 10**5, "lac": 10**5, "lacs": 10**5, "million": 10**6, "crore": 10**7, "crores": 10**7}

NUMBER_WORDS = frozenset({*_UNITS, *_TENS, *_SCALES, "hundred", "and"})


def words_to_number(words: list[str]) -> int | None:
    """'four lakh twelve thousand five hundred' -> 412500. None when the words are not one well-formed number."""
    total = current = 0
    last_scale = None
    for word in words:
        if word in _UNITS:
            current += _UNITS[word]
        elif word in _TENS:
            current += _TENS[word]
        elif word == "hundred":
            if not 1 <= current <= 99:
                return None
            current *= 100
        elif word in _SCALES:
            scale = _SCALES[word]
            if current == 0 or (last_scale is not None and scale >= last_scale):
                return None
            total, current, last_scale = total + current * scale, 0, scale
        elif word != "and":
            return None
    return total + current if words else None


def amount_in_words(text: str) -> int | None:
    """The one amount written out in words on the page. None when there is none, or when it is not clear which it is."""
    runs, run = [], []
    for word in [*re.findall(r"[a-z]+", text.lower()), ""]:
        if word in NUMBER_WORDS:
            run.append(word)
            continue
        while run and run[-1] == "and":
            run.pop()
        while run and run[0] == "and":
            run.pop(0)
        if len(run) >= 2 and any(w == "hundred" or w in _SCALES for w in run):
            runs.append(run)
        run = []
    values = {v for r in runs if (v := words_to_number(r)) is not None}
    return values.pop() if len(values) == 1 else None
