"""The healing loop: every field the first read could not confirm is healed, derived, filled from history, or ends
`not_recoverable` with a plain reason. No person reviews, approves or types anything.

THE VERIFICATION GATE (`judge`, `_Healer._gate`), the only way a value is stored:
- A field a rule checks (amounts, date, GSTIN, tax rate) passes when a confirming rule passes on the reading and
  none of the rules that apply to it fails: totals, date, gstin (layout and check character), the tax-rate format
  check, or `rate_consistency` (rules.py: the printed, verified rate links two printed amounts; used only where the
  totals check cannot run and never against a totals check that fails). The OCR word confidence plays no part.
  The gst_rate hint can fail a reading, never pass one.
- A field no rule checks (invoice number, vendor name/address/phone/email, customer name), `_Healer._text_gate`:
  a reading with an unread glyph ('?', '|', ...) or, for the invoice number, a broken format (`rules.text_problem`)
  fails. Otherwise it passes when a reading of the field by an INDEPENDENT engine agrees with it exactly (spaces
  collapsed; OCR, PDF text layer and vision model are the engines, every Tesseract re-read is the same OCR engine; an
  OCR reading takes part at >= 0.6, a vision or text-layer reading as it is), or, for the invoice number only (the
  one such field with a real format), when its OCR / text-layer confidence is >= 0.85 and the format fully
  validates. Either way no confident reading by another method may say something else (OCR >= 0.85, text layer,
  vision): then it fails and the reason names both readings. A lone vision reading never passes: a model's answer
  is never proof by itself. (The first read is judged in `pipeline`: OCR >= 0.85, well formed.)

STATUSES: `verified` = the first read passed the gate (now or once a related field was settled); `healed` = the
first read failed, a later, different strategy re-read the source region and the gate passed; `derived` = a
formula over `verified`/`healed` amounts of this document (formula and inputs stored; derived values are never
inputs to a rule or a formula, so a derived value is never confirmed by the equation that produced it);
`from_history` = history.lookup over earlier verified documents of the same workspace (never an input either).

ORDER, per pass (at most MAX_PASSES, while anything changed): the re-read strategies of each unresolved field, in
the order `diagnose.STRATEGIES` gives its error category (image clean-up steps, the enlarged re-read, the PDF text
layer when words were given, a vision model when a provider is configured and within the vision budget, a
constrained re-read: the amount the totals equation calls for from CONFIRMED (verified/healed) amounts only, accepted
only if it fits the characters visible in the region (at most two unseen characters, at most one unseen digit), the
gate does not fail it AND a check other than that equation confirms it (the verified printed rate, through
rate_consistency): the equation that produced a value is never its proof); then `derive`; then `history`. After any change every unresolved field's
readings are re-checked against the gate (dependents). The least confident fields go first.

LIMITS: at most `max_attempts_per_field` attempts per field, `max_seconds` per document (the injected clock; the
offline derive and history steps still run once in the pass where the time ran out), `max_vision_calls` per
document. An identical attempt (same field, method and input) is never repeated. Every
attempt, success, failure or skip, goes to the field's `recovery_history`, a RecoveryEvent and `progress`.
Messages hold field names, step names and at most a short, sanitised reading: document text is data, never an
instruction, and no key is ever part of any of it. The argument is not modified; `original_value` never changes.
"""

import re
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field as dataclass_field
from datetime import date, datetime, timezone
from decimal import Decimal

import numpy as np

from app.confidence import ACCEPT_THRESHOLD, level_for, score_signals
from app.config import FIELDS
from app.derive import AGREEMENT, derive
from app.derived import ensure_derived
from app.diagnose import Diagnosis, diagnose, field_label, strategy_for
from app.events import iso_utc
from app.extract import Candidate, extract_candidates, parse_rate
from app.history import FILLABLE, HistoryDoc, fits, lookup
from app.limits import _int_setting
from app.money import CURRENCY, format_amount, parse_amount
from app.ocr import Word
from app.proof import TWICE, rounded
from app.recovery import NullVisionProvider, VisionProvider, read_step, skewed
from app.recovery_log import event_id
from app.rules import (
    AMOUNT_FIELDS, FORMAT_FIELDS, RULE_INPUTS, check_tax_rate, parse_date, present, rate_consistency_rule, rule_applies, rule_inputs, run_rule,
    text_problem,
)
from app.schema import (
    Attempt, Confidence, DocumentResult, Event, Evidence, FieldRecord, FieldStatus, RecoveryEvent, Signal, Source,
    ValidationState,
)
from app.textlayer import TEXT_LAYER_CONFIDENCE

AWAITING_HEALING = "Awaiting healing"
NOT_FOUND = "Not found on the document"
CONFIRMING_RULES = ("totals", "date", "gstin")
RULE_FIELDS = frozenset(AMOUNT_FIELDS | {"date", "gstin", "tax_rate"})  # the gate judges these by a rule
DERIVABLE = ("total", "tax", "subtotal")
REREAD_STEPS = frozenset({"enhance_reocr", "alt_ocr", "preprocess_contrast", "preprocess_deskew", "preprocess_binarize"})
MAX_PASSES = 3
CLEAR_READING = 0.6  # a reading of the page at least this confident is "clearly read": history may not override it
MAX_UNSEEN = 2  # a constrained re-read needs all but at most two characters of the amount visible ...
MAX_UNSEEN_DIGITS = 1  # ... and all but at most one of its digits
VALUE_CHARS = 24  # the most of a reading a message ever shows

Texts = dict[str, str | None]


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


@dataclass(frozen=True)
class HealLimits:
    max_attempts_per_field: int = 8
    max_seconds: float = 60.0
    max_vision_calls: int = 3

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> "HealLimits":
        """VERIX_HEAL_MAX_ATTEMPTS (1-50, default 8), VERIX_HEAL_MAX_SECONDS (1-3600, default 60),
        VERIX_HEAL_MAX_VISION_CALLS (0-50, default 3). Anything unusable is the default."""
        return cls(
            max_attempts_per_field=_int_setting(env, "VERIX_HEAL_MAX_ATTEMPTS", 8, 50, minimum=1),
            max_seconds=float(_int_setting(env, "VERIX_HEAL_MAX_SECONDS", 60, 3600, minimum=1)),
            max_vision_calls=_int_setting(env, "VERIX_HEAL_MAX_VISION_CALLS", 3, 50),
        )


# ---------------------------------------------------------------------------------------------------- the gate

