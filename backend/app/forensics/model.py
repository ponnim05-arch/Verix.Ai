"""What an authenticity check produces. Closed models: the web page's types follow them (frontend/src/apitypes.ts)."""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

Verdict = Literal["likely_genuine", "suspicious", "potentially_forged", "unverified"]
# strong: a direct trace of a changed value. moderate: hard to explain innocently. weak: has innocent causes. info: context.
Strength = Literal["strong", "moderate", "weak", "info"]
# not_run is never a pass: the check could not be carried out and the summary says why.
CheckStatus = Literal["passed", "flagged", "not_applicable", "not_run"]
CheckId = Literal[
    "file", "pdf_history", "pdf_overlay", "pdf_annotations", "pdf_fonts", "pdf_signature", "pdf_embedded_data",
    "image_editor", "image_ink", "image_paper", "image_copy", "image_detector",
    "arithmetic", "words", "dates", "gstin", "qr", "duplicate",
]
CHECK_LABELS: dict[str, str] = {
    "file": "File type and fingerprint",
    "pdf_history": "Earlier versions inside the PDF",
    "pdf_overlay": "Covered or replaced text",
    "pdf_annotations": "Notes laid over the page",
    "pdf_fonts": "Fonts of the key values",
    "pdf_signature": "Digital signature",
    "pdf_embedded_data": "Invoice data inside the PDF",
    "image_editor": "Traces of an image editor",
    "image_ink": "Print of the amounts",
    "image_paper": "Paper behind the amounts",
    "image_copy": "Copied digits",
    "image_detector": "Pretrained detector (optional)",
    "arithmetic": "Sums",
    "words": "Amount in words",
    "dates": "Dates",
    "gstin": "GSTIN",
    "qr": "QR code and IRN",
    "duplicate": "Earlier uploads",
}


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Finding(_Model):
    check: CheckId
    strength: Strength
    title: str
    detail: str
    field: str | None = None
    page: int | None = None
    bbox: Annotated[list[int], Field(min_length=4, max_length=4)] | None = None  # pixels of the stored page image
    before: str | None = None  # what stood there, when the file itself shows it
    after: str | None = None


class Check(_Model):
    id: CheckId
    label: str
    status: CheckStatus
    summary: str


class FileFacts(_Model):
    sha256: str
    size: int
    type: Literal["pdf", "jpeg", "png", "unknown"]
    kind: Literal["digital_pdf", "scanned_pdf", "image", "unknown"]
    pages: int
    facts: dict[str, str] = Field(default_factory=dict)  # producer, creator, dates, camera... as written in the file


class GstinFacts(_Model):
    number: str | None
    valid_format: bool | None  # None: no GSTIN was read
    state: str | None = None
    registry: Literal["found", "not_found", "unavailable", "not_checked"]
    registry_note: str


class QrFacts(_Model):
    kind: Literal["none", "e_invoice", "upi", "other", "unreadable"]
    signature: Literal["valid", "invalid", "not_verified", "not_applicable"]
    note: str
    fields: dict[str, str] = Field(default_factory=dict)


class Picture(_Model):
    name: str
    title: str
    note: str


class Authenticity(_Model):
    version: int = 1
    verdict: Verdict
    headline: str
    reasons: list[str]
    risk_points: Annotated[int, Field(ge=0, le=100)]  # added up by fusion.POINTS; not a probability
    findings: list[Finding]
    checks: list[Check]
    file: FileFacts
    gstin: GstinFacts
    qr: QrFacts
    pictures: list[Picture] = Field(default_factory=list)
    limits: list[str]
    analysed_at: str


class Outcome:
    """What one check gives back: its status line and what it found."""

    def __init__(self, check: str, status: str, summary: str, findings: list[Finding] | None = None):
        self.check = Check(id=check, label=CHECK_LABELS[check], status=status, summary=summary)
        self.findings = findings or []


def flagged(check: str, summary: str, findings: list[Finding]) -> Outcome:
    """Flagged when something counts against the invoice; findings that are only context leave the check passed."""
    against = any(f.strength != "info" for f in findings)
    return Outcome(check, "flagged" if against else "passed", summary, findings)
