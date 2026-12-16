"""Diagnosis of a failing field and the recovery strategy for it. Deterministic, from real data only.

`diagnose` looks at the machine reading, its OCR confidence and what the rules say about it, and returns
one of six error categories, a short `detected_error` and a plain-language `diagnosis`. It never reads the
image and never guesses: with nothing read it says so. `STRATEGIES` is the ordered list of healing strategies
for each category (the healing loop fits it to the field and its attempt limit).
"""

from dataclasses import dataclass
from datetime import date
from typing import Literal

from app.confidence import ACCEPT_THRESHOLD
from app.money import parse_amount
from app.rules import AMOUNT_FIELDS, check_gstin, parse_date, present, rule_inputs, run_rule

ErrorCategory = Literal[
    "ocr_misread", "arithmetic_mismatch", "invalid_format", "missing_value", "low_confidence", "unreadable_region",
]

UNREADABLE_CONF = 0.30  # an OCR word confidence below this means the region itself could not be read

_LABELS = {
    "invoice_number": "invoice number", "date": "date", "customer_name": "customer name",
    "subtotal": "subtotal", "tax": "tax", "total": "total", "gstin": "GSTIN",
    "vendor_name": "vendor name", "vendor_address": "vendor address", "vendor_phone": "vendor phone",
    "vendor_email": "vendor email", "discount": "discount", "shipping": "shipping", "tax_rate": "tax rate",
}

# Ordered healing strategies per category: the re-read steps (image clean-up, enlarged re-read, the PDF text layer,
# a vision model, a constrained re-read of the visible characters), then `derive` (calculate from verified amounts)
# and `history` (earlier verified documents). The healing loop runs the re-reads first in this order, then derive,
# then history, skipping what does not apply to a field (no region, no text layer, no rule to judge a vision
# reading, not an amount, not fillable). A missing value has no region: only the text layer, a calculation or
# history can supply it, so those come first. Nothing is ever invented: every result must pass the gate.
_REST = ("derive", "history")
STRATEGIES: dict[str, tuple[str, ...]] = {
    # blur or noise: clean the image first, then the text layer, a vision model, the visible characters
    "unreadable_region": (
        "enhance_reocr", "preprocess_contrast", "preprocess_binarize", "alt_ocr", "preprocess_deskew",
        "text_layer", "vision_model", "constrained", *_REST,
    ),
    # wrong glyphs: bigger glyphs first (the resolution step), then clean strokes; the visible characters before a model
    "ocr_misread": (
        "alt_ocr", "preprocess_binarize", "enhance_reocr", "preprocess_contrast", "preprocess_deskew",
        "text_layer", "constrained", "vision_model", *_REST,
    ),
    # one digit of an amount is wrong: resolution first
    "arithmetic_mismatch": (
        "alt_ocr", "enhance_reocr", "preprocess_binarize", "preprocess_contrast", "preprocess_deskew",
        "text_layer", "constrained", "vision_model", *_REST,
    ),
    # separators and layout characters: crisp strokes first
    "invalid_format": (
        "preprocess_binarize", "alt_ocr", "enhance_reocr", "preprocess_contrast", "preprocess_deskew",
        "text_layer", "vision_model", "constrained", *_REST,
    ),
    # a plausible but weak reading: lift contrast first
    "low_confidence": (
        "preprocess_contrast", "enhance_reocr", "alt_ocr", "preprocess_binarize", "preprocess_deskew",
        "text_layer", "vision_model", "constrained", *_REST,
    ),
    # nothing on the page to re-read
    "missing_value": ("text_layer", *_REST),
}


def strategy_for(category: str) -> tuple[str, ...]:
    return STRATEGIES[category]


@dataclass(frozen=True)
class Diagnosis:
    category: ErrorCategory
    detected_error: str
    diagnosis: str


def field_label(field: str) -> str:
    return _LABELS.get(field, field)


_label = field_label


def _shown(text: str, limit: int = 60) -> str:
    return text if len(text) <= limit else text[: limit - 3] + "..."