def judge(
    field: str, value: str, texts: Texts, today: date, *, inclusive: bool = False, rate: str | None = None
) -> tuple[ValidationState, list[str]]:
    """How a reading of a rule-checked field fares with the other readings: passed (a confirming rule passed and
    none failed), failed (a rule failed on it) or not_checked (nothing could confirm it). Returns the rule notes.

    `texts` are the readings of the other fields (never a derived or history value); `rate` is the printed tax
    rate only when it was verified (it enables `rate_consistency`).
    """
    trial = {**texts, field: value}
    if field == "tax_rate":
        number = parse_rate(value)
        outcome = check_tax_rate(Decimal(f"{number:g}") if number is not None else None)
        notes = [f"tax_rate: {outcome.detail}"]
        if outcome.passed or number is None:
            return ("passed" if outcome.passed else "failed"), notes
        # not a GST slab (Sales Tax 6.25%, VAT 20%): only two printed amounts that agree through it confirm it,
        # and never against a totals check that fails
        totals = rule_inputs("totals", texts, inclusive)
        if all(present(f, texts) for f in totals) and not run_rule("totals", texts, today, inclusive=inclusive).passed:
            return "failed", notes
        linked = rate_consistency_rule("tax", texts, value, inclusive) or rate_consistency_rule("subtotal", texts, value, inclusive)
        if linked is None:
            return "failed", notes + ["rate_consistency: no two printed amounts to confirm it"]
        return ("passed" if linked.passed else "failed"), [f"rate_consistency: {linked.detail}"]
    results = []
    for name in RULE_INPUTS:
        inputs = rule_inputs(name, trial, inclusive)
        if field in inputs and all(present(f, trial) for f in inputs):
            results.append(run_rule(name, trial, today, inclusive=inclusive))
    notes = [f"{r.name}: {r.detail}" for r in results]
    if any(not r.passed for r in results):
        return "failed", notes
    if any(r.name in CONFIRMING_RULES for r in results):
        return "passed", notes
    totals = rule_inputs("totals", trial, inclusive)
    if all(present(f, trial) for f in totals) and not run_rule("totals", trial, today, inclusive=inclusive).passed:
        return "not_checked", notes  # the amounts disagree: the rate may not vouch for any of them
    linked = rate_consistency_rule(field, trial, rate, inclusive)
    if linked is not None:
        notes.append(f"rate_consistency: {linked.detail}")
        return ("passed" if linked.passed else "failed"), notes
    return "not_checked", notes


UNCLEAR_DATE = "date: read too faintly to rely on, and no second reading agrees"
ON_PAGE = "agreement: the PDF text layer and OCR read the same text in the same place"


def proved(text: str, state: ValidationState, proofs: dict[Decimal, str]) -> str | None:
    """Why the page itself shows that this total was read right, or None. When the sums contradict the total, only a statement
    that needs no other amount line counts (the words, or cash less change): then the reading is right and the sums are what is off."""
    note = proofs.get(parse_amount(text)) if parse_amount(text) is not None else None
    return note if note and (state == "not_checked" or not note.startswith(TWICE)) else None


def _whole_total(inputs: Mapping[str, str]) -> bool:
    """A total in whole rupees over parts with paise was rounded, even when the round-off line itself was not read."""
    amounts = {k: parse_amount(v) for k, v in inputs.items() if k != "tax_rate"}
    total = amounts.pop("total", None)
    return total is not None and total % 1 == 0 and any(v is not None and v % 1 for v in amounts.values())


def _digits(text: str) -> str:
    return "".join(c for c in text if c.isdigit())


def _plain(text: str) -> str:
    return "".join(c for c in text.casefold() if c.isalnum())


def confident_note(conf: float, method: str) -> str:
    source = "PDF text layer" if method == "text_layer" else "OCR confidence"
    return f"{source}: {conf:.2f} >= {ACCEPT_THRESHOLD:.2f}, no conflicting reading (no cross-check rule applies)"


# ------------------------------------------------------------------------------------------- field confidence

def _norm(text: str | None) -> str | None:
    return text.replace(" ", "") if text is not None else None


