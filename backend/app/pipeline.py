"""Pipeline: load -> OCR -> extract -> validate -> recover -> verified result.

A field is VERIFIED only when a confirming rule passes on it. Only fields that have no rule at
all (invoice number, vendor and customer text) fall back to high OCR confidence and no conflict; a field
with a rule whose inputs are missing stays NOT_RECOVERABLE (reason "Awaiting healing": the healing loop
picks it up). A healed value must come from a re-read of the source region AND pass the rules. A value is
never derived from arithmetic alone. A field whose label is not on the page has no record when it is optional
and is NOT_RECOVERABLE ("Not found on the document") when it is not.
"""

import os
import uuid
from decimal import Decimal
from collections.abc import Callable
from datetime import date, datetime, timezone
from pathlib import Path

import numpy as np
import pytesseract

from app.config import FIELDS, OPTIONAL_FIELDS
from app.confidence import ACCEPT_THRESHOLD, decide, level_for, score_field, score_signals
from app.derived import ensure_derived
from app.diagnose import diagnose, strategy_for
from app.events import iso_utc
from app.extract import Candidate, detect_tax_inclusive, extract_candidates, parse_rate
from app.limits import recovery_attempts_from_env
from app.loader import LoadedPage, load_first_page
from app.ocr import Word, ocr_words
from app.recovery import NullVisionProvider, RecoveryBudget, VisionProvider, recover_field
from app.recovery_log import field_events
from app.rules import OPTIONAL_INPUTS, RULE_INPUTS, check_tax_rate, present, rule_inputs, run_rule
from app.schema import (
    Attempt, Confidence, DocumentResult, FieldRecord, FieldStatus, RecoveryEvent, RuleResult, Signal, Source,
    ValidationState,
)

# FIELDS lives in app.config; RULE_INPUTS, present and run_rule live in app.rules.
AWAITING_HEALING = "Awaiting healing"
NOT_FOUND = "Not found on the document"

# gst_rate is a plausibility check: it can fail a field and hint at which reading is the suspect,
# but its tolerance lets a wrong low digit pass, so it never verifies a field or accepts a re-read.
CONFIRMING_RULES = ("totals", "date", "gstin")
RULE_FIELDS = {f for inputs in RULE_INPUTS.values() for f in inputs} | {f for o in OPTIONAL_INPUTS.values() for f in o}

Texts = dict[str, str | None]


_present = present
_run_rule = run_rule


def _applicable(field: str, texts: Texts, today: date, inclusive: bool = False) -> list[RuleResult]:
    """Rules touching `field` whose inputs are all present, evaluated on `texts`."""
    out = []
    for name in RULE_INPUTS:
        inputs = rule_inputs(name, texts, inclusive)
        if field in inputs and all(_present(f, texts) for f in inputs):
            out.append(_run_rule(name, texts, today, inclusive=inclusive))
    return out


def _confirmed(rules: list[RuleResult]) -> bool:
    """True when every applicable rule passed and at least one of them is a confirming rule."""
    return (
        bool(rules)
        and all(r.passed for r in rules)
        and any(r.name in CONFIRMING_RULES for r in rules)
    )


def make_accept(field: str, texts: Texts, today: date, inclusive: bool = False) -> Callable[[str], str | None]:
    """Acceptance of a re-read of `field`: a note only when every applicable rule passes and one is confirming."""

    def accept(text: str) -> str | None:
        rules = _applicable(field, {**texts, field: text}, today, inclusive)
        return "; ".join(r.detail for r in rules) if _confirmed(rules) else None

    return accept


def make_judge(field: str, texts: Texts, today: date, inclusive: bool = False) -> Callable[[str], ValidationState]:
    """How a reading that was not accepted fares: `failed` if a confirming rule fails on it, else `not_checked`."""

    def judge(text: str) -> ValidationState:
        rules = [r for r in _applicable(field, {**texts, field: text}, today, inclusive) if r.name in CONFIRMING_RULES]
        return "failed" if any(not r.passed for r in rules) else "not_checked"

    return judge


