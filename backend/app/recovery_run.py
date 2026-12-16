"""Manual recovery run on an already processed document ("Retry with Intelligent Recovery").

`recover_document` is the heavy part: it re-reads failing fields from the stored page image and returns a
`RunOutcome` (patches, events), changing nothing. It must run OUTSIDE the database lock. `apply_run` then
applies the outcome to the freshly stored result inside `Store.mutate`, after an optimistic check that no
other run or edit got in between. Acceptance is the same as for the first pass: a re-read counts only if it
came from the source region AND a confirming rule passes; arithmetic or a format fix is only ever a
suggestion. A re-read identical to the original is never a recovery.
"""

import time
from collections.abc import Callable
from dataclasses import dataclass, field as dataclass_field
from datetime import date, datetime, timezone

import numpy as np
import pytesseract

from app.confidence import decide, score_field
from app.config import FIELDS
from app.diagnose import diagnose, strategy_for
from app.events import _STEP_LABELS, _short, append_event, iso_utc
from app.pipeline import (
    OcrUnavailable, _applicable, _checkable, _confirmed, field_confidence, make_accept, make_judge,
)
from app.recovery import RecoveryBudget, VisionProvider, recover_field
from app.recovery_log import field_events, merge_events
from app.rules import RULE_INPUTS, run_rule
from app.schema import Attempt, DocumentResult, Event, FieldRecord, FieldStatus, RecoveryEvent
from app.suggest import make_suggestion

Texts = dict[str, str | None]


class RecoveryConflict(Exception):
    """The document changed between reading it and applying the run."""


@dataclass
class RunOutcome:
    run: int
    base_runs: int
    patches: dict[str, FieldRecord] = dataclass_field(default_factory=dict)
    snapshot: dict[str, FieldRecord] = dataclass_field(default_factory=dict)  # the patched fields as they were read
    context: dict[str, tuple] = dataclass_field(default_factory=dict)  # every field's status/value/review as read
    validated_on: str | None = None  # the date the rules were evaluated on
    recovery_events: list[RecoveryEvent] = dataclass_field(default_factory=list)
    timeline: list[Event] = dataclass_field(default_factory=list)
    recovered: list[str] = dataclass_field(default_factory=list)

    @property
    def ran(self) -> bool:
        return bool(self.recovery_events)


def _norm(text: str | None) -> str | None:
    return text.replace(" ", "") if text is not None else None


def _read(record: FieldRecord) -> str | None:
    return record.final_value if record.final_value is not None else (record.original_value or None)


def _original_conf(record: FieldRecord) -> float | None:
    """OCR word confidence of the original reading: the first attempt of the log, else the `ocr` signal.

    None when nothing was read (an empty reading has no confidence, whatever the log recorded for it).
    """
    if not record.original_value:
        return None
    if record.recovery_history and record.recovery_history[0].method == "ocr":
        return record.recovery_history[0].confidence
    if record.confidence is not None:
        for signal in record.confidence.signals:
            if signal.name == "ocr":
                return signal.value
    return None


def _attempted(record: FieldRecord) -> bool:
    """A recovery attempt beyond the original read was already made (and did not verify the field)."""
    return len(record.recovery_history) > 1


def _texts(result: DocumentResult) -> Texts:
    """What the rules may see in a manual run: the same as the first pass ends with.

    Machine-verified values are used as final. A reading a person disputed (corrected, accepted a suggestion or
    rejected) and a reading whose recovery already failed are None: an unverified or disputed reading must not
    vouch for another field. A person who only confirmed the machine reading did not dispute it, so it stays a
    candidate like any reading never yet re-read (as in the first pass). A person's value is never fed to a rule.
    """
    texts: Texts = {}
    for f in result.fields:
        if f.status != FieldStatus.NEEDS_REVIEW:
            texts[f.field] = f.final_value
        elif (f.review is not None and f.review.decision != "confirmed") or _attempted(f):
            texts[f.field] = None
        else:
            texts[f.field] = f.original_value or None
    return texts


def _fingerprint(record: FieldRecord) -> tuple:
    return (record.status, record.final_value, record.review)


