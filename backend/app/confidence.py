"""Per-field confidence and agreement between independent readings."""

from collections import Counter
from typing import Literal

ACCEPT_THRESHOLD = 0.85
RETRY_THRESHOLD = 0.60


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
