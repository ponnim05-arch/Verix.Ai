"""Derived, never stored-as-truth fields: summary, outcome and validations.

`ensure_derived(result, today=None, *, rules_enabled=None, required_fields=None)` is PURE: it
returns an updated deep copy and leaves its argument untouched, so call it as
`result = ensure_derived(result)`. It is idempotent, and it is the single place these values are
computed (pipeline, store reads, every write path), so old stored rows are completed the same way
new ones are. It never changes a field's status or final_value: `required` and `invoice_number`
are validations only, and the GST-rate check is a hint only. Nothing here verifies a field.

Validations read the value a rule would see: the final value when there is one, else the machine
reading (`original_value`), so a failed rule can say what was read. A derived amount is never
confirmed by the equation that produced it: the totals check says so instead of passing.
"""

from collections.abc import Collection
from datetime import date
from typing import Literal

from app.config import RULE_NAMES, required_fields_from_env, rules_from_env
from app.rules import RULE_INPUTS, present, rule_inputs, run_rule
from app.schema import DocumentResult, FieldRecord, FieldStatus, Summary, Validation

_FIELD_LABELS = {
    "invoice_number": "invoice number", "date": "date", "customer_name": "customer name",
    "subtotal": "subtotal", "tax": "tax", "total": "total", "gstin": "GSTIN",
    "vendor_name": "vendor name", "vendor_address": "vendor address", "vendor_phone": "vendor phone",
    "vendor_email": "vendor email", "discount": "discount", "shipping": "shipping", "tax_rate": "tax rate",
}
_META: dict[str, tuple[str, Literal["error", "warning"], str]] = {
    "totals": ("Totals check", "error", "subtotal + tax equals total (within a paisa, or half a rupee for a whole-number total)"),
    "gst_rate": (
        "GST rate check", "warning",
        "tax is a standard GST slab (0, 5, 12, 18 or 28 percent) of the subtotal, within half a point; a hint only",
    ),
    "date": (
        "Date check", "error",
        "a real calendar date that is not in the future, written dd/mm/yyyy, dd-mm-yyyy or yyyy-mm-dd",
    ),
    "gstin": (
        "GSTIN check", "error",
        "15 characters in the GSTIN layout (2 digits, 5 letters, 4 digits, 1 letter, 1 entity character, Z) "
        "ending in the correct check character",
    ),
    "required": ("Required fields", "error", "every required field has been read"),
    "invoice_number": ("Invoice number format", "warning", "3 to 40 characters with at least one digit"),
}
_HEAL_NOTE = "The agent re-reads the region and tries its other strategies on its own; a value is only filled when it passes the verification gate."
_FAILED_ADVICE = {
    "totals": f"Subtotal, tax and total do not agree, so one of them is a suspect misread. {_HEAL_NOTE}",
    "gst_rate": "Hint only: the tax amount looks unusual for a standard GST slab. This check never verifies or rejects a value by itself.",
    "date": "The date must be a real date that is not in the future. " + _HEAL_NOTE,
    "gstin": "The GSTIN must have the right layout and check character (O/0, I/1 and B/8 are easy to confuse). " + _HEAL_NOTE,
    "invoice_number": "The invoice number looks wrong. " + _HEAL_NOTE,
}
_CALCULATED_TOTALS = (
    "An amount was calculated from the other amounts, so this check cannot independently confirm it "
    "(the same equation produced it)."
)


def _label(field: str) -> str:
    return _FIELD_LABELS.get(field, field)


def _names(fields: list[str]) -> str:
    return ", ".join(_label(f) for f in fields)


def _read(record: FieldRecord) -> str | None:
    """What the machine read: the final value, else the original reading."""
    return record.final_value if record.final_value is not None else (record.original_value or None)


def _outcome(result: DocumentResult) -> str:
    """processing while a job is queued or running; failed if it failed; else complete only if every field has a value."""
    if result.processing in ("queued", "running"):
        return "processing"
    if result.processing == "failed":
        return "failed"
    return "partial" if any(f.status == FieldStatus.NOT_RECOVERABLE for f in result.fields) else "complete"


def _tried(result: DocumentResult, fields: list[str]) -> list[str]:
    """Recovery methods tried on these fields, in order, from the attempt log and the recovery events."""
    methods: list[str] = []
    for record in result.fields:
        if record.field in fields:
            methods += [a.method for a in record.recovery_history[1:]]  # attempt 1 is the original read
    methods += [e.method for e in result.recovery_events if e.field in fields]
    return list(dict.fromkeys(methods))


def _validation(
    rule: str, status: str, fields: list[str], actual: dict[str, str | None],
    expected: str, reason: str, suggestion: str, attempted: list[str], failing: list[str] | None = None,
) -> Validation:
    label, severity, _ = _META[rule]
    return Validation(
        rule=rule, label=label, status=status, severity=severity, fields=fields, actual=actual,
        expected=expected, reason=reason, suggestion=suggestion, attempted=attempted,
        failing_fields=failing or [],
    )