def _checkable(field: str, texts: Texts, inclusive: bool = False) -> bool:
    """Could a re-read of `field` be confirmed by a rule (all other inputs present)?"""
    for name in CONFIRMING_RULES:
        inputs = rule_inputs(name, texts, inclusive)
        if field in inputs and all(_present(f, texts) for f in inputs if f != field):
            return True
    return False


def _history(cand: Candidate, attempts: list[Attempt]) -> list[Attempt]:
    """The original read is attempt 1, so the log shows why recovery started."""
    first = Attempt(attempt=1, method="ocr", result=cand.text or None, confidence=cand.conf)
    return [first] + [a.model_copy(update={"attempt": a.attempt + 1}) for a in attempts]


def _norm(text: str | None) -> str | None:
    return text.replace(" ", "") if text is not None else None


def field_confidence(
    record: FieldRecord, candidate_conf: float | None, read_texts: Texts, today: date, inclusive: bool = False
) -> Confidence | None:
    """An estimated confidence in the machine's reading of one field, from real signals only.

    The reading is the final value, else the original reading. With no reading there is no signal at
    all, so the result is None (a missing field never gets a made-up score). Signals:

    - `ocr`: the OCR word confidence (0..1) of the attempt that produced the reading: the latest
      attempt in `recovery_history` whose result equals the reading, else (no history) the extractor's
      `candidate_conf`. A reading with no OCR confidence (a vision-model reading) gets value None.
    - `rules`: only when a confirming rule (totals, date, gstin) covers the field: 1.0 if every such
      rule passed on the readings, 0.0 if any failed or could not be evaluated (a missing input never
      confirms). Absent for a field no confirming rule covers (invoice number, customer name).
      gst_rate is a hint and never counts.
    - `agreement`: only when `recovery_history` holds more than one reading: the share of readings
      (spaces ignored) equal to the final reading. Absent for a single reading.

    The score is `confidence.score_signals` (0.5 ocr + 0.3 rules + 0.2 agreement, renormalised over
    the signals that exist). It is always `estimated`: a rough indicator, never a probability.
    """
    reading = record.final_value if record.final_value is not None else record.original_value
    if reading is None:
        return None
    target = _norm(reading)

    ocr_value: float | None = None
    if record.recovery_history:
        for attempt in reversed(record.recovery_history):
            if _norm(attempt.result) == target and attempt.confidence is not None:
                ocr_value = attempt.confidence
                break
    else:
        ocr_value = candidate_conf
    if ocr_value is not None:
        ocr_note = f"OCR word confidence {ocr_value:.2f} of the {'final' if record.final_value else 'unverified'} reading"
    else:
        ocr_note = "no OCR confidence exists for this reading (vision model or unmatched); the OCR term counts as 0"
    signals = [Signal(name="ocr", value=ocr_value, note=ocr_note)]

    rules_value: float | None = None
    covering = [name for name in CONFIRMING_RULES if record.field in rule_inputs(name, read_texts, inclusive)]
    if covering:
        notes, ok = [], True
        for name in covering:
            if all(_present(f, read_texts) for f in rule_inputs(name, read_texts, inclusive)):
                outcome = run_rule(name, read_texts, today, inclusive=inclusive)
                notes.append(f"{name} {'passed' if outcome.passed else 'failed'}")
                ok = ok and outcome.passed
            else:  # a rule that cannot be evaluated has not confirmed anything
                notes.append(f"{name} could not be evaluated (an input is missing)")
                ok = False
        rules_value = 1.0 if ok else 0.0
        signals.append(Signal(name="rules", value=rules_value, note="; ".join(notes)))

    agreement_value: float | None = None
    readings = [_norm(a.result) for a in record.recovery_history if a.result]
    if len(readings) > 1:
        agreement_value = readings.count(target) / len(readings)
        signals.append(Signal(
            name="agreement", value=agreement_value,
            note=f"{readings.count(target)} of {len(readings)} independent readings equal this value",
        ))

    score = score_signals(ocr_value, rules_value, agreement_value)
    return Confidence(
        score=round(score, 4), level=level_for(score), signals=signals, estimated=True,
        method="weighted mean of the available signals: 0.5 ocr + 0.3 rules + 0.2 agreement (estimate)",
    )


