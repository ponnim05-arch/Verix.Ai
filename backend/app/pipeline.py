"""Pipeline: load -> OCR -> extract -> validate -> recover -> verified result.

A field is VERIFIED only when a confirming rule passes on it. Only fields that have no rule at
all (invoice number, customer name) fall back to high OCR confidence and no conflict; a field
with a rule whose inputs are missing goes to human review. A recovered value must come from a re-read of the
source region AND pass the rules. A value is never derived from arithmetic alone.
"""

import os
import uuid
from collections.abc import Callable
from datetime import date, datetime, timezone
from pathlib import Path

import numpy as np
import pytesseract

from app.config import FIELDS
from app.confidence import ACCEPT_THRESHOLD, decide, level_for, score_field, score_signals
from app.derived import ensure_derived
from app.diagnose import diagnose, strategy_for
from app.events import iso_utc
from app.extract import Candidate, extract_candidates
from app.limits import recovery_attempts_from_env
from app.loader import LoadedPage, load_first_page
from app.ocr import Word, ocr_words
from app.recovery import NullVisionProvider, RecoveryBudget, VisionProvider, recover_field
from app.recovery_log import field_events
from app.rules import RULE_INPUTS, present, run_rule
from app.schema import (
    Attempt, Confidence, DocumentResult, FieldRecord, FieldStatus, RecoveryEvent, RuleResult, Signal, Source,
    ValidationState,
)
from app.suggest import make_suggestion

# FIELDS lives in app.config; RULE_INPUTS, present and run_rule live in app.rules.

# gst_rate is a plausibility check: it can fail a field and hint at which reading is the suspect,
# but its tolerance lets a wrong low digit pass, so it never verifies a field or accepts a re-read.
CONFIRMING_RULES = ("totals", "date", "gstin")
RULE_FIELDS = {f for inputs in RULE_INPUTS.values() for f in inputs}

Texts = dict[str, str | None]


_present = present
_run_rule = run_rule


def _applicable(field: str, texts: Texts, today: date) -> list[RuleResult]:
    """Rules touching `field` whose inputs are all present, evaluated on `texts`."""
    return [
        _run_rule(name, texts, today)
        for name, inputs in RULE_INPUTS.items()
        if field in inputs and all(_present(f, texts) for f in inputs)
    ]


def _confirmed(rules: list[RuleResult]) -> bool:
    """True when every applicable rule passed and at least one of them is a confirming rule."""
    return (
        bool(rules)
        and all(r.passed for r in rules)
        and any(r.name in CONFIRMING_RULES for r in rules)
    )


def make_accept(field: str, texts: Texts, today: date) -> Callable[[str], str | None]:
    """Acceptance of a re-read of `field`: a note only when every applicable rule passes and one is confirming."""

    def accept(text: str) -> str | None:
        rules = _applicable(field, {**texts, field: text}, today)
        return "; ".join(r.detail for r in rules) if _confirmed(rules) else None

    return accept


def make_judge(field: str, texts: Texts, today: date) -> Callable[[str], ValidationState]:
    """How a reading that was not accepted fares: `failed` if a confirming rule fails on it, else `not_checked`."""

    def judge(text: str) -> ValidationState:
        rules = [r for r in _applicable(field, {**texts, field: text}, today) if r.name in CONFIRMING_RULES]
        return "failed" if any(not r.passed for r in rules) else "not_checked"

    return judge


def _checkable(field: str, texts: Texts) -> bool:
    """Could a re-read of `field` be confirmed by a rule (all other inputs present)?"""
    return any(
        field in inputs and all(_present(f, texts) for f in inputs if f != field)
        for name, inputs in RULE_INPUTS.items()
        if name in CONFIRMING_RULES
    )


def _history(cand: Candidate, attempts: list[Attempt]) -> list[Attempt]:
    """The original read is attempt 1, so the log shows why recovery started."""
    first = Attempt(attempt=1, method="ocr", result=cand.text or None, confidence=cand.conf)
    return [first] + [a.model_copy(update={"attempt": a.attempt + 1}) for a in attempts]


def _norm(text: str | None) -> str | None:
    return text.replace(" ", "") if text is not None else None