def recovery_targets(result: DocumentResult, fields: list[str] | None = None) -> list[str]:
    """Fields a run can work on: needs_review, no human review yet, a source region, and a rule that could confirm a re-read."""
    texts = _texts(result)
    chosen = [
        f.field for f in result.fields
        if f.status == FieldStatus.NEEDS_REVIEW and f.review is None and f.source is not None
        and (fields is None or f.field in fields) and _checkable(f.field, texts)
    ]
    return chosen


def _step_message(run: int, field: str, attempt: Attempt) -> tuple[str, str]:
    step = _STEP_LABELS.get(attempt.method, "Re-read of")
    outcome = f"read {_short(attempt.result)}" if attempt.result else "no reading"
    kind = "vision" if attempt.method == "vision_model" else "recovery"
    return kind, f"Recovery run {run}: {step} {field}: {outcome}"


def recover_document(
    result: DocumentResult,
    image: np.ndarray,
    vision: VisionProvider,
    *,
    fields: list[str] | None = None,
    budget: RecoveryBudget,
    today: date | None = None,
    now: Callable[[], datetime] | None = None,
    max_seconds: float | None = None,
    clock: Callable[[], float] = time.monotonic,
) -> RunOutcome:
    """Re-read the recoverable failing fields of `result` from `image`. Pure: `result` is not modified.

    `max_seconds` is a time limit for the whole run, checked between fields: once exceeded no new field is
    started (a field already under way finishes within its own budget). Fields not attempted stay unchanged.
    """
    started = clock()
    today = today or date.today()
    stamp = iso_utc((now or (lambda: datetime.now(timezone.utc)))())
    run = result.recovery_runs + 1
    outcome = RunOutcome(
        run=run, base_runs=result.recovery_runs, validated_on=today.isoformat(),
        context={f.field: _fingerprint(f) for f in result.fields},
    )
    records = {f.field: f.model_copy(deep=True) for f in result.fields}
    before = {name: rec.model_copy(deep=True) for name, rec in records.items()}
    present_names = [f for f in FIELDS if f in records]
    texts = _texts(result)
    pending = recovery_targets(result, fields)
    trails: dict[str, tuple] = {}

    while pending:
        if max_seconds is not None and clock() - started > max_seconds:
            break
        eligible = [f for f in pending if _checkable(f, texts)]
        if not eligible:
            break

        def exonerated(name: str) -> bool:
            return any(r.passed for r in _applicable(name, texts, today))

        suspect = min(
            eligible,
            key=lambda f: (exonerated(f), _original_conf(records[f]) or 0.0, FIELDS.index(f)),
        )
        record = records[suspect]
        original, original_conf = record.original_value, _original_conf(record)
        diag = diagnose(suspect, original, original_conf, texts, today, has_region=True)
        base_accept = make_accept(suspect, texts, today)

        def accept(text: str, original=original, base_accept=base_accept) -> str | None:
            if _norm(text) == _norm(original):  # an identical re-read confirms nothing new
                return None
            return base_accept(text)

        try:
            run_outcome = recover_field(
                image, suspect, tuple(record.source.bbox), accept=accept, vision=vision, budget=budget,
                steps=strategy_for(diag.category), judge=make_judge(suspect, texts, today),
            )
        except pytesseract.TesseractNotFoundError as exc:
            raise OcrUnavailable("Tesseract OCR is not installed or not on the PATH") from exc
        trails[suspect] = (diag, run_outcome, original_conf)
        history = list(record.recovery_history) or [
            Attempt(attempt=1, method="ocr", result=original or None, confidence=original_conf)
        ]
        history += [a.model_copy(update={"attempt": len(history) + i + 1}) for i, a in enumerate(run_outcome.attempts)]
        record.recovery_history = history
        for step in run_outcome.attempts:
            kind, message = _step_message(run, suspect, step)
            outcome.timeline.append(Event(at=stamp, kind=kind, field=suspect, message=message))
        if run_outcome.value is not None:
            record.status = FieldStatus.RECOVERED_VERIFIED
            record.final_value = run_outcome.value
            record.verification = run_outcome.verification
            record.suggestion = None
            texts[suspect] = run_outcome.value
        else:
            texts[suspect] = None  # an unverified reading must not vouch for other fields
        pending.remove(suspect)

    # A field whose rule now passes on a re-read neighbour is verified, exactly as in the first pass.
    changed = True
    while changed:
        changed = False
        for name in present_names:
            record = records[name]
            if record.status != FieldStatus.NEEDS_REVIEW or record.review is not None or not record.original_value:
                continue
            if texts.get(name) != record.original_value:
                continue
            conf = _original_conf(record)
            rules = _applicable(name, texts, today)
            if conf is None or not _confirmed(rules) or decide(score_field(conf, True, 1, 1)) != "accept":
                continue
            record.status = FieldStatus.VERIFIED
            record.final_value = record.original_value
            record.verification = "; ".join(r.detail for r in rules)
            record.suggestion = None
            changed = True

    # Suggestions (never values) for what is still unverified.
    for name in present_names:
        record = records[name]
        if record.status != FieldStatus.NEEDS_REVIEW or record.review is not None:
            continue
        suggestion = make_suggestion(record, records, today, stamp)
        if suggestion is not None and (
            record.suggestion is None
            or (record.suggestion.value, record.suggestion.method) != (suggestion.value, suggestion.method)
        ):
            record.suggestion = suggestion  # an earlier suggestion is kept when this run finds nothing new

    read_after = {name: _read(rec) for name, rec in records.items()}
    for name in present_names:
        record, was = records[name], before[name]
        trail = trails.get(name)
        fresh = record.suggestion is not None and record.suggestion != was.suggestion
        if trail is not None or fresh:
            if trail is None:  # no re-read happened, but this run produced a suggestion
                conf = _original_conf(record)
                diag = diagnose(name, record.original_value, conf, read_after, today, has_region=record.source is not None)
                attempts, validations, recovered = [], [], False
            else:
                diag, run_outcome, conf = trail
                attempts, validations, recovered = run_outcome.attempts, run_outcome.validations, run_outcome.value is not None
            outcome.recovery_events += field_events(
                run=run, field=name, original_value=record.original_value, original_conf=conf, diagnosis=diag,
                attempts=attempts, validations=validations, recovered=recovered, suggestion=record.suggestion, at=stamp,
            )
        if record != was:
            record.confidence = field_confidence(record, _original_conf(record), read_after, today)
            outcome.patches[name] = record
            outcome.snapshot[name] = was
            if was.status == FieldStatus.NEEDS_REVIEW and record.status != FieldStatus.NEEDS_REVIEW:
                outcome.recovered.append(name)

    if outcome.ran:
        now_count = len(outcome.recovered)
        left = sum(1 for r in records.values() if r.status == FieldStatus.NEEDS_REVIEW)
        outcome.timeline.append(Event(
            at=stamp, kind="recovery",
            message=f"Recovery run {run} finished: {now_count} field(s) verified, {left} still need review",
        ))
    return outcome


