"""Derived, never stored-as-truth fields: per-field state, summary, outcome and validations.

`ensure_derived(result, today=None, *, rules_enabled=None, required_fields=None)` is PURE: it
returns an updated deep copy and leaves its argument untouched, so call it as
`result = ensure_derived(result)`. It is idempotent, and it is the single place these values are
computed (pipeline, store reads, every write path), so old stored rows are completed the same way
new ones are. It never changes a field's status or final_value: `required` and `invoice_number`
are validations only, and the GST-rate check is a hint only. Nothing here verifies a field.

Validations read the value a rule would see: the final value when there is one, else the machine
reading (`original_value`), so a failed rule can say what was read. A person's review value is
never fed to a rule here (that is a separate, informational check on the review itself).
"""

from collections.abc import Collection
from datetime import date
from typing import Literal

from app.config import RULE_NAMES, required_fields_from_env, rules_from_env
from app.rules import RULE_INPUTS, present, run_rule
from app.schema import DocumentResult, FieldRecord, FieldStatus, Summary, Validation

_FIELD_LABELS = {
    "invoice_number": "invoice number", "date": "date", "customer_name": "customer name",
    "subtotal": "subtotal", "tax": "tax", "total": "total", "gstin": "GSTIN",
}
_META: dict[str, tuple[str, Literal["error", "warning"], str]] = {
    "totals": ("Totals check", "error", "subtotal + tax equals total (within 1.00)"),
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
_FAILED_ADVICE = {
    "totals": "Compare subtotal, tax and total with the document and review the one that looks misread. "
              "VERIX does not change a value on its own.",
    "gst_rate": "Hint only: confirm the tax amount on the document. This check never verifies or rejects a value by itself.",
    "date": "Check the date printed on the document: it must be a real date that is not in the future.",
    "gstin": "Check the GSTIN character by character on the document (O/0, I/1 and B/8 are easy to confuse).",
    "invoice_number": "Check the invoice number on the document.",
}
_STATE_FIELDS = (
    "verified", "recovered", "pending_verification", "needs_review", "human_reviewed", "rejected", "not_processed",
)


def _label(field: str) -> str:
    return _FIELD_LABELS.get(field, field)


def _names(fields: list[str]) -> str:
    return ", ".join(_label(f) for f in fields)


def _read(record: FieldRecord) -> str | None:
    """What the machine read: the final value, else the original reading."""
    return record.final_value if record.final_value is not None else (record.original_value or None)


def _unreadable_page(result: DocumentResult) -> bool:
    """Nothing at all was read: no field has a reading, a region, a recovery attempt or a suggestion."""
    return bool(result.fields) and all(
        f.original_value is None and f.final_value is None and f.source is None
        and not f.recovery_history and f.suggestion is None
        for f in result.fields
    )


def _state(record: FieldRecord, unreadable: bool) -> str:
    if record.status == FieldStatus.VERIFIED:
        return "verified"
    if record.status == FieldStatus.RECOVERED_VERIFIED:
        return "recovered"
    if record.review is not None:
        return "rejected" if record.review.decision == "rejected" else "human_reviewed"
    if record.suggestion is not None:
        return "pending_verification"
    return "not_processed" if unreadable else "needs_review"


def _outcome(states: list[str]) -> str:
    if not states or all(s == "not_processed" for s in states):
        return "not_processed"
    if any(s in ("needs_review", "pending_verification", "rejected", "human_reviewed", "not_processed") for s in states):
        return "needs_review"
    return "recovered" if "recovered" in states else "verified"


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
    fields = list(RULE_INPUTS[rule])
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
            f"Look at the document for {_names(absent)}, retry recovery or enter the value in review.",
            attempted, absent,
        )
    outcome = run_rule(rule, read, today)
    if outcome.passed:
        return _validation(rule, "passed", fields, actual, expected, outcome.detail, "No action needed.", attempted)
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
            f"Find {_names(missing)} on the document and enter it in review (a person's entry is not "
            "counted as read by the machine), or retry recovery.",
            attempted, missing,
        )
    return _validation(
        "required", "passed", fields, actual, expected, f"All required fields were read: {_names(fields)}.",
        "No action needed.", attempted,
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
        "The invoice number has a plausible length and contains a digit.", "No action needed.", attempted,
    )


def _off(rule: str, why: str, fields: list[str]) -> Validation:
    return _validation(rule, "not_applicable", fields, {}, _META[rule][2], why, "None. This check does not run.", [])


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
    """Return a copy of `result` with state, validations, summary and outcome (re)computed.

    The rules are judged "as of" `today`, else the date recorded in `result.validated_on` (set when it was
    processed or recovered, so a stored result does not change with the clock), else the current date (old rows).
    """
    today = today or (date.fromisoformat(result.validated_on) if result.validated_on else date.today())
    enabled = rules_from_env() if rules_enabled is None else rules_enabled
    required = required_fields_from_env() if required_fields is None else required_fields
    out = result.model_copy(deep=True)

    unreadable = _unreadable_page(out)
    for record in out.fields:
        record.state = _state(record, unreadable)
    states = [f.state for f in out.fields]

    out.validations = _validations(out, today, enabled, required)
    history_attempts = sum(max(len(f.recovery_history) - 1, 0) for f in out.fields)
    counts = {name: states.count(name) for name in _STATE_FIELDS}
    out.summary = Summary(
        fields=len(out.fields),
        validations_failed=sum(v.status == "failed" for v in out.validations),
        recovery_attempts=len(out.recovery_events) or history_attempts,
        **counts,
    )
    out.outcome = _outcome(states)
    return out