def _rule_validation(rule: str, read: dict[str, str | None], today: date, result: DocumentResult) -> Validation:
    fields = list(rule_inputs(rule, read, result.tax_inclusive))
    actual = {f: read.get(f) for f in fields}
    expected = _META[rule][2]
    attempted = _tried(result, fields)
    absent = [f for f in fields if not present(f, read)]
    if absent:
        unread = [f for f in absent if not read.get(f)]
        unparsed = [f for f in absent if read.get(f)]
        parts = []
        if unread:
            parts.append(f"{_names(unread)} could not be read")
        if unparsed:
            parts.append(f"{_names(unparsed)} could not be understood as an amount")
        return _validation(
            rule, "failed", fields, actual, expected,
            f"Cannot be checked: {' and '.join(parts)}.",
            f"The agent could not read {_names(absent)} and never invents a value. {_HEAL_NOTE}",
            attempted, absent,
        )
    if rule == "totals" and any(f.status == FieldStatus.DERIVED and f.field in fields for f in result.fields):
        return _validation(rule, "not_applicable", fields, actual, expected, _CALCULATED_TOTALS, "The agent skipped this check.", attempted)
    outcome = run_rule(rule, read, today, inclusive=result.tax_inclusive)
    if outcome.passed:
        return _validation(rule, "passed", fields, actual, expected, outcome.detail, "The check passed, so the agent did nothing further.", attempted)
    # The rule fails on the inputs together (an amount sum or a rate): every input is a possible cause.
    return _validation(rule, "failed", fields, actual, expected, outcome.detail, _FAILED_ADVICE[rule], attempted, fields)


def _required_validation(read: dict[str, str | None], required: tuple[str, ...], result: DocumentResult) -> Validation:
    fields = list(required)
    actual = {f: read.get(f) for f in fields}
    expected = f"every required field is read: {_names(fields)}"
    attempted = _tried(result, fields)
    missing = [f for f in fields if not read.get(f)]
    if missing:
        return _validation(
            "required", "failed", fields, actual, expected, f"Not read: {_names(missing)}.",
            f"The agent could not read {_names(missing)} and never invents a value. {_HEAL_NOTE}",
            attempted, missing,
        )
    return _validation(
        "required", "passed", fields, actual, expected, f"All required fields were read: {_names(fields)}.",
        "The check passed, so the agent did nothing further.", attempted,
    )


def _invoice_number_validation(read: dict[str, str | None], result: DocumentResult) -> Validation:
    value = read.get("invoice_number")
    expected = _META["invoice_number"][2]
    attempted = _tried(result, ["invoice_number"])
    actual = {"invoice_number": value}
    if not value:
        return _validation(
            "invoice_number", "failed", ["invoice_number"], actual, expected,
            "The invoice number could not be read.", _FAILED_ADVICE["invoice_number"], attempted,
            ["invoice_number"],
        )
    problems = []
    if not 3 <= len(value) <= 40:
        problems.append(f"it has {len(value)} characters")
    if not any(c.isdigit() for c in value):
        problems.append("it has no digit")
    if problems:
        return _validation(
            "invoice_number", "failed", ["invoice_number"], actual, expected,
            "The invoice number looks wrong: " + " and ".join(problems) + ".",
            _FAILED_ADVICE["invoice_number"], attempted, ["invoice_number"],
        )
    return _validation(
        "invoice_number", "passed", ["invoice_number"], actual, expected,
        "The invoice number has a plausible length and contains a digit.", "The check passed, so the agent did nothing further.", attempted,
    )


def _off(rule: str, why: str, fields: list[str]) -> Validation:
    return _validation(rule, "not_applicable", fields, {}, _META[rule][2], why, "The agent skipped this check.", [])


def _validations(
    result: DocumentResult, today: date, enabled: Collection[str], required: tuple[str, ...]
) -> list[Validation]:
    read = {f.field: _read(f) for f in result.fields}
    out: list[Validation] = []
    for rule in RULE_NAMES:
        if rule not in enabled:
            fields = list(RULE_INPUTS.get(rule, ())) or (list(required) if rule == "required" else ["invoice_number"])
            out.append(_off(rule, f"The {_META[rule][0].lower()} is switched off (VERIX_RULES).", fields))
        elif rule == "required":
            out.append(
                _required_validation(read, required, result) if required
                else _off(rule, "No required fields are configured (VERIX_REQUIRED_FIELDS).", [])
            )
        elif rule == "invoice_number":
            out.append(_invoice_number_validation(read, result))
        else:
            out.append(_rule_validation(rule, read, today, result))
    return out


def ensure_derived(
    result: DocumentResult,
    today: date | None = None,
    *,
    rules_enabled: Collection[str] | None = None,
    required_fields: tuple[str, ...] | None = None,
) -> DocumentResult:
    """Return a copy of `result` with validations, summary and outcome (re)computed.

    The rules are judged "as of" `today`, else the date recorded in `result.validated_on` (set when it was
    processed or recovered, so a stored result does not change with the clock), else the current date (old rows).
    """
    today = today or (date.fromisoformat(result.validated_on) if result.validated_on else date.today())
    enabled = rules_from_env() if rules_enabled is None else rules_enabled
    required = required_fields_from_env() if required_fields is None else required_fields
    out = result.model_copy(deep=True)

    out.validations = _validations(out, today, enabled, required)
    history_attempts = sum(max(len(f.recovery_history) - 1, 0) for f in out.fields)
    counts = {
        name: sum(f.status == status for f in out.fields)
        for name, status in (
            ("verified", FieldStatus.VERIFIED), ("healed", FieldStatus.HEALED), ("derived", FieldStatus.DERIVED),
            ("from_history", FieldStatus.FROM_HISTORY), ("not_recoverable", FieldStatus.NOT_RECOVERABLE),
        )
    }
    out.summary = Summary(
        fields=len(out.fields),
        validations_failed=sum(v.status == "failed" for v in out.validations),
        attempts=len(out.recovery_events) or history_attempts,
        **counts,
    )
    out.outcome = _outcome(out)
    return out
