"""Shared result schema. The frontend consumes the JSON Schema exported from here."""

from enum import Enum
from typing import Annotated, Literal

from datetime import date

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class _Model(BaseModel):
    """Closed models: the frontend generates exact TypeScript types from the JSON Schema."""

    model_config = ConfigDict(extra="forbid")


class FieldStatus(str, Enum):
    VERIFIED = "verified"  # read directly and confirmed by the verification gate
    HEALED = "healed"  # first read failed; another strategy re-read the source region and the gate passed
    DERIVED = "derived"  # calculated from verified or healed inputs of this document (formula stored)
    FROM_HISTORY = "from_history"  # filled from earlier verified documents of the same workspace
    NOT_RECOVERABLE = "not_recoverable"  # no value stored; `reason` says why


class Source(_Model):
    page: int
    bbox: Annotated[list[int], Field(min_length=4, max_length=4)]  # x0, y0, x1, y1


AttemptMethod = Literal[
    "ocr", "enhance_reocr", "alt_ocr", "vision_model",
    "preprocess_contrast", "preprocess_deskew", "preprocess_binarize",
    "text_layer", "constrained", "derive", "history",
]
ValidationState = Literal["passed", "failed", "not_checked"]
DocumentKind = Literal["invoice", "credit_note", "debit_note", "proforma"]
ProcessingState = Literal["queued", "running", "done", "failed"]


class Attempt(_Model):
    attempt: int
    method: AttemptMethod
    result: str | None
    confidence: float | None  # None = the method reports no confidence (e.g. vision model)


class RuleResult(_Model):
    name: str
    passed: bool
    detail: str
    fields: list[str]


class Signal(_Model):
    """One real input to a confidence score."""

    name: str
    value: float | None
    note: str


class Confidence(_Model):
    """An estimate built from real signals. `estimated` is always true: it is never a measured probability."""

    score: Annotated[float, Field(ge=0, le=1)]
    level: Literal["high", "medium", "low"]
    signals: list[Signal]
    estimated: bool = True
    method: str


class Validation(_Model):
    """One rule, explained: what was read, what the rule expects, why it passed or failed, what to do."""

    rule: str
    label: str
    status: Literal["passed", "failed", "not_applicable"]
    severity: Literal["error", "warning", "info"]
    fields: list[str]
    actual: dict[str, str | None]
    expected: str
    reason: str
    suggestion: str
    attempted: list[str] = Field(default_factory=list)
    # Each method in `attempted` with what came of it, in plain words ("history lookup (no match)",
    # "vision model (skipped: no vision provider)", "calculation (calculated)"): a failed or skipped attempt is
    # never described as done.
    tried: list[str] = Field(default_factory=list)
    # Which of `fields` caused a failure (empty unless status is "failed"). A field listed in `fields`
    # but not here is only covered by the check, e.g. a verified date in a failed Required-fields check.
    failing_fields: list[str] = Field(default_factory=list)


class RecoveryEvent(_Model):
    """One recovery step on one field (filled by the recovery engine; run 0 is the initial pipeline)."""

    id: str
    run: int
    at: str
    field: str
    attempt: int
    original_value: str | None
    detected_error: str
    error_category: Literal[
        "ocr_misread", "arithmetic_mismatch", "invalid_format", "missing_value",
        "low_confidence", "unreadable_region",
    ]
    diagnosis: str
    method: AttemptMethod
    recovered_value: str | None
    confidence_before: float | None
    confidence_after: float | None
    validation_result: ValidationState
    outcome: Literal["recovered", "unsuccessful", "skipped"]


class Summary(_Model):
    fields: int
    verified: int
    healed: int
    derived: int
    from_history: int
    not_recoverable: int
    validations_failed: int
    attempts: int


class Event(_Model):
    """One line of the document's audit timeline."""

    at: str
    kind: Literal["upload", "ocr", "rule", "recovery", "vision", "export"]
    field: str | None = None
    message: Annotated[str, Field(max_length=500)]


class Evidence(_Model):
    """What a filled value rests on: a region of the document, a formula over inputs, or earlier documents."""

    kind: Literal["document", "formula", "history"]
    page: int | None = None
    bbox: Annotated[list[int], Field(min_length=4, max_length=4)] | None = None
    formula: str | None = None
    inputs: dict[str, str] | None = None
    source_documents: list[str] | None = None
    note: str | None = None


