"""Shared result schema. The frontend consumes the JSON Schema exported from here."""

from enum import Enum
from typing import Annotated, Literal

from datetime import date

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class _Model(BaseModel):
    """Closed models: the frontend generates exact TypeScript types from the JSON Schema."""

    model_config = ConfigDict(extra="forbid")


class FieldStatus(str, Enum):
    VERIFIED = "verified"
    RECOVERED_VERIFIED = "recovered_verified"
    NEEDS_REVIEW = "needs_review"


class Source(_Model):
    page: int
    bbox: Annotated[list[int], Field(min_length=4, max_length=4)]  # x0, y0, x1, y1


AttemptMethod = Literal[
    "ocr", "enhance_reocr", "alt_ocr", "vision_model",
    "preprocess_contrast", "preprocess_deskew", "preprocess_binarize",
]
ValidationState = Literal["passed", "failed", "not_checked"]
FieldState = Literal[
    "verified", "recovered", "pending_verification", "needs_review",
    "human_reviewed", "rejected", "not_processed",
]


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


class Review(_Model):
    """A person's decision on a field the machine could not verify.

    It never changes the field's status or final_value: the field stays needs_review.
    """

    decision: Literal["confirmed", "corrected", "accepted_suggestion", "rejected"]
    value: Annotated[str, Field(min_length=1, max_length=200)]
    note: Annotated[str, Field(max_length=500)] | None = None
    at: str
    previous_value: str | None = None  # the machine reading when the review was saved
    validation: ValidationState = "not_checked"  # the person's value tested against the rules (informational)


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


class Suggestion(_Model):
    """A candidate value. It is never a final value: only a person can accept it, and only a rule can verify it."""

    value: Annotated[str, Field(min_length=1, max_length=200)]
    method: Literal["format_correction", "arithmetic", "reread"]
    validation: ValidationState
    basis: Annotated[str, Field(max_length=300)]
    at: str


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
    method: AttemptMethod | Literal["format_correction", "arithmetic"]
    recovered_value: str | None
    confidence_before: float | None
    confidence_after: float | None
    validation_result: ValidationState
    outcome: Literal["recovered", "unsuccessful", "awaiting_verification", "human_review_required"]


class Summary(_Model):
    fields: int
    verified: int
    recovered: int
    pending_verification: int
    needs_review: int
    human_reviewed: int
    rejected: int
    not_processed: int
    validations_failed: int
    recovery_attempts: int


class Event(_Model):
    """One line of the document's audit timeline."""

    at: str
    kind: Literal["upload", "ocr", "rule", "recovery", "vision", "review", "export"]
    field: str | None = None
    message: Annotated[str, Field(max_length=500)]


class FieldRecord(_Model):
    field: str
    original_value: str | None
    final_value: str | None
    status: FieldStatus
    source: Source | None = None
    recovery_history: list[Attempt] = Field(default_factory=list)
    verification: str | None = None
    reviewed_by: str | None = None
    review: Review | None = None
    confidence: Confidence | None = None  # None = no real signal exists (e.g. nothing was read)
    suggestion: Suggestion | None = None
    state: FieldState | None = None  # derived by derived.ensure_derived

    @model_validator(mode="after")
    def _enforce_status_rules(self) -> "FieldRecord":
        if self.status == FieldStatus.NEEDS_REVIEW:
            if self.final_value is not None:
                raise ValueError("needs_review requires final_value to be None")
        else:
            if not self.verification:
                raise ValueError(f"{self.status.value} requires a verification note")
            if self.final_value is None:
                raise ValueError(f"{self.status.value} requires a final_value")
        if self.review is not None and self.status != FieldStatus.NEEDS_REVIEW:
            raise ValueError("only a needs_review field can carry a human review")
        if self.status == FieldStatus.RECOVERED_VERIFIED and not self.recovery_history:
            raise ValueError("recovered_verified requires a recovery_history")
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
    recovery_runs: int = 0
    outcome: Literal["verified", "recovered", "needs_review", "not_processed"] | None = None  # derived
    summary: Summary | None = None  # derived
    validated_on: str | None = None  # ISO date the rules were last evaluated on; None for rows stored before it existed

    @field_validator("validated_on")
    @classmethod
    def _iso_date(cls, value: str | None) -> str | None:
        if value is not None:
            date.fromisoformat(value)
        return value