def field_confidence(
    record: FieldRecord, candidate_conf: float | None, read_texts: Texts, today: date, inclusive: bool = False,
    rate: str | None = None,
) -> Confidence | None:
    """An estimated confidence in the machine's reading of one field, from real signals only.

    The reading is the final value, else the original reading. With no reading there is no signal at
    all, so the result is None (a missing field never gets a made-up score). Signals:

    - `ocr`: the OCR word confidence (0..1) of the latest attempt in `recovery_history` whose result equals the
      reading (so an OCR re-read that read the same value as a vision model lends it its confidence), else (no
      history) the extractor's `candidate_conf`. A reading no OCR attempt produced (a vision-model reading) has
      value None and the term is LEFT OUT: a model reports no comparable confidence, and 0 would be a made-up score.
    - `rules`: only when a confirming rule (totals, date, gstin; rate_consistency where the totals check cannot
      run and `rate` is the verified printed rate) covers the field: 1.0 if every such rule passed on the
      readings, 0.0 if any failed or could not be evaluated (a missing input never confirms). Absent for a field
      no confirming rule covers (invoice number, customer name). gst_rate is a hint and never counts.
    - `agreement`: when `recovery_history` holds more than one reading (vision readings included): the share of
      readings (spaces ignored) equal to the final reading. When there is no OCR term and only ONE method read the
      value, it is 0.0 (uncorroborated) instead: a lone vision answer confirmed only by a rule shows medium at most,
      one an independent method also read can show high. Absent for a single OCR reading.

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
        ocr_note = ("no OCR engine read this value (a vision-model reading has no comparable confidence); "
                    "the OCR term is left out, not counted")
    signals = [Signal(name="ocr", value=ocr_value, note=ocr_note)]

    rules_value: float | None = None
    arithmetic = False
    texts = read_texts
    covering = [name for name in CONFIRMING_RULES if record.field in rule_inputs(name, texts, inclusive)]
    if covering:
        notes, ok = [], True
        for name in covering:
            if all(present(f, texts) for f in rule_inputs(name, texts, inclusive)):
                outcome = run_rule(name, texts, today, inclusive=inclusive)
                notes.append(f"{name} {'passed' if outcome.passed else 'failed'}")
                ok = ok and outcome.passed
            elif name == "totals" and (linked := rate_consistency_rule(record.field, texts, rate, inclusive)):
                notes.append(f"rate_consistency {'passed' if linked.passed else 'failed'} (the totals check cannot run)")
                ok = ok and linked.passed
            else:  # a rule that cannot be evaluated has not confirmed anything
                notes.append(f"{name} could not be evaluated (an input is missing)")
                ok = False
        rules_value = 1.0 if ok else 0.0
        arithmetic = ok and "totals" in covering  # the sum itself confirmed it (or the printed rate, where it cannot run)
        signals.append(Signal(name="rules", value=rules_value, note="; ".join(notes)))

    agreement_value: float | None = None
    attempts = [a for a in record.recovery_history if a.result and a.method not in ("derive", "history")]
    readings = [_norm(a.result) for a in attempts]
    methods = list(dict.fromkeys(a.method for a in attempts if _norm(a.result) == target))
    if ocr_value is None and len(methods) <= 1:
        agreement_value = 0.0
        signals.append(Signal(name="agreement", value=0.0, note=(
            f"uncorroborated: only the {methods[0] if methods else 'one'} reading has this value; "
            "no second method read it")))
    elif len(readings) > 1:
        agreement_value = readings.count(target) / len(readings)
        signals.append(Signal(
            name="agreement", value=agreement_value,
            note=f"{readings.count(target)} of {len(readings)} readings equal this value ({', '.join(methods)})",
        ))

    score = score_signals(ocr_value, rules_value, agreement_value, arithmetic)
    return Confidence(
        score=round(score, 4), level=level_for(score), signals=signals, estimated=True,
        method=(
            "weighted mean of the available signals: 0.3 ocr + 0.55 rules + 0.15 agreement when the totals arithmetic "
            "confirms the amount, else 0.5 ocr + 0.3 rules + 0.2 agreement (estimate)"
            if arithmetic else
            "weighted mean of the available signals: 0.5 ocr + 0.3 rules + 0.2 agreement (estimate)"
        ),
    )


# ---------------------------------------------------------------------------------------------------- messages

_STATE = {
    "unreadable_region": "unreadable", "ocr_misread": "looks misread", "arithmetic_mismatch": "does not add up",
    "invalid_format": "badly formatted", "low_confidence": "unclear", "missing_value": "missing",
}
_STEP = {
    "enhance_reocr": "enhanced image, re-read", "alt_ocr": "enlarged image, re-read",
    "preprocess_contrast": "raised contrast, re-read", "preprocess_deskew": "straightened image, re-read",
    "preprocess_binarize": "black-and-white image, re-read", "text_layer": "PDF text layer",
    "vision_model": "vision model", "constrained": "visible characters checked against the other amounts",
    "derive": "calculated from verified amounts", "history": "earlier verified documents",
}
_TRIED = {
    "enhance_reocr": "an enhanced re-read", "alt_ocr": "an enlarged re-read", "preprocess_contrast": "a contrast re-read",
    "preprocess_deskew": "a straightened re-read", "preprocess_binarize": "a black-and-white re-read",
    "text_layer": "the PDF text layer", "vision_model": "a vision model", "constrained": "a constrained re-read",
    "derive": "a calculation", "history": "earlier documents",
}
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")


def _short(text: str) -> str:
    """A reading as a message may show it: control characters removed, spaces collapsed, at most VALUE_CHARS."""
    flat = " ".join(_CONTROL.sub(" ", text).split())
    return flat if len(flat) <= VALUE_CHARS else flat[: VALUE_CHARS - 3] + "..."


def _same(a: str, b: str) -> bool:
    return " ".join(a.split()).casefold() == " ".join(b.split()).casefold()


def _agree(a: str, b: str) -> bool:
    """Two readings say the same thing: equal once runs of spaces are collapsed (case counts)."""
    return " ".join(a.split()) == " ".join(b.split())


def _family(reading: "_Reading") -> str:
    """The engine behind a reading. Every Tesseract read (the first read and each clean-up re-read) is ONE engine
    looking at the same pixels: on a smudged line two of them agreed on 'Pvt Lid' for 'Pvt Ltd' (live run), so only
    readings of different engines (OCR, PDF text layer, vision model) are independent."""
    return "ocr" if reading.method == "ocr" or reading.method in REREAD_STEPS else reading.method


def _clear(reading: "_Reading") -> bool:
    """A reading that may take part in an agreement: OCR at >= CLEAR_READING; vision and text layer as they are."""
    return reading.conf is None or reading.conf >= CLEAR_READING


def _confident(reading: "_Reading") -> bool:
    """A reading whose disagreement blocks a field: OCR / text layer at >= 0.85, or a vision model's answer."""
    return reading.conf is None or reading.conf >= ACCEPT_THRESHOLD


_READER = {
    "ocr": "first read", "enhance_reocr": "enhanced re-read", "alt_ocr": "enlarged re-read",
    "preprocess_contrast": "contrast re-read", "preprocess_deskew": "straightened re-read",
    "preprocess_binarize": "black-and-white re-read", "text_layer": "PDF text layer", "vision_model": "vision model",
    "constrained": "constrained re-read",
}


def _described(reading: "_Reading") -> str:
    return f"{_READER.get(reading.method, reading.method)} '{_short(reading.text or '')}'"


_AMOUNT_PREFIX = re.compile(rf"^\s*{CURRENCY}?\s*", re.IGNORECASE)


@dataclass
class _Reading:
    method: str
    text: str | None
    conf: float | None
    bbox: list[int] | None


@dataclass
class _Track:
    record: FieldRecord
    history: list[Attempt]
    readings: list[_Reading]
    orig_conf: float | None
    tried: set = dataclass_field(default_factory=set)
    made: int = 0
    skipped: dict[str, str] = dataclass_field(default_factory=dict)
    notes: list[str] = dataclass_field(default_factory=list)
    conflict: bool = False


