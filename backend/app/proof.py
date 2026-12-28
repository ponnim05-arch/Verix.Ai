"""Independent proof on the page that an amount was READ right, for invoices whose sums cannot be checked.

It says nothing about whether the invoice is genuine. Each proof is a second statement of the same amount, printed somewhere
else on the page: written out in words, given by cash minus change, or printed again on another total or payment line.
"""

from decimal import Decimal

from app.extract import _group_lines, _has_digit, _token
from app.money import parse_amount
from app.ocr import Word
from app.refine import amount_in, total_lines
from app.wording import amount_in_words

SURE = 0.8  # both prints must be read at least this clearly
_PAID = frozenset({"cash", "visa", "mastercard", "master", "card", "paid", "tender", "tendered", "tendor", "payment", "debit", "upi", "paytm", "gpay", "credit"})
_CHANGE = frozenset({"change", "balance"})
_ROUND = (("round",), ("rounded",), ("rounding",), ("roundoff",), ("roundedoff",))


def rounded(words: list[Word]) -> bool:
    """The page has a round-off line: the total is not exactly the sum of its parts, so no part may be worked out from it."""
    return any(_token(w) in {r[0] for r in _ROUND} for w in words)


TWICE = "agreement: the same amount is printed on another"


def total_proofs(reads: list[list[Word]]) -> dict[Decimal, str]:
    """Each amount some second statement on the page supports as the total, with the sentence that says how. One read at a time:
    over several reads together every line would seem to be printed twice. "Printed twice" counts only when no read shows any
    other total: one blurred total misread twice the same way must not outvote a clear one."""
    proofs, totals = {}, set()
    for words in reads:
        found, seen = _proofs(words)
        proofs |= found
        totals |= seen
    return {amount: note for amount, note in proofs.items() if not note.startswith(TWICE) or totals == {amount}}


def _proofs(words: list[Word]) -> tuple[dict[Decimal, str], set[Decimal]]:
    lines = _group_lines(words)
    proofs: dict[Decimal, str] = {}
    printed = [(t.line, amount, t.value.conf) for t in total_lines(lines) if (amount := parse_amount(t.value.text)) is not None]
    payments, changes = [], []
    parts = []  # a subtotal line with the same amount: nothing was added to it
    for index, line in enumerate(lines):
        tokens = [_token(w) for w in line]
        label = set(tokens[:3])
        if "subtotal" in label or ("sub" in label and "total" in label):
            parts += [(index, v)] if (v := _value(line)) is not None else []
        if label & _CHANGE:
            changes += [v] if (v := _value(line)) is not None else []
        elif label & _PAID:
            payments += [(index, v)] if (v := _value(line)) is not None else []
    for index, amount, conf in printed:
        if conf < SURE:
            continue
        again = next((i for i, other, sure in printed if i != index and other == amount and sure >= SURE), None)
        paid = next((i for i, (other, sure) in [*payments, *parts] if i != index and other == amount and sure >= SURE), None)
        if again is not None or paid is not None:
            proofs[amount] = f"{TWICE} {'total' if again is not None else 'subtotal or payment'} line"
    for _, (cash, sure) in payments:
        for change, clear in changes:
            left = cash - change
            if min(sure, clear) >= SURE and change > 0 and any(left == amount for _, amount, _ in printed):
                proofs[left] = f"agreement: paid {cash} less change {change} gives this total"
    written = amount_in_words(" ".join(w.text for w in words))
    if written is not None:
        for whole in {Decimal(written), *(a for _, a, _ in printed if int(a) == written)}:
            proofs[whole] = f"agreement: the amount in words says {written}"
    return proofs, {amount for _, amount, conf in printed if conf >= 0.5}


def _value(line: list[Word]) -> tuple[Decimal, float] | None:
    found = amount_in("total", line[1:]) if any(_has_digit(w) for w in line[1:]) else None
    amount = parse_amount(found.text) if found else None
    return None if amount is None else (amount, found.conf)
