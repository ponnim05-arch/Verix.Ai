"""Per-field confidence and agreement between independent readings."""

from collections import Counter
from typing import Literal

ACCEPT_THRESHOLD = 0.85
RETRY_THRESHOLD = 0.60


W_OCR, W_RULES, W_AGREEMENT = 0.5, 0.3, 0.2
HIGH_LEVEL = 0.85
MEDIUM_LEVEL = 0.60


def level_for(score: float) -> Literal["high", "medium", "low"]:
    if score >= HIGH_LEVEL:
        return "high"
    return "medium" if score >= MEDIUM_LEVEL else "low"


def score_signals(ocr: float | None, rules: float | None, agreement: float | None) -> float:
    """Weighted mean (0.5 ocr, 0.3 rules, 0.2 agreement) over only the signals that really exist.

    `rules` / `agreement` are None when no rule covers the field / only one reading exists: they are
    left out and the remaining weights are renormalised, so a missing signal is neither a bonus nor a
    penalty. `ocr` is None when the final reading has no OCR confidence (e.g. a vision-model reading):
    the OCR term then counts as 0, because nothing corroborates the reading that way.
    This replaces score_field's built-in 0.5 for "no rule" and its full agreement for a lone reading,
    which would be invented numbers when shown to a person.
    """
    weights = W_OCR
    total = W_OCR * (ocr if ocr is not None else 0.0)
    if rules is not None:
        weights += W_RULES
        total += W_RULES * rules
    if agreement is not None:
        weights += W_AGREEMENT
        total += W_AGREEMENT * agreement
    return max(0.0, min(1.0, total / weights))


def score_field(
    ocr_conf: float, rules_ok: bool | None, agreeing: int, total_methods: int
) -> float:
    """0.5 * OCR confidence + 0.3 * rule result (1 / 0 / 0.5 if no rule) + 0.2 * agreement."""
    rule_term = 0.5 if rules_ok is None else (1.0 if rules_ok else 0.0)
    agreement = agreeing / total_methods if total_methods else 0.0
    return 0.5 * ocr_conf + 0.3 * rule_term + 0.2 * agreement


def decide(score: float) -> Literal["accept", "retry", "review"]:
    if score >= ACCEPT_THRESHOLD:
        return "accept"
    if score >= RETRY_THRESHOLD:
        return "retry"
    return "review"


def consensus(readings: list[str | None]) -> tuple[str | None, int]:
    """A value wins only if seen at least twice and by more than half of the real readings."""
    counts = Counter(r.replace(" ", "") for r in readings if r is not None)
    if not counts:
        return None, 0
    value, count = counts.most_common(1)[0]
    if count >= 2 and count > sum(counts.values()) / 2:
        return value, count
    return None, count