def _low_confidence(label: str, ocr_conf: float | None, why: str) -> Diagnosis:
    if ocr_conf is not None and ocr_conf < ACCEPT_THRESHOLD:
        return Diagnosis(
            "low_confidence",
            f"OCR confidence {ocr_conf:.2f} is below {ACCEPT_THRESHOLD:.2f}",
            f"The {label} was read, but the reader is not sure of it. {why}",
        )
    return Diagnosis("low_confidence", f"No rule could confirm the {label}", why)


def diagnose(
    field: str, reading: str | None, ocr_conf: float | None, texts: dict[str, str | None], today: date,
    *, has_region: bool = True, inclusive: bool = False,
) -> Diagnosis:
    """Classify why `field` is failing. `texts` are the current readings of every field (for the rules)."""
    label = _label(field)
    if not reading:
        if has_region:
            return Diagnosis(
                "unreadable_region",
                f"No legible text was read for the {label}",
                f"The {label} label was found but nothing could be read where its value should be. The region may be "
                "blurred, faded or damaged. VERIX will re-read the region with image clean-up and, if configured, a vision model.",
            )
        return Diagnosis(
            "missing_value",
            f"The {label} was not found on the page",
            f"No {label} label or value could be located, so there is no region to re-read. VERIX does not invent a "
            "value, and it is reported as not recoverable unless another strategy finds it.",
        )
    if ocr_conf is not None and ocr_conf < UNREADABLE_CONF:
        return Diagnosis(
            "unreadable_region",
            f"OCR confidence {ocr_conf:.2f} is too low to trust the {label}",
            f"The reader could barely make out the {label}; what it returned ({_shown(reading)!r}) is probably noise. "
            "VERIX will re-read the region with image clean-up and, if configured, a vision model.",
        )

    trial = {**texts, field: reading}
    if field in AMOUNT_FIELDS:
        if parse_amount(reading) is None:
            return Diagnosis(
                "ocr_misread",
                f"{_shown(reading)!r} is not a valid amount",
                f"The {label} contains characters that cannot be part of an amount (l for 1, O for 0, a stray comma or "
                "symbol). One of them was probably misread. VERIX will re-read the region at a larger size and cleaner.",
            )
        inputs = rule_inputs("totals", trial, inclusive)
        if all(present(f, trial) for f in inputs):
            outcome = run_rule("totals", trial, today, inclusive=inclusive)
            if not outcome.passed:
                return Diagnosis(
                    "arithmetic_mismatch",
                    outcome.detail,
                    f"The amounts on the page do not add up (subtotal, discount, shipping, tax, total), so at least one of them was misread; the {label} is "
                    "the one VERIX re-reads first. A matching value must come from the document, never from arithmetic alone.",
                )
        else:
            missing = [_label(f) for f in inputs if f != field and not present(f, trial)]
            return _low_confidence(
                label, ocr_conf,
                f"The totals check cannot run because {', '.join(missing)} could not be read, so nothing can confirm it.",
            )
    elif field == "date":
        outcome = run_rule("date", trial, today)
        if not outcome.passed:
            if parse_date(reading) is None:
                return Diagnosis(
                    "invalid_format",
                    f"{_shown(reading)!r} is not a date in an accepted format",
                    "The date is not written as dd/mm/yyyy, dd-mm-yyyy or yyyy-mm-dd, or a character was misread. "
                    "VERIX will re-read the region.",
                )
            return Diagnosis(
                "ocr_misread",
                outcome.detail,
                "The date is in the future, which an invoice cannot be: a digit was probably misread. VERIX will re-read the region.",
            )
    elif field == "gstin":
        outcome = check_gstin(reading)
        if not outcome.passed:
            if "check character" in outcome.detail:
                return Diagnosis(
                    "ocr_misread",
                    f"{_shown(reading)!r} has the right layout but fails the GSTIN check character",
                    "The GSTIN has the right layout but its last character does not match the rest, so one character was "
                    "probably misread. VERIX will re-read the region.",
                )
            return Diagnosis(
                "invalid_format",
                f"{_shown(reading)!r} is not a valid GSTIN layout",
                "A GSTIN is 15 characters: 2 digits, 5 letters, 4 digits, 1 letter, 1 entity character, Z and a check "
                "character. A character (O/0, I/1, S/5, B/8) was probably misread. VERIX will re-read the region.",
            )
    return _low_confidence(
        label, ocr_conf, "No rule has confirmed it yet. A clearer re-read that a rule confirms would settle it.",
    )