class _Healer:
    def __init__(self, result: DocumentResult, image: np.ndarray, text_words: list[Word] | None,
                 vision: VisionProvider | None, history: list[HistoryDoc] | None, limits: HealLimits,
                 clock: Callable[[], float], now: Callable[[], datetime],
                 progress: Callable[[Event], None] | None, today: date, rereads: bool = True,
                 words: list[Word] | None = None, proofs: dict[Decimal, str] | None = None):
        self.rereads, self.words, self.proofs = rereads, words or [], proofs or {}
        self.rounded = rounded([*self.words, *(text_words or [])])
        self.result = result.model_copy(deep=True)
        self.image, self.vision, self.history, self.limits = image, vision, history or [], limits
        self.clock, self.now, self.progress, self.today = clock, now, progress, today
        self.inclusive = result.tax_inclusive
        self.layer: dict[str, Candidate] | None = extract_candidates(text_words) if text_words else None
        self.run = max((e.run for e in result.recovery_events), default=-1) + 1
        self.events: list[RecoveryEvent] = []
        self.vision_calls = 0
        self.start = clock()
        self.timed_out = False
        self.tracks: dict[str, _Track] = {}
        for record in self.result.fields:
            bbox = list(record.source.bbox) if record.source else None
            history = list(record.recovery_history)
            orig = history[0].confidence if history and history[0].method == "ocr" else None
            readings = [_Reading(a.method, a.result, a.confidence, bbox) for a in history if a.method not in ("derive", "history")]
            track = _Track(record, history, readings, orig)
            for attempt in history[1:]:  # a re-read of the same region is never repeated, even in a later run
                if attempt.method in REREAD_STEPS and bbox:
                    track.tried.add((attempt.method, tuple(bbox)))
            self.tracks[record.field] = track

    # --- state

    def open(self, field: str) -> bool:
        return self.tracks[field].record.status == FieldStatus.NOT_RECOVERABLE

    def texts(self) -> Texts:
        """What the rules may read: verified/healed values and unconfirmed readings; never derived or history values."""
        out: Texts = {}
        for name, track in self.tracks.items():
            record = track.record
            if record.status in (FieldStatus.VERIFIED, FieldStatus.HEALED):
                out[name] = record.final_value
            elif record.status == FieldStatus.NOT_RECOVERABLE:
                out[name] = record.original_value
            else:
                out[name] = None
        return out

    def rate(self) -> str | None:
        track = self.tracks.get("tax_rate")
        if track and track.record.status in (FieldStatus.VERIFIED, FieldStatus.HEALED):
            return track.record.final_value
        return None

    def out_of_time(self) -> bool:
        if not self.timed_out and self.clock() - self.start > self.limits.max_seconds:
            self.timed_out = True
        return self.timed_out

    def diagnosis(self, field: str) -> Diagnosis:
        track = self.tracks[field]
        return diagnose(
            field, track.record.original_value, track.orig_conf, self.texts(), self.today,
            has_region=track.record.source is not None, inclusive=self.inclusive,
        )

    def gate(self, field: str, reading: _Reading) -> tuple[ValidationState, list[str]]:
        if reading.text is None:
            return "not_checked", []
        if self.hidden(reading):
            return "failed", ["the page shows something else where the PDF text layer says this"]
        if field in RULE_FIELDS:
            state, notes = judge(field, reading.text, self.texts(), self.today, inclusive=self.inclusive, rate=self.rate())
            if field == "total" and state != "passed" and not self.contradicted(field, reading) and (proof := proved(reading.text, state, self.proofs)):
                return "passed", [proof]
            if field == "date" and state == "passed" and not self.clear_date(reading):
                return "not_checked", [UNCLEAR_DATE]
            if state == "not_checked" and field in AMOUNT_FIELDS and self.on_page(reading):
                return "passed", [ON_PAGE]
            if state == "not_checked" and field in AMOUNT_FIELDS and self._arithmetic_cannot_run(field, reading):
                return self._amount_agreement(field, reading, notes)
            return state, notes
        return self._text_gate(field, reading)

    def contradicted(self, field: str, reading: _Reading) -> bool:
        """Another confident reading of the same place gives a different amount."""
        value = parse_amount(reading.text)
        return any(r is not reading and r.text and _confident(r) and (other := parse_amount(r.text)) is not None and other != value
                   for r in self.tracks[field].readings)

    def clear_date(self, reading: _Reading) -> bool:
        """The format of a date does not show a misread digit, so a faint one must be read the same by a second reading."""
        if reading.conf is None or reading.conf >= CLEAR_READING:
            return True
        day = parse_date(reading.text)
        return any(r is not reading and r.method != reading.method and r.text and parse_date(r.text) == day
                   for r in self.tracks["date"].readings)

    def hidden(self, reading: _Reading) -> bool:
        """A text-layer amount, date or number that the picture of the page clearly shows differently: it is covered by another
        one. What a reader sees is what the invoice says; the covered text is evidence for the authenticity check, not a value."""
        if reading.method != "text_layer" or not reading.bbox or not any(c.isdigit() for c in reading.text) or self.on_page(reading):
            return False
        x0, y0, x1, y1 = reading.bbox
        want = _digits(reading.text)
        return any(
            w.conf >= ACCEPT_THRESHOLD and len(_digits(w.text)) >= 3 and _digits(w.text) not in want and want not in _digits(w.text)
            for w in self.words if x0 <= (w.bbox[0] + w.bbox[2]) / 2 <= x1 and y0 <= (w.bbox[1] + w.bbox[3]) / 2 <= y1
        )

    def on_page(self, reading: _Reading) -> bool:
        """A PDF text-layer reading that OCR, looking at the picture of the page, reads the same in the very same place: two
        independent engines. Text that is hidden, or covered by something else, fails here."""
        if reading.method != "text_layer" or not reading.bbox or not reading.text or not _confident(reading):
            return False
        x0, y0, x1, y1 = reading.bbox
        seen = [w for w in self.words if x0 <= (w.bbox[0] + w.bbox[2]) / 2 <= x1 and y0 <= (w.bbox[1] + w.bbox[3]) / 2 <= y1]
        want = _plain(reading.text)
        rupee = "₹" in reading.text  # OCR reads the rupee sign as a digit or a symbol in front of the amount
        for text in (_plain("".join(w.text for w in sorted(seen, key=lambda w: w.bbox[0]))), *(_plain(w.text) for w in seen)):
            if len(want) >= 2 and (text == want or (rupee and len(text) == len(want) + 1 and text.endswith(want))):
                return True
        return False

    def _arithmetic_cannot_run(self, field: str, reading: _Reading) -> bool:
        """True when the totals equation has an input nobody could read (so it neither confirms nor contradicts the
        amount). When every input is present and the sum disagrees, that is contradicting evidence, not 'cannot run'."""
        trial = {**self.texts(), field: reading.text}
        inputs = rule_inputs("totals", trial, self.inclusive)
        return field in inputs and not all(present(f, trial) for f in inputs)

    def _amount_agreement(self, field: str, reading: _Reading, notes: list[str]) -> tuple[ValidationState, list[str]]:
        """The gate for an amount no arithmetic can confirm: two INDEPENDENT engines (OCR, PDF text layer, vision
        model: Tesseract's re-reads are one engine) read the same number, and no confident reading differs. A number
        that two unrelated engines both read is not a coincidence the way one engine's repeated misread can be; a lone
        engine, or readings that differ, never heal it (live run: a total read the same by five Tesseract re-reads and
        by the vision model stayed unverified because subtotal and tax were never read)."""
        value = parse_amount(reading.text)
        if value is None:
            return "not_checked", notes
        others = [r for r in self.tracks[field].readings
                  if r is not reading and r.text and r.method != reading.method and parse_amount(r.text) is not None]
        conflict = next((r for r in others if _confident(r) and parse_amount(r.text) != value), None)
        if conflict is not None:
            return "failed", [f"readings disagree: {_described(conflict)} vs {_described(reading)}"]
        agreeing = next((r for r in others if _family(r) != _family(reading) and parse_amount(r.text) == value), None)
        if agreeing is not None:
            return "passed", [
                f"agreement: {_described(agreeing)} and {_described(reading)} read the same number "
                "(the totals check could not run: an amount it needs was not read)"
            ]
        return "not_checked", notes

    def _text_gate(self, field: str, reading: _Reading) -> tuple[ValidationState, list[str]]:
        """The gate for a field no cross-field rule checks (see the module docstring)."""
        problem = text_problem(field, reading.text)
        if problem:
            return "failed", [f"format: {problem}"]
        if self.on_page(reading):
            return "passed", [ON_PAGE]
        others = [r for r in self.tracks[field].readings
                  if r is not reading and r.text and r.method != reading.method and not text_problem(field, r.text)]
        conflict = next((r for r in others if _confident(r) and not _agree(r.text, reading.text)), None)
        if conflict is not None:
            return "failed", [f"readings disagree: {_described(conflict)} vs {_described(reading)}"]
        agreeing = next((r for r in others if _clear(r) and _family(r) != _family(reading) and _agree(r.text, reading.text)),
                        None)
        if agreeing is not None and _clear(reading):
            return "passed", [f"agreement: {_described(agreeing)} and {_described(reading)} agree"]
        if field in FORMAT_FIELDS and reading.conf is not None and reading.conf >= ACCEPT_THRESHOLD:
            return "passed", [confident_note(reading.conf, reading.method) + "; format: well formed"]
        return "not_checked", []  # one method alone (or a weak reading): never proof by itself

    # --- logging

    def say(self, field: str | None, kind: str, message: str) -> None:
        if self.progress is not None:
            self.progress(Event(at=iso_utc(self.now()), kind=kind, field=field, message=message[:500]))

    def log(self, field: str, diag: Diagnosis, method: str, text: str | None, conf: float | None,
            state: ValidationState, outcome: str, verdict: str, note: str | None = None) -> None:
        track = self.tracks[field]
        attempt = Attempt(attempt=len(track.history) + 1, method=method, result=text, confidence=conf)
        track.history.append(attempt)
        self.events.append(RecoveryEvent(
            id=event_id(self.run, field, attempt.attempt), run=self.run, at=iso_utc(self.now()), field=field,
            attempt=attempt.attempt, original_value=track.record.original_value, detected_error=diag.detected_error,
            error_category=diag.category, diagnosis=f"{diag.diagnosis} {note}" if note else diag.diagnosis,
            method=method, recovered_value=text, confidence_before=track.orig_conf, confidence_after=conf,
            validation_result=state, outcome=outcome,
        ))
        if outcome == "skipped":
            got = "not run"
        elif text:
            got = f"'{_short(text)}'"
        else:  # a calculation or a lookup reads nothing: say what came of it
            got = {"derive": "no answer", "history": "no match"}.get(method, "nothing read")
        label = field_label(field)
        message = f"{label[0].upper()}{label[1:]} {_STATE[diag.category]} -> {_STEP[method]} -> {got} -> {verdict}"
        self.say(field, "vision" if method == "vision_model" else "recovery", message)

    # --- results

    def settle(self, field: str, record: FieldRecord, cause: str) -> None:
        self.tracks[field].record = record
        self.recheck(field if cause == "self" else cause)

    def accept(self, field: str, reading: _Reading, notes: list[str], status: FieldStatus) -> FieldRecord:
        track = self.tracks[field]
        old = track.record
        bbox = reading.bbox or (list(old.source.bbox) if old.source else None)
        source = old.source or (Source(page=1, bbox=bbox) if bbox else None)
        evidence = Evidence(kind="document", page=source.page, bbox=bbox) if status == FieldStatus.HEALED and bbox else None
        return FieldRecord(
            field=field, original_value=old.original_value, final_value=reading.text, status=status,
            method=reading.method, source=source, evidence=evidence, checks_passed=notes,
            recovery_history=list(track.history),
        )

    def recheck(self, cause: str) -> None:
        """Re-judge every unresolved field's readings now that `cause` changed: the dependents of a settled field."""
        changed = True
        while changed:
            changed = False
            for name, track in self.tracks.items():
                if not self.open(name):
                    continue
                for reading in track.readings:
                    state, notes = self.gate(name, reading)
                    if state != "passed":
                        continue
                    agreed = any(n.startswith("agreement") for n in notes)  # a later reading confirmed it
                    status = FieldStatus.VERIFIED if reading.method == "ocr" and not agreed else FieldStatus.HEALED
                    track.record = self.accept(name, reading, notes, status)
                    label = field_label(name)
                    self.say(name, "recovery", f"{label[0].upper()}{label[1:]} re-checked after the {field_label(cause)} "
                                               f"changed -> {status.value}")
                    changed = True
                    break

    # --- strategies

    def ladder(self, field: str, diag: Diagnosis) -> list[str]:
        track = self.tracks[field]
        bbox = track.record.source.bbox if track.record.source else None
        steps = []
        for method in strategy_for(diag.category):
            if method in REREAD_STEPS and (bbox is None or (method == "preprocess_deskew" and not skewed(self.image, bbox))):
                continue
            if method == "text_layer" and self.layer is None:
                continue
            if method == "vision_model" and bbox is None:
                continue  # a field no rule checks may ask vision too: its reading can be the second, independent one
            if method == "constrained" and (bbox is None or field not in AMOUNT_FIELDS):
                continue
            if (method == "derive" and field not in DERIVABLE) or (method == "history" and field not in FILLABLE):
                continue
            steps.append(method)
        # fit the attempt limit: the clean-up steps give way first, so the other strategies keep their turn
        room = self.limits.max_attempts_per_field - sum(m not in REREAD_STEPS for m in steps)
        kept, cleanups = [], 0
        for method in steps:
            if method in REREAD_STEPS:
                cleanups += 1
                if cleanups > room:
                    continue
            kept.append(method)
        return kept

    def can_try(self, field: str, offline: bool = False) -> bool:
        """Within the field's attempt limit and, unless the step is `offline` (derive, history: no image work, no
        call out), within the document's time limit."""
        if self.tracks[field].made >= self.limits.max_attempts_per_field:
            return False
        return offline or not self.out_of_time()

    def confirmed(self) -> Texts:
        """Only the values the gate settled from the page (`verified`/`healed`); everything else is None."""
        return {
            name: t.record.final_value if t.record.status in (FieldStatus.VERIFIED, FieldStatus.HEALED) else None
            for name, t in self.tracks.items()
        }

    def expected(self, field: str) -> Decimal | None:
        """The amount the totals equation calls for from the CONFIRMED amounts only (as derive), or None. An
        unconfirmed reading is never an input: three unconfirmed readings must not vouch for each other."""
        texts = self.confirmed()

        def amount(name: str, optional: bool = False) -> Decimal | None:
            if optional and name not in texts:
                return Decimal(0)
            return parse_amount(texts[name]) if texts.get(name) else None

        s, t, g = amount("subtotal"), amount("tax"), amount("total")
        d, ship = amount("discount", True), amount("shipping", True)
        tax = Decimal(0) if self.inclusive else t
        formulas = {
            "total": lambda: s - d + ship + tax, "subtotal": lambda: g - tax + d - ship,
            "tax": lambda: None if self.inclusive else g - s + d - ship,
            "discount": lambda: s + ship + tax - g, "shipping": lambda: g - s + d - tax,
        }
        try:
            value = formulas[field]()
        except TypeError:  # an input is missing
            return None
        return value if value is not None and value >= 0 else None

    def constrained(self, field: str) -> tuple[tuple, str | None] | None:
        """(key, value) of the constrained re-read, or None when too little is visible or nothing is expected."""
        reading = self.tracks[field].record.original_value
        if not reading:
            return None
        prefix = _AMOUNT_PREFIX.match(reading).group(0)
        body = reading[len(prefix):].replace(" ", "")
        pattern = "".join(c if c in "0123456789,." else "?" for c in body)
        if not any(c.isdigit() for c in pattern) or pattern.count("?") > MAX_UNSEEN:
            return None
        expected = self.expected(field)
        if expected is None:
            return None
        candidate = format_amount(expected)
        unseen_digits = sum(p == "?" and c.isdigit() for p, c in zip(pattern, candidate))
        accepted = fits(pattern, candidate) and unseen_digits <= MAX_UNSEEN_DIGITS
        return ("constrained", pattern, candidate), (prefix + candidate if accepted else None)

    def independent(self, field: str, value: str) -> list[str] | None:
        """The notes of a check that confirms a constrained candidate WITHOUT the totals equation that produced it
        (the verified printed rate linking it to another confirmed amount), or None when there is none."""
        linked = rate_consistency_rule(field, {**self.confirmed(), field: value}, self.rate(), self.inclusive)
        return [f"rate_consistency: {linked.detail}"] if linked is not None and linked.passed else None

    def read(self, field: str, method: str) -> _Reading:
        bbox = self.tracks[field].record.source.bbox if self.tracks[field].record.source else None
        if method == "text_layer":
            found = (self.layer or {}).get(field)
            if found is None or not found.text:
                return _Reading(method, None, None, None)
            sure = found.conf if field == "vendor_name" else TEXT_LAYER_CONFIDENCE  # the name may be only a guess at who sells
            return _Reading(method, found.text, sure, list(found.bbox))
        if method == "vision_model":
            self.vision_calls += 1
        text, conf = read_step(method, self.image, field, tuple(bbox), self.vision)
        return _Reading(method, text, conf, list(bbox))

    def vision_skip(self) -> str | None:
        if self.vision is None or isinstance(self.vision, NullVisionProvider):
            return "no vision provider"
        if self.vision_calls >= self.limits.max_vision_calls:
            return f"vision budget used up ({self.limits.max_vision_calls} calls per document)"
        return None

    def reread(self, field: str) -> bool:
        if not self.open(field):
            return False
        track = self.tracks[field]
        diag = self.diagnosis(field)
        for method in self.ladder(field, diag):
            if method in ("derive", "history") or not self.open(field):
                continue
            if not self.can_try(field):
                break
            bbox = track.record.source.bbox if track.record.source else None
            pending = None
            if method == "constrained":
                pending = self.constrained(field)
                if pending is None:
                    continue
                key = pending[0]
            else:
                key = (method, tuple(bbox) if bbox and method != "text_layer" else None)
            if key in track.tried:
                continue
            track.tried.add(key)
            if method == "vision_model" and (why := self.vision_skip()):
                track.skipped[method] = why
                self.log(field, diag, method, None, None, "not_checked", "skipped", f"skipped ({why})",
                         note=f"Vision step skipped: {why}.")
                continue
            if pending is not None:
                reading = _Reading(method, pending[1], None, list(bbox))
            else:
                reading = self.read(field, method)
            track.made += 1
            track.readings.append(reading)
            state, notes = self.gate(field, reading)
            if state == "passed" and method == "constrained":
                # the totals equation made this candidate, so it cannot also be its proof: only another check can
                proof = self.independent(field, reading.text)
                if proof is None:
                    state, notes = "not_checked", []
                else:
                    notes = [n for n in notes if not n.startswith("totals:")] + proof
            if state == "passed":
                self.log(field, diag, method, reading.text, reading.conf, state, "recovered",
                         f"passed the verification gate ({_rules(notes)}): healed")
                self.settle(field, self.accept(field, reading, notes, FieldStatus.HEALED), "self")
                return True
            verdict = "rejected: a check failed on it" if state == "failed" else "rejected: nothing could confirm it"
            if method == "constrained" and reading.text is None:
                verdict = "rejected: the expected amount does not fit the visible characters"
            elif method == "constrained" and state == "not_checked":
                verdict = "rejected: only the equation that produced it could confirm it"
            self.log(field, diag, method, reading.text, reading.conf, state, "unsuccessful", verdict)
        return False

    def inputs(self) -> Texts:
        """The values a calculation may start from: verified or healed only."""
        values = {
            name: t.record.final_value for name, t in self.tracks.items()
            if name in AMOUNT_FIELDS | {"tax_rate"} and t.record.status in (FieldStatus.VERIFIED, FieldStatus.HEALED)
        }
        for optional in ("discount", "shipping"):
            if optional not in self.tracks:  # the page prints no such line
                values[optional] = "0.00"
        return values

    def add_rate(self) -> None:
        """A rate printed too small to read has no record at all: add one when the amounts give a certain answer."""
        if "tax_rate" in self.tracks:
            return
        found = derive("tax_rate", self.inputs(), inclusive=self.inclusive)
        if found is None:
            return
        record = FieldRecord(
            field="tax_rate", original_value=None, final_value=found.value, status=FieldStatus.DERIVED,
            method="derive", evidence=Evidence(kind="formula", formula=found.formula, inputs=found.inputs,
                                               note="calculated from verified amounts of this document"),
        )
        self.tracks["tax_rate"] = _Track(record, [], [], None)
        self.say("tax_rate", "recovery", f"Tax rate calculated from verified amounts -> {found.value}")

    def derive(self, field: str) -> bool:
        if field not in self.tracks or not self.open(field) or not self.can_try(field, offline=True):
            return False
        track = self.tracks[field]
        # with a round-off line the total is not the exact sum, so a part worked out from it would be a few paise wrong
        found = None if self.rounded and field != "tax_rate" else derive(field, self.inputs(), inclusive=self.inclusive)
        if found is not None and field in ("tax", "subtotal") and _whole_total(found.inputs):
            found = None
        if found is None:
            note = "it cannot be calculated, because the amounts it needs are not verified"
            if note not in track.notes:
                track.notes.append(note)
            return False
        key = ("derive", found.formula, tuple(sorted(found.inputs.items())))
        if key in track.tried:
            return False
        track.tried.add(key)
        track.made += 1
        diag = self.diagnosis(field)
        number = parse_rate if field == "tax_rate" else parse_amount
        value = number(found.value)
        clash = next((
            r for r in track.readings
            if r.text and (amount := number(r.text)) is not None and abs(amount - value) > (0 if field == "tax_rate" else AGREEMENT)
            and (r.method == "text_layer" or (r.conf is not None and r.conf >= ACCEPT_THRESHOLD))
        ), None)
        if clash is not None:  # the page clearly shows something else: calculating would replace it silently
            self.log(field, diag, "derive", found.value, None, "failed", "unsuccessful",
                     "rejected: the page clearly shows a different amount")
            return False
        self.log(field, diag, "derive", found.value, None, "not_checked", "recovered", f"derived ({found.formula})")
        old = track.record
        self.settle(field, FieldRecord(
            field=field, original_value=old.original_value, final_value=found.value, status=FieldStatus.DERIVED,
            method="derive", source=old.source, recovery_history=list(track.history),
            evidence=Evidence(kind="formula", formula=found.formula, inputs=found.inputs,
                              note="calculated from verified amounts of this document; never verified by this formula"),
        ), "self")
        return True

    def fill(self, field: str) -> bool:
        if field not in FILLABLE or field not in self.tracks or not self.open(field):
            return False
        track = self.tracks[field]
        if not self.history:
            note = "no earlier documents are available to fill it"
            if note not in track.notes:
                track.notes.append(note)
            return False
        if not self.can_try(field, offline=True):
            return False
        current = self.confirmed()  # what this document settled; filled values are never evidence
        # the field's own readings of the page: each clearly read one must agree with the history value (the page
        # wins), and one with an unreadable character (`?`) lets through only values that fit its visible characters
        own = list(dict.fromkeys(
            r.text for r in track.readings
            if r.text and any(c.isalnum() for c in r.text)  # a glyph of noise ("|") is no reading of the field
            and ("?" in r.text or r.method == "text_layer" or (r.conf is not None and r.conf >= CLEAR_READING))
        )) or [None]
        key = ("history", tuple(sorted((k, v or "") for k, v in current.items() if k in FILLABLE)), tuple(map(str, own)))
        if key in track.tried:
            return False
        track.tried.add(key)
        track.made += 1
        diag = self.diagnosis(field)
        fills = [lookup(self.history, {**current, field: reading}, field) for reading in own]
        found = fills[0] if all(f is not None and f.value == fills[0].value for f in fills) else None
        if found is None:
            unread = own != [None] and lookup(self.history, {**current, field: None}, field) is not None
            self.log(field, diag, "history", None, None, "not_checked", "unsuccessful",
                     "rejected: this document reads something else" if unread
                     else "no earlier verified document of this vendor settles it")
            return False
        self.log(field, diag, "history", found.value, None, "not_checked", "recovered",
                 f"filled from {len(found.source_documents)} earlier document(s)")
        old = track.record
        self.settle(field, FieldRecord(
            field=field, original_value=old.original_value, final_value=found.value, status=FieldStatus.FROM_HISTORY,
            method="history", source=old.source, recovery_history=list(track.history),
            evidence=Evidence(kind="history", source_documents=list(found.source_documents),
                              note=f"matched by {'GSTIN' if found.rule == 'tax_id' else 'vendor name and ' + found.rule.split('_')[1]}"),
        ), "self")
        return True

    def text_layer_conflicts(self) -> None:
        """A field no rule checks, verified by OCR confidence, whose PDF text layer says something else has a
        conflict: it is unverified (the gate needs no conflicting reading) and healing goes on from there."""
        for name, track in self.tracks.items():
            record = track.record
            found = (self.layer or {}).get(name)
            if (record.status != FieldStatus.VERIFIED or name in RULE_FIELDS or found is None or not found.text
                    or _same(found.text, record.final_value)):
                continue
            conf = next((s.value for s in record.confidence.signals if s.name == "ocr"), None) if record.confidence else None
            bbox = list(record.source.bbox) if record.source else None
            track.history = [Attempt(attempt=1, method="ocr", result=record.original_value, confidence=conf)]
            track.readings = [_Reading("ocr", record.original_value, conf, bbox)]
            track.orig_conf, track.conflict = conf, True
            track.record = FieldRecord(
                field=name, original_value=record.original_value, final_value=None, status=FieldStatus.NOT_RECOVERABLE,
                reason=AWAITING_HEALING, source=record.source, recovery_history=list(track.history),
            )
            reading = _Reading("text_layer", found.text, TEXT_LAYER_CONFIDENCE, list(found.bbox))
            track.readings.append(reading)
            track.tried.add(("text_layer", None))
            track.made += 1
            diag = Diagnosis(
                "low_confidence", "The PDF text layer and the OCR reading disagree",
                "The document's own text layer says something else than what OCR read, so neither is taken on trust.",
            )
            self.log(name, diag, "text_layer", found.text, TEXT_LAYER_CONFIDENCE, "failed", "unsuccessful",
                     "rejected: it conflicts with the OCR reading")

    # --- the loop

    def heal(self) -> DocumentResult:
        before = {name: (t.record.status, len(t.history)) for name, t in self.tracks.items()}
        if self.rereads:
            self.text_layer_conflicts()
        for _ in range(MAX_PASSES):
            changed = False
            for name in self.order() if self.rereads else ():
                changed |= self.reread(name)
            for name in (*DERIVABLE, "tax_rate"):
                changed |= self.derive(name)
            for name in FIELDS:
                if name in FILLABLE:
                    changed |= self.fill(name)
            if not changed or self.timed_out:
                break
        self.add_rate()
        return self.finish(before)

    def order(self) -> list[str]:
        """Unresolved fields, least confident first (a field nothing was read for comes first)."""
        names = [n for n in FIELDS if n in self.tracks and self.open(n)]
        return sorted(names, key=lambda n: (self.tracks[n].orig_conf if self.tracks[n].orig_conf is not None else -1.0, FIELDS.index(n)))

    def reason(self, track: _Track) -> str:
        if track.conflict:
            base = "The OCR reading and the PDF text layer disagree"
        elif track.record.source is None:
            base = NOT_FOUND
        else:
            base = "Could not be verified"
        tried = []
        for attempt in track.history[1:] if track.history and track.history[0].method == "ocr" else track.history:
            label = _TRIED[attempt.method]
            if attempt.method in track.skipped:
                label += f" (skipped: {track.skipped[attempt.method]})"
            if label not in tried:
                tried.append(label)
        parts = [base]
        if tried:
            parts.append(f"Tried {', '.join(tried)}; no reading passed the verification gate")
        if track.record.field not in RULE_FIELDS and (verdict := self.text_verdict(track)):
            parts.append(verdict)
        elif not track.notes:
            parts.append("It has no region to re-read and is never calculated or taken from earlier documents"
                         if track.record.source is None else "No healing strategy applies to it")
        parts += track.notes
        if self.timed_out:
            parts.append(f"healing stopped at the time limit ({self.limits.max_seconds:g} s)")
        return ". ".join(p[0].upper() + p[1:] for p in parts) + "."

    def text_verdict(self, track: _Track) -> str | None:
        """Why the readings of a field no rule checks did not settle it: they disagree, or the only well-formed
        reading came from a vision model alone. None when neither applies."""
        field = track.record.field
        clean = [r for r in track.readings if r.text and not text_problem(field, r.text)]
        distinct: list[_Reading] = []
        for r in clean:
            if _confident(r) and not any(_agree(r.text, d.text) for d in distinct):
                distinct.append(r)
        if len(distinct) >= 2:
            return f"Readings disagree: {_described(distinct[0])} vs {_described(distinct[1])}"
        lone = next((r for r in clean if r.method == "vision_model"), None)
        if lone is not None:
            return f"The {_described(lone)} was not corroborated by a second, independent method"
        return None

    def summary_line(self, record: FieldRecord) -> str:
        """One line per field healing touched: the initial reading, each method's reading, the validation result,
        the final value and the final status (short, sanitised readings only)."""
        track = self.tracks[record.field]
        history = track.history
        first = history[0] if history and history[0].method == "ocr" else None
        quoted = lambda text: f"'{_short(text)}'" if text else "none"  # noqa: E731
        parts = [f"initial {quoted(first.result if first else None)}"]
        for attempt in history[1:] if first else history:
            if attempt.result is None and attempt.method in track.skipped:
                got = f"skipped ({track.skipped[attempt.method]})"
            else:
                got = quoted(attempt.result) + (f" ({attempt.confidence:.2f})" if attempt.confidence is not None else "")
            parts.append(f"{_READER.get(attempt.method, _STEP.get(attempt.method, attempt.method))} {got}")
        if record.status == FieldStatus.NOT_RECOVERABLE:
            verdict = (self.text_verdict(track) if record.field not in RULE_FIELDS else None) \
                or "no reading passed the verification gate"
            validation = verdict[0].lower() + verdict[1:]
        elif record.status in (FieldStatus.DERIVED, FieldStatus.FROM_HISTORY):
            validation = record.evidence.formula or record.evidence.note or "not checked" if record.evidence else "not checked"
        else:
            validation = f"{_rules(record.checks_passed)} passed"
        parts += [f"validation: {validation}", f"final value {quoted(record.final_value)}", record.status.value]
        label = field_label(record.field)
        return f"{label[0].upper()}{label[1:]}: " + " -> ".join(parts)

    def finish(self, before: dict) -> DocumentResult:
        rate = self.rate()
        fields = []
        for name in FIELDS:
            if name not in self.tracks:
                continue
            track = self.tracks[name]
            record = track.record
            if record.status == FieldStatus.NOT_RECOVERABLE:
                record = record.model_copy(update={"reason": self.reason(track), "recovery_history": list(track.history)})
            fields.append(record)
            if before.get(name, (None, 0))[1] != len(track.history):  # healing worked on it in this run
                self.say(name, "recovery", self.summary_line(record))
        read_texts = {r.field: r.final_value if r.final_value is not None else r.original_value for r in fields}
        updated = []
        for record in fields:
            if before.get(record.field) == (record.status, len(record.recovery_history)) and record.status != FieldStatus.NOT_RECOVERABLE:
                updated.append(record)  # untouched: its confidence stands
                continue
            if record.status in (FieldStatus.DERIVED, FieldStatus.FROM_HISTORY):
                confidence = None  # no reading of the page stands behind the value
            else:
                confidence = field_confidence(record, self.tracks[record.field].orig_conf, read_texts, self.today,
                                              self.inclusive, rate)
            updated.append(record.model_copy(update={"confidence": confidence}))
        result = self.result
        result.fields = updated
        confirmed = {
            r.field: r.final_value if r.status in (FieldStatus.VERIFIED, FieldStatus.HEALED) else None for r in updated
        }
        result.rule_results = [run_rule(name, confirmed, self.today, inclusive=self.inclusive) for name in RULE_INPUTS
                               if rule_applies(name, confirmed)]
        result.recovery_events = list(result.recovery_events) + self.events
        result.validated_on = self.today.isoformat()
        return ensure_derived(result, self.today)


