"""The currency a page is in, and the rupee sign.

Tesseract has no rupee glyph: it reads the sign as a euro, dollar, percent or copyright sign, or drops it. So a sign
alone is weak evidence and a written code (Rs., INR, USD) is strong. On a page with a word only Indian invoices print
(GSTIN, CGST, SGST, IGST) and no foreign code, any sign in front of an amount is the rupee sign. An Indian exporter's dollar invoice says USD or US$.
"""

import re

from app.extract import GST_WORDS, _token
from app.money import _STRAY
from app.ocr import Word

INDIAN_WORDS = GST_WORDS - {"gst"}  # Australia, Singapore and others print a GST too
MIXED = "mixed"  # the page shows more than one currency: which one the total is in is not certain
CODES = frozenset({
    "USD", "EUR", "GBP", "AED", "SGD", "AUD", "CAD", "JPY", "CNY", "CHF", "SAR", "QAR", "OMR", "KWD", "MYR", "NZD",
    "HKD", "LKR", "NPR", "BDT", "THB", "ZAR",
})
SIGNS = {"$": "USD", "€": "EUR", "£": "GBP"}
_RUPEE = re.compile(r"^(?:₹|rs\.?(?=\d|$)|inr(?=\d|$))", re.IGNORECASE)
_CODE = re.compile(r"^([A-Z]{3})(?=\d|$)")
_SIGN = re.compile(r"(?:^([$€£])(?=[\d.,]|$)|(?<=\d)([$€£])$)")
_LEAD = re.compile(rf"^\s*(?:(?:{_STRAY}|[$€£₹])\s*)+(?=\d)")


def _written(text: str) -> str | None:
    """The currency a word writes out (Rs., INR, the rupee sign, USD, US$), never a bare foreign sign."""
    text = text.strip("():;,")
    if _RUPEE.match(text):
        return "INR"
    if text.upper().startswith("US$"):
        return "USD"
    code = _CODE.match(text)
    return code.group(1) if code and code.group(1) in CODES else None


def page_currency(words: list[Word], total: str | None = None) -> str | None:
    """An ISO code, MIXED, or None when nothing on the page says. `total` is the text read as the invoice total: a
    currency written on it settles a page that also shows a conversion."""
    texts = [w.text for w in words]
    for text in (total or "").split():
        if found := _written(text):
            return found
    written: set[str] = set()
    for i, text in enumerate(texts):
        found = _written(text)
        beside = texts[max(i - 1, 0) : i + 2]  # "CAD drawings" is not a currency: a code stands next to a number
        if found and (found == "INR" or any(any(c.isdigit() for c in t) for t in beside)):
            written.add(found)
    if written:
        return written.pop() if len(written) == 1 else MIXED
    if any(_token(w) in INDIAN_WORDS for w in words):
        return "INR"
    signs = {SIGNS[m.group(1) or m.group(2)] for t in texts if (m := _SIGN.search(t.strip("():;,")))}
    if not signs:
        return None
    return signs.pop() if len(signs) == 1 else MIXED


def with_rupee_sign(text: str) -> str:
    """An amount of a rupee page with whatever sign OCR read in front of it replaced by the rupee sign."""
    return _LEAD.sub("₹", text)