class FieldRecord(_Model):
    field: str
    original_value: str | None  # what the first read produced; never overwritten
    final_value: str | None  # set only when the value passed the verification gate
    status: FieldStatus
    method: str | None = None  # how the final value was obtained
    evidence: Evidence | None = None
    checks_passed: list[str] = Field(default_factory=list)
    reason: str | None = None  # why a not_recoverable field has no value
    source: Source | None = None
    recovery_history: list[Attempt] = Field(default_factory=list)
    confidence: Confidence | None = None  # None = no real signal exists (e.g. nothing was read)

    @model_validator(mode="after")
    def _enforce_status_rules(self) -> "FieldRecord":
        if self.status == FieldStatus.NOT_RECOVERABLE:
            if self.final_value is not None:
                raise ValueError("not_recoverable requires final_value to be None")
            if not self.reason:
                raise ValueError("not_recoverable requires a reason")
            return self
        if self.final_value is None:
            raise ValueError(f"{self.status.value} requires a final_value")
        if not self.method:
            raise ValueError(f"{self.status.value} requires a method")
        if self.status in (FieldStatus.DERIVED, FieldStatus.FROM_HISTORY) and self.evidence is None:
            raise ValueError(f"{self.status.value} requires evidence")
        if self.status == FieldStatus.HEALED and not self.recovery_history:
            raise ValueError("healed requires a recovery_history")
        return self


class Item(_Model):
    """One line of an item table whose amounts add up to the invoice (see app.items). Decimal text."""

    name: str
    quantity: str | None = None  # None = not printed, or quantity x rate does not give the amount
    unit: str | None = None
    rate: str | None = None
    amount: str  # as printed on the line
    net: str  # its share of the invoice's amount before tax and delivery
    sure: bool = True  # False: the name was hard to read (the numbers are checked either way)


class Detail(_Model):
    """A further printed detail (see app.details): what was read first, and the value only when something proves it."""

    field: Literal["customer_gstin", "customer_address", "due_date", "cgst", "sgst", "igst", "amount_in_words", "bank_name", "bank_account", "ifsc"]
    label: str
    original_value: str
    value: str | None  # None unless confirmed
    status: Literal["confirmed", "unsure"]
    note: str  # what confirms it, or why it is unsure
    action: str | None = None  # how the value was got when the first reading was not it
    source: Source | None = None

    @model_validator(mode="after")
    def _only_confirmed_has_a_value(self) -> "Detail":
        if (self.status == "confirmed") != (self.value is not None):
            raise ValueError("a detail has a value exactly when it is confirmed")
        return self


class DocumentResult(_Model):
    id: str
    filename: str
    fields: list[FieldRecord]
    rule_results: list[RuleResult]
    warnings: list[str] = Field(default_factory=list)
    events: list[Event] = Field(default_factory=list)
    validations: list[Validation] = Field(default_factory=list)  # derived
    recovery_events: list[RecoveryEvent] = Field(default_factory=list)
    processing: ProcessingState = "done"
    tax_inclusive: bool = False  # the page says its prices include tax: the totals check does not add the tax
    section: Literal["sale", "purchase"] | None = None  # chosen by the person, never read from the page
    kind: DocumentKind = "invoice"
    currency: str | None = None  # ISO code, "mixed", or None when the page does not say (see app.currency)
    items: list[Item] = Field(default_factory=list)  # only a list that adds up is kept
    items_note: str | None = None  # why there is no item list
    details: list[Detail] = Field(default_factory=list)  # further printed details, never used to verify a main field
    content_hash: str | None = None  # SHA-256 of the uploaded file: the same file twice is one invoice
    outcome: Literal["processing", "complete", "partial", "failed"] | None = None  # derived
    summary: Summary | None = None  # derived
    validated_on: str | None = None  # ISO date the rules were last evaluated on; None for rows stored before it existed

    @field_validator("validated_on")
    @classmethod
    def _iso_date(cls, value: str | None) -> str | None:
        if value is not None:
            date.fromisoformat(value)
        return value