class OcrUnavailable(Exception):
    """Tesseract is not installed or not runnable: nothing can be read, so say so."""


def _safe_ocr(image: np.ndarray, warnings: list[str]) -> list[Word]:
    try:
        return ocr_words(image)
    except pytesseract.TesseractNotFoundError as exc:
        raise OcrUnavailable("Tesseract OCR is not installed or not on the PATH") from exc
    except Exception as exc:  # an unreadable page must not crash the pipeline, but must be said
        warnings.append(f"OCR failed on page 1: {exc}")
        return []


def process_document(
    path: Path,
    *,
    vision: VisionProvider | None = None,
    budget: RecoveryBudget | None = None,
    today: date | None = None,
    loaded: LoadedPage | None = None,
    now: Callable[[], datetime] | None = None,
) -> DocumentResult:
    vision = vision or NullVisionProvider()
    budget = budget or RecoveryBudget(max_attempts=recovery_attempts_from_env(os.environ))
    today = today or date.today()
    clock_now = now or (lambda: datetime.now(timezone.utc))
    path = Path(path)
    loaded = loaded or load_first_page(path)
    image = loaded.image
    warnings = [f"Only page 1 of {loaded.page_count} processed"] if loaded.page_count > 1 else []

    ocr_found = _safe_ocr(image, warnings)
    candidates = extract_candidates(ocr_found)
    inclusive = detect_tax_inclusive(ocr_found)
    # A key means "the page has this line": an optional line the page does not print has no key, so the
    # totals check does not read it (an unreadable printed discount, by contrast, has a None value).
    texts: Texts = {
        f: (candidates[f].text or None) if f in candidates else None
        for f in FIELDS if f in candidates or f not in OPTIONAL_FIELDS
    }
    records: dict[str, FieldRecord] = {}
    conflicted: set[str] = set()
    trails: dict[str, tuple] = {}  # field -> (diagnosis, outcome, OCR confidence of the original reading)

    for field in FIELDS:
        if field not in candidates and field not in OPTIONAL_FIELDS:
            records[field] = FieldRecord(
                field=field, original_value=None, final_value=None,
                status=FieldStatus.NOT_RECOVERABLE, reason=NOT_FOUND,
            )

    def source(field: str) -> Source:
        return Source(page=1, bbox=candidates[field].bbox)

    def verified_by_rules(field: str, rules: list[RuleResult]) -> None:
        cand = candidates[field]
        records[field] = FieldRecord(
            field=field, original_value=cand.text, final_value=cand.text,
            status=FieldStatus.VERIFIED, method="ocr", source=source(field),
            checks_passed=[f"{r.name}: {r.detail}" for r in rules],
        )

    if "tax_rate" in candidates:  # the printed rate is checked by format alone; no other field depends on it
        cand = candidates["tax_rate"]
        rate = parse_rate(cand.text)
        rule = check_tax_rate(Decimal(f"{rate:g}") if rate is not None else None)
        if rule.passed and decide(score_field(cand.conf, True, 1, 1)) == "accept":
            verified_by_rules("tax_rate", [rule])
        else:
            records["tax_rate"] = FieldRecord(
                field="tax_rate", original_value=cand.text or None, final_value=None,
                status=FieldStatus.NOT_RECOVERABLE, reason=AWAITING_HEALING, source=source("tax_rate"),
            )

    pending = [f for f in FIELDS if f in candidates and f != "tax_rate"]
    while pending:
        for field in list(pending):
            rules = _applicable(field, texts, today, inclusive)
            if not rules:
                continue
            if all(r.passed for r in rules):
                score = score_field(candidates[field].conf, True, 1, 1)
                if _confirmed(rules) and decide(score) == "accept":
                    verified_by_rules(field, rules)
                    pending.remove(field)
            else:
                conflicted.add(field)
        if not pending:
            break

        eligible = [f for f in pending if _checkable(f, texts, inclusive)]
        if not eligible:
            for field in pending:
                cand = candidates[field]
                weak_ok = field not in RULE_FIELDS  # a field with a rule needs that rule to pass
                if weak_ok and field not in conflicted and cand.text and cand.conf >= ACCEPT_THRESHOLD:
                    records[field] = FieldRecord(
                        field=field, original_value=cand.text, final_value=cand.text,
                        status=FieldStatus.VERIFIED, method="ocr", source=source(field),
                        checks_passed=[
                            f"ocr_confidence: {cand.conf:.2f} >= {ACCEPT_THRESHOLD:.2f}, no conflict (no cross-check rule applicable)"
                        ],
                    )
                else:
                    records[field] = FieldRecord(
                        field=field, original_value=cand.text or None, final_value=None,
                        status=FieldStatus.NOT_RECOVERABLE, reason=AWAITING_HEALING, source=source(field),
                    )
            break

        def exonerated(field: str) -> bool:
            return any(r.passed for r in _applicable(field, texts, today, inclusive))

        suspect = min(
            eligible,
            key=lambda f: (exonerated(f), candidates[f].conf, FIELDS.index(f)),
        )
        cand = candidates[suspect]

        original_conf = cand.conf if cand.text else None
        diag = diagnose(suspect, cand.text or None, original_conf, texts, today, has_region=True, inclusive=inclusive)
        outcome = recover_field(
            image, suspect, cand.bbox, accept=make_accept(suspect, texts, today, inclusive), vision=vision, budget=budget,
            steps=strategy_for(diag.category), judge=make_judge(suspect, texts, today, inclusive),
        )
        trails[suspect] = (diag, outcome, original_conf)
        if outcome.value is not None:
            texts[suspect] = outcome.value
            records[suspect] = FieldRecord(
                field=suspect, original_value=cand.text or None, final_value=outcome.value,
                status=FieldStatus.HEALED, method=outcome.attempts[-1].method, source=source(suspect),
                recovery_history=_history(cand, outcome.attempts), checks_passed=[outcome.verification],
            )
        else:
            texts[suspect] = None  # an unverified reading must not vouch for other fields
            records[suspect] = FieldRecord(
                field=suspect, original_value=cand.text or None, final_value=None,
                status=FieldStatus.NOT_RECOVERABLE, reason=AWAITING_HEALING, source=source(suspect),
                recovery_history=_history(cand, outcome.attempts),
            )
        pending.remove(suspect)

    ordered = [records[f] for f in FIELDS if f in records]
    read_texts: Texts = {
        r.field: r.final_value if r.final_value is not None else r.original_value for r in ordered
    }
    stamp = iso_utc(clock_now())
    recovery_events: list[RecoveryEvent] = []
    for r in ordered:
        trail = trails.get(r.field)
        if trail is None:
            continue
        diag, outcome, conf = trail
        recovery_events += field_events(
            run=0, field=r.field, original_value=r.original_value, original_conf=conf, diagnosis=diag,
            attempts=outcome.attempts, validations=outcome.validations, recovered=outcome.value is not None, at=stamp,
        )
    ordered = [
        r.model_copy(update={
            "confidence": field_confidence(
                r, candidates[r.field].conf if r.field in candidates else None, read_texts, today, inclusive
            )
        })
        for r in ordered
    ]
    final_texts: Texts = {r.field: r.final_value for r in ordered}
    result = DocumentResult(
        id=uuid.uuid4().hex,
        filename=path.name,
        fields=ordered,
        rule_results=[_run_rule(name, final_texts, today, inclusive=inclusive) for name in RULE_INPUTS],
        tax_inclusive=inclusive,
        warnings=warnings,
        recovery_events=recovery_events,
        validated_on=today.isoformat(),
    )
    return ensure_derived(result, today)
