"""What an authenticity check produces. Closed models: the web page's types follow them (frontend/src/apitypes.ts)."""

from typing import Annotated, Literal, NamedTuple

from pydantic import BaseModel, ConfigDict, Field

# potentially_forged is shown as "Edited / manipulation detected"; the name is kept because stored reports carry it.
Verdict = Literal["likely_genuine", "suspicious", "potentially_forged", "ai_generated", "unverified"]
# strong: a direct trace of a changed value. moderate: hard to explain innocently. weak: has innocent causes. info: context.
Strength = Literal["strong", "moderate", "weak", "info"]
# Only `passed` is a pass. not_run: the check could not be carried out. inconclusive: it ran and cannot tell. unavailable: a
# service, key or model this server does not have. not_applicable: this file has nothing for the check to look at.
CheckStatus = Literal["passed", "flagged", "inconclusive", "unavailable", "not_applicable", "not_run"]
# What a person reads: failed = a strong finding, suspicious = a weaker one, the rest is never shown as a pass.
Result = Literal["passed", "failed", "suspicious", "inconclusive", "not_available"]
Group = Literal["image", "pdf", "ai", "reading", "gst", "qr", "signature", "sums", "metadata", "duplicates"]
GROUPS: dict[str, str] = {
    "image": "Image manipulation", "pdf": "PDF structure", "ai": "AI-generated content", "reading": "Text and fields that were read",
    "gst": "GST number", "qr": "QR code and IRN", "signature": "Digital signature", "sums": "Sums, words and dates", "metadata": "File details",
    "duplicates": "Earlier uploads",
}
CheckId = Literal[
    "file", "pdf_history", "pdf_overlay", "pdf_annotations", "pdf_fonts", "pdf_layers", "pdf_signature", "pdf_signer", "pdf_embedded_data",
    "image_editor", "image_ink", "image_paper", "image_copy", "image_detector", "provenance", "reading",
    "arithmetic", "words", "dates", "gstin", "gst_register", "qr", "qr_signature", "duplicate",
]
CHECK_LABELS: dict[str, str] = {
    "file": "File type and fingerprint",
    "pdf_history": "Earlier versions inside the PDF",
    "pdf_overlay": "Covered or replaced text",
    "pdf_annotations": "Notes laid over the page",
    "pdf_fonts": "Fonts of the key values",
    "pdf_layers": "Hidden layers and text",
    "pdf_signature": "Digital signature",
    "pdf_signer": "Who signed it",
    "pdf_embedded_data": "Invoice data inside the PDF",
    "image_editor": "Traces of an image editor",
    "image_ink": "Print of the amounts",
    "image_paper": "Paper behind the amounts",
    "image_copy": "Copied digits",
    "image_detector": "AI model for edited areas",
    "provenance": "Label of an AI tool",
    "reading": "Main details read",
    "arithmetic": "Sums",
    "words": "Amount in words",
    "dates": "Dates",
    "gstin": "GSTIN format",
    "gst_register": "GST registration",
    "qr": "QR code and IRN",
    "qr_signature": "Government signature on the QR code",
    "duplicate": "Earlier uploads",
}


class About(NamedTuple):
    """What a person needs to weigh a check: its place in the report, what it looks at, and what it cannot do."""

    group: str
    looks_at: str
    reliability: str  # of a finding by this check: high = a direct trace, medium = usually right, low = has innocent causes
    limitation: str


