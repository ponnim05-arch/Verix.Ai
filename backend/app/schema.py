"""Shared result schema. The frontend consumes the JSON Schema exported from here."""

from enum import Enum
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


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


class Attempt(_Model):
    attempt: int
    method: Literal["ocr", "enhance_reocr", "alt_ocr", "vision_model"]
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

    decision: Literal["confirmed", "corrected"]
    value: Annotated[str, Field(min_length=1, max_length=200)]
    note: Annotated[str, Field(max_length=500)] | None = None
    at: str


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
