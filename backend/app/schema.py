"""Shared result schema. The frontend consumes the JSON Schema exported from here."""

from enum import Enum
from typing import Literal

from pydantic import BaseModel, Field, model_validator


class FieldStatus(str, Enum):
    VERIFIED = "verified"
    RECOVERED_VERIFIED = "recovered_verified"
    NEEDS_REVIEW = "needs_review"


class Source(BaseModel):
    page: int
    bbox: tuple[int, int, int, int]


class Attempt(BaseModel):
    attempt: int
    method: Literal["ocr", "enhance_reocr", "alt_ocr", "vision_model"]
    result: str | None
    confidence: float | None  # None = the method reports no confidence (e.g. vision model)


class RuleResult(BaseModel):
    name: str
    passed: bool
    detail: str
    fields: list[str]


class FieldRecord(BaseModel):
    field: str
    original_value: str | None
    final_value: str | None
    status: FieldStatus
    source: Source | None = None
    recovery_history: list[Attempt] = Field(default_factory=list)
    verification: str | None = None
    reviewed_by: str | None = None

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
        if self.status == FieldStatus.RECOVERED_VERIFIED and not self.recovery_history:
            raise ValueError("recovered_verified requires a recovery_history")
        return self


class DocumentResult(BaseModel):
    id: str
    filename: str
    fields: list[FieldRecord]
    rule_results: list[RuleResult]
    warnings: list[str] = Field(default_factory=list)