ABOUT: dict[str, About] = {
    "file": About("metadata", "The first bytes of the file, against the ending of its name.", "low", "A renamed file is usually harmless."),
    "pdf_history": About("pdf", "Older versions that are still stored inside the PDF, compared with what it shows now.", "high",
                         "A file that was exported again keeps no older versions."),
    "pdf_overlay": About("pdf", "Values that lie under a filled shape or picture, with something else on top.", "high",
                         "A file that was flattened to one picture hides nothing any more."),
    "pdf_annotations": About("pdf", "Text notes placed over printed values.", "high", "Only notes that are still separate objects can be seen."),
    "pdf_fonts": About("pdf", "The font of each amount, date and number, against the rest of the page.", "medium", "An edit in the same font does not show."),
    "pdf_layers": About("pdf", "Layers that are switched off, and text that is drawn but cannot be seen.", "medium", "Some design programs keep unused layers."),
    "pdf_signature": About("signature", "Whether the signed part of the file is still the one that was signed.", "high", "It does not say who the signer really is."),
    "pdf_signer": About("signature", "Whether the signer's certificate leads up to an authority this server trusts.", "high",
                        "It needs the official root certificates, and does not ask whether a certificate was withdrawn."),
    "pdf_embedded_data": About("pdf", "The invoice data file inside the PDF, against the printed total.", "medium", "Few Indian invoices carry such data."),
    "image_editor": About("metadata", "The names of programs written in the file.", "medium", "These details are easy to remove, and cropping a photo leaves them too."),
    "image_ink": About("image", "The edges and ink of each amount, against the other amounts of the page.", "medium", "Shadows, stamps and small print can disturb it."),
    "image_paper": About("image", "The paper behind each amount, against the paper around it.", "medium", "It cannot be used on screenshots or in strong shadow."),
    "image_copy": About("image", "Whether two amounts are the same print, pixel for pixel.", "high", "It cannot be used on screenshots."),
    "image_detector": About("image", "The picture around the amounts, with a neural network trained on edited documents (DiffNet).", "medium",
                            "It can be wrong on stamps, handwriting and pictures sent through chat apps."),
    "provenance": About("ai", "Signed Content Credentials and the names of AI tools in the file.", "high",
                        "Most AI pictures lose this label when they are edited, converted or photographed. No label proves nothing."),
    "reading": About("reading", "Whether the total, the invoice number and the date could be read and confirmed.", "medium", "Only print in English is read."),
    "arithmetic": About("sums", "Whether subtotal, discount, delivery and tax give the total.", "medium", "A careful forger changes every amount."),
    "words": About("sums", "The amount in words, against the total in figures.", "medium", "Many invoices do not write the amount out."),
    "dates": About("sums", "Whether the invoice date has already come.", "medium", "A wrong date in the past does not show."),
    "gstin": About("gst", "The form and check character of the seller's GSTIN.", "medium", "A correct number may still belong to somebody else."),
    "gst_register": About("gst", "The GST register: is the number registered, and to whom?", "high", "It needs an account with an authorised GST provider."),
    "qr": About("qr", "What the QR code says, against what the page prints; the IRN is worked out again.", "high", "Many sellers do not have to print one."),
    "qr_signature": About("qr", "The Invoice Registration Portal's signature inside the QR code.", "high", "It needs the portal's public key file."),
    "duplicate": About("duplicates", "The fingerprint, seller and number, against your own earlier uploads.", "medium", "It only knows invoices that you checked before."),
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
    reliability: Literal["high", "medium", "low"] | None = None  # filled in by the report from ABOUT; None in older reports
    action: str | None = None  # what to do about it


class Check(_Model):
    id: CheckId
    label: str
    status: CheckStatus
    summary: str
    group: Group | None = None  # None in reports stored before it existed; `described` fills it in
    result: Result | None = None
    looks_at: str | None = None
    limitation: str | None = None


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
    legal_name: str | None = None  # as the register gives them; None when it was not asked
    trade_name: str | None = None
    registration_status: str | None = None
    registered_address: str | None = None


class QrFacts(_Model):
    kind: Literal["none", "e_invoice", "upi", "other", "unreadable"]
    signature: Literal["valid", "invalid", "not_verified", "not_applicable"]
    note: str
    fields: dict[str, str] = Field(default_factory=dict)


class Moment(_Model):
    """One line of the file's own history. Dates in a file can be set by anyone, so they are shown and never judged alone."""

    at: str | None  # ISO; None when the file gives the order but no time
    what: str
    source: str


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
    timeline: list[Moment] = Field(default_factory=list)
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


ACTIONS = {
    "strong": "Do not pay yet. Ask the seller for the original invoice, using a phone number or address you already had.",
    "moderate": "Compare this place with the seller's own copy before you pay.",
    "weak": "Look at this place yourself. It often has a harmless cause.",
    "info": "Nothing to do. This is for your information.",
}


def described(report: Authenticity) -> Authenticity:
    """The report with everything a reader needs beside each check and finding. Pure, and done on every read, so reports stored
    by an older version get it too."""
    strongest: dict[str, str] = {}
    for f in report.findings:
        if f.strength in ("strong", "moderate", "weak") and strongest.get(f.check) != "strong":
            strongest[f.check] = f.strength
    results = {"passed": "passed", "inconclusive": "inconclusive", "not_run": "inconclusive", "unavailable": "not_available", "not_applicable": "not_available"}
    checks = [c.model_copy(update={
        "label": CHECK_LABELS[c.id], "group": ABOUT[c.id].group, "looks_at": ABOUT[c.id].looks_at, "limitation": ABOUT[c.id].limitation,
        "result": ("failed" if strongest.get(c.id) == "strong" else "suspicious") if c.status == "flagged" else results[c.status],
    }) for c in report.checks]
    findings = [f.model_copy(update={"reliability": "low" if f.strength == "weak" else ABOUT[f.check].reliability, "action": ACTIONS[f.strength]})
                for f in report.findings]
    return report.model_copy(update={"checks": checks, "findings": findings})