def field_confidence(
    record: FieldRecord, candidate_conf: float | None, read_texts: Texts, today: date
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
    covering = [name for name in CONFIRMING_RULES if record.field in RULE_INPUTS[name]]
    if covering:
        notes, ok = [], True
        for name in covering:
            if all(_present(f, read_texts) for f in RULE_INPUTS[name]):
                outcome = run_rule(name, read_texts, today)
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

    candidates = extract_candidates(_safe_ocr(image, warnings))
    texts: Texts = {f: (candidates[f].text or None) if f in candidates else None for f in FIELDS}
    records: dict[str, FieldRecord] = {}
    conflicted: set[str] = set()
    trails: dict[str, tuple] = {}  # field -> (diagnosis, outcome, OCR confidence of the original reading)

    for field in FIELDS:
        if field not in candidates:
            records[field] = FieldRecord(
                field=field, original_value=None, final_value=None,
                status=FieldStatus.NEEDS_REVIEW,
            )

    def source(field: str) -> Source:
        return Source(page=1, bbox=candidates[field].bbox)

    def verified_by_rules(field: str, rules: list[RuleResult]) -> None:
        cand = candidates[field]
        records[field] = FieldRecord(
            field=field, original_value=cand.text, final_value=cand.text,
            status=FieldStatus.VERIFIED, source=source(field),
            verification="; ".join(r.detail for r in rules),
        )

    pending = [f for f in FIELDS if f in candidates]
    while pending:
        for field in list(pending):
            rules = _applicable(field, texts, today)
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

        eligible = [f for f in pending if _checkable(f, texts)]
        if not eligible:
            for field in pending:
                cand = candidates[field]
                weak_ok = field not in RULE_FIELDS  # a field with a rule needs that rule to pass
                if weak_ok and field not in conflicted and cand.text and cand.conf >= ACCEPT_THRESHOLD:
                    records[field] = FieldRecord(
                        field=field, original_value=cand.text, final_value=cand.text,
                        status=FieldStatus.VERIFIED, source=source(field),
                        verification=(
                            f"read from source region, confidence {cand.conf:.2f} "
                            "(no cross-check rule applicable)"
                        ),
                    )
                else:
                    records[field] = FieldRecord(
                        field=field, original_value=cand.text or None, final_value=None,
                        status=FieldStatus.NEEDS_REVIEW, source=source(field),
                    )
            break

        def exonerated(field: str) -> bool:
            return any(r.passed for r in _applicable(field, texts, today))

        suspect = min(
            eligible,
            key=lambda f: (exonerated(f), candidates[f].conf, FIELDS.index(f)),
        )
        cand = candidates[suspect]

        original_conf = cand.conf if cand.text else None
        diag = diagnose(suspect, cand.text or None, original_conf, texts, today, has_region=True)
        outcome = recover_field(
            image, suspect, cand.bbox, accept=make_accept(suspect, texts, today), vision=vision, budget=budget,
            steps=strategy_for(diag.category), judge=make_judge(suspect, texts, today),
        )
        trails[suspect] = (diag, outcome, original_conf)
        if outcome.value is not None:
            texts[suspect] = outcome.value
            records[suspect] = FieldRecord(
                field=suspect, original_value=cand.text or None, final_value=outcome.value,
                status=FieldStatus.RECOVERED_VERIFIED, source=source(suspect),
                recovery_history=_history(cand, outcome.attempts), verification=outcome.verification,
            )
        else:
            texts[suspect] = None  # an unverified reading must not vouch for other fields
            records[suspect] = FieldRecord(
                field=suspect, original_value=cand.text or None, final_value=None,
                status=FieldStatus.NEEDS_REVIEW, source=source(suspect),
                recovery_history=_history(cand, outcome.attempts),
            )
        pending.remove(suspect)

    ordered = [records[f] for f in FIELDS]
    read_texts: Texts = {
        r.field: r.final_value if r.final_value is not None else r.original_value for r in ordered
    }
    # Suggestions (never values): a field a person must still review may carry one candidate.
    stamp = iso_utc(clock_now())
    by_name = {r.field: r for r in ordered}
    suggestions = {r.field: make_suggestion(r, by_name, today, stamp) for r in ordered}
    ordered = [r.model_copy(update={"suggestion": suggestions[r.field]}) for r in ordered]
    recovery_events: list[RecoveryEvent] = []
    for r in ordered:
        trail = trails.get(r.field)
        if trail is None and r.suggestion is None:
            continue
        if trail is None:
            conf = candidates[r.field].conf if r.field in candidates and candidates[r.field].text else None
            diag = diagnose(r.field, r.original_value, conf, read_texts, today, has_region=r.field in candidates)
            attempts, validations, recovered = [], [], False
        else:
            diag, outcome, conf = trail
            attempts, validations, recovered = outcome.attempts, outcome.validations, outcome.value is not None
        recovery_events += field_events(
            run=0, field=r.field, original_value=r.original_value, original_conf=conf, diagnosis=diag,
            attempts=attempts, validations=validations, recovered=recovered, suggestion=r.suggestion, at=stamp,
        )
    ordered = [
        r.model_copy(update={
            "confidence": field_confidence(
                r, candidates[r.field].conf if r.field in candidates else None, read_texts, today
            )
        })
        for r in ordered
    ]
    final_texts: Texts = {r.field: r.final_value for r in ordered}
    result = DocumentResult(
        id=uuid.uuid4().hex,
        filename=path.name,
        fields=ordered,
        rule_results=[_run_rule(name, final_texts, today) for name in RULE_INPUTS],
        warnings=warnings,
        recovery_events=recovery_events,
        validated_on=today.isoformat(),
    )
    return ensure_derived(result, today)
