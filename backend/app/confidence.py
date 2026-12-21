"""Per-field confidence and agreement between independent readings."""

from collections import Counter
from typing import Literal

ACCEPT_THRESHOLD = 0.85
RETRY_THRESHOLD = 0.60


W_OCR, W_RULES, W_AGREEMENT = 0.5, 0.3, 0.2
# When the totals equation (or the printed-rate check) confirms an amount, the rule is the strongest evidence there is:
# one misread digit breaks the sum to the cent, and Tesseract's word score is often low on a perfectly read number
# (bold white-on-blue figures, a small font). The rule then carries more weight than the word score. Only arithmetic
# gets this lift: a date or a GSTIN that merely has the right format does not prove its digits.
W_OCR_ARITH, W_RULES_ARITH, W_AGREEMENT_ARITH = 0.30, 0.55, 0.15
HIGH_LEVEL = 0.85
MEDIUM_LEVEL = 0.60


def level_for(score: float) -> Literal["high", "medium", "low"]:
    if score >= HIGH_LEVEL:
        return "high"
    return "medium" if score >= MEDIUM_LEVEL else "low"


def score_signals(
    ocr: float | None, rules: float | None, agreement: float | None, arithmetic: bool = False
) -> float:
    """Weighted mean (0.5 ocr, 0.3 rules, 0.2 agreement) over only the signals that really exist.

    A signal that is None does not exist for this reading and is left out; the remaining weights are renormalised,
    so a missing signal is neither a bonus nor a penalty. `ocr` is None for a reading no OCR engine produced (a
    vision-model reading): a vision model reports no comparable confidence, so there is no OCR term rather than a
    term of 0. The caller (`heal.field_confidence`) then always supplies `agreement`, 0.0 when no second method read
    the same value, so a lone model answer is never scored on the rules alone.
    """
    if arithmetic and rules == 1.0 and ocr is not None:  # a lone model answer (no OCR term) keeps the cautious weights
        terms = [(W_OCR_ARITH, ocr), (W_RULES_ARITH, rules), (W_AGREEMENT_ARITH, agreement)]
    else:
        terms = [(W_OCR, ocr), (W_RULES, rules), (W_AGREEMENT, agreement)]
    weights = sum(w for w, v in terms if v is not None)
    if not weights:
        return 0.0
    return max(0.0, min(1.0, sum(w * v for w, v in terms if v is not None) / weights))


def score_field(
    ocr_conf: float, rules_ok: bool | None, agreeing: int, total_methods: int
) -> float:
    """0.5 * OCR confidence + 0.3 * rule result (1 / 0 / 0.5 if no rule) + 0.2 * agreement."""
    rule_term = 0.5 if rules_ok is None else (1.0 if rules_ok else 0.0)
    agreement = agreeing / total_methods if total_methods else 0.0
    return 0.5 * ocr_conf + 0.3 * rule_term + 0.2 * agreement


def decide(score: float) -> Literal["accept", "retry", "reject"]:
    if score >= ACCEPT_THRESHOLD:
        return "accept"
    if score >= RETRY_THRESHOLD:
        return "retry"
    return "reject"


def consensus(readings: list[str | None]) -> tuple[str | None, int]:
    """A value wins only if seen at least twice and by more than half of the real readings."""
    counts = Counter(r.replace(" ", "") for r in readings if r is not None)
    if not counts:
        return None, 0
    value, count = counts.most_common(1)[0]
    if count >= 2 and count > sum(counts.values()) / 2:
        return value, count
    return None, count