def _rules(notes: list[str]) -> str:
    names = list(dict.fromkeys(n.split(":", 1)[0] for n in notes))
    return ", ".join(names) or "gate"


def heal_document(
    result: DocumentResult,
    image: np.ndarray,
    *,
    words: list[Word] | None = None,
    text_words: list[Word] | None = None,
    vision: VisionProvider | None,
    history: list[HistoryDoc] | None = None,
    limits: HealLimits,
    clock: Callable[[], float] = time.monotonic,
    now: Callable[[], datetime] = utcnow,
    progress: Callable[[Event], None] | None = None,
    today: date | None = None,
    rereads: bool = True,
    proofs: dict[Decimal, str] | None = None,
) -> DocumentResult:
    """Heal every field of `result` the first read could not confirm (see the module docstring). Returns a new
    result; `result` is not modified. `image` is the page the fields' regions refer to; `text_words` the PDF text
    layer (a second reading, judged by the gate, never merged); `vision` may be None (vision steps are logged as
    skipped); `history` the verified fields of earlier documents of the same workspace, newest first. `words` (the
    page's OCR words) confirm a text-layer reading that says the same in the same place; `proofs` are the amounts the page
    states a second time as its total (`proof.total_proofs`).
    `rereads=False` runs only the derive and history strategies (used to retry a finished document when a related
    document arrives): nothing is read again and no re-read attempt is logged.
    """
    today = today or (date.fromisoformat(result.validated_on) if result.validated_on else date.today())
    return _Healer(result, image, text_words, vision, history, limits, clock, now, progress, today, rereads, words, proofs).heal()