def _key(record: FieldRecord) -> tuple:
    return (record.status, record.original_value, record.final_value, record.review, record.recovery_history, record.suggestion)


def apply_run(current: DocumentResult, outcome: RunOutcome) -> DocumentResult:
    """Apply `outcome` to the stored `current` (inside Store.mutate). Raises RecoveryConflict if it moved on."""
    if current.recovery_runs != outcome.base_runs:
        raise RecoveryConflict("recovery runs changed")
    index = {f.field: i for i, f in enumerate(current.fields)}
    for name, patch in outcome.patches.items():
        if name not in index or _key(current.fields[index[name]]) != _key(outcome.snapshot[name]):
            raise RecoveryConflict("a field changed")
    # A review (or any status change) on ANY field during the run may have been an input to a rule.
    for name, seen in outcome.context.items():
        if name not in index or _fingerprint(current.fields[index[name]]) != seen:
            raise RecoveryConflict("a field changed")
    for name, patch in outcome.patches.items():
        current.fields[index[name]] = patch
    current.recovery_runs = outcome.run
    if outcome.validated_on:
        today = date.fromisoformat(outcome.validated_on)
        current.validated_on = outcome.validated_on
        final_texts = {f.field: f.final_value for f in current.fields}
        current.rule_results = [run_rule(name, final_texts, today) for name in RULE_INPUTS]
    current.recovery_events = merge_events(current.recovery_events, outcome.recovery_events)
    for event in outcome.timeline:
        append_event(current, event)
    return current
