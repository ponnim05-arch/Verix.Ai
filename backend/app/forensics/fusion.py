"""From findings to one of five results, by rules a person can follow. No model decides, there are no hidden weights, and failed
checks are never simply counted.

1. A strong finding: a direct trace of a changed value                    -> Edited / manipulation detected
   So are two DIFFERENT checks that each find the same place edited, or one of them together with a sum or an amount in words
   that no longer fits the total. (The AI model alone, or a wrong sum alone, is not enough.)
2. Else the file's own label, or its details, name an AI tool             -> Potentially AI-generated or reconstructed
3. Else a moderate finding, or weak findings from two or more checks      -> Suspicious / requires investigation
4. Else, only when the checks for editing really ran, the main fields were read and one independent check agrees
   (sums, words, embedded data, signature, e-invoice QR code)             -> Likely genuine
5. Else                                                                   -> Unverified / insufficient evidence

A photo or scan is harder to judge: rule 4 also needs the AI model to have looked and found nothing, or a verified signature of
the government's invoice portal. A check that could not run is never counted as passed. The points only order the history list.
"""

from app.forensics.model import CHECK_LABELS, Finding, Outcome, Verdict
from app.forensics.text import overlap

POINTS = {"strong": 60, "moderate": 25, "weak": 10, "info": 0}
LABELS: dict[str, str] = {
    "likely_genuine": "Likely genuine", "potentially_forged": "Edited / manipulation detected",
    "ai_generated": "Potentially AI-generated or reconstructed", "suspicious": "Suspicious / requires investigation",
    "unverified": "Unverified / insufficient evidence",
}
# What must have passed, by kind of file, before "no trace of editing" means anything.
EDITING = {
    "digital_pdf": ("pdf_history", "pdf_overlay", "pdf_annotations", "pdf_fonts", "pdf_layers"),
    "scanned_pdf": ("image_ink", "image_detector"),
    "image": ("image_ink", "image_detector"),
}
AGREEING = ("arithmetic", "words", "pdf_embedded_data", "pdf_signature")
# Checks that look at the place itself, each in its own way: two of them on one spot confirm each other.
ON_THE_SPOT = ("image_detector", "image_ink", "image_paper", "pdf_fonts", "pdf_layers")
# A value that no longer fits the total confirms an edit that was seen on the page.
NO_LONGER_FITS = ("arithmetic", "words", "pdf_embedded_data")


def risk_points(findings: list[Finding]) -> int:
    """Each check counts once, with its strongest finding, so ten covered values do not outweigh everything else."""
    best: dict[str, int] = {}
    for f in findings:
        best[f.check] = max(best.get(f.check, 0), POINTS[f.strength])
    return min(100, sum(best.values()))


def confirmed(findings: list[Finding]) -> list[Finding]:
    """The findings of different checks that confirm each other (rule 1), or none."""
    seen = [f for f in findings if f.check in ON_THE_SPOT and f.strength == "moderate"]
    for i, a in enumerate(seen):
        for b in seen[i + 1:]:
            if a.check != b.check and a.page == b.page and a.bbox and b.bbox and overlap(tuple(a.bbox), tuple(b.bbox)) > 0.2:
                return [a, b]
    misfit = next((f for f in findings if f.check in NO_LONGER_FITS and f.strength == "moderate"), None)
    located = next((f for f in seen if f.check in ("image_detector", "image_paper", "image_ink")), None)
    return [located, misfit] if located and misfit else []


def decide(outcomes: list[Outcome], kind: str, main_fields_read: bool, e_invoice_agrees: bool, portal_signed: bool = False) -> tuple[Verdict, str, list[str]]:
    findings = [f for o in outcomes for f in o.findings]
    status = {o.check.id: o.check.status for o in outcomes}
    label = [f for f in findings if f.check == "provenance" and (f.strength == "strong" or f.title.startswith("The picture's details"))]
    findings = [f for f in findings if f not in label]
    strong, moderate, weak = ([f for f in findings if f.strength == s] for s in ("strong", "moderate", "weak"))
    if strong:
        return "potentially_forged", "This invoice shows direct signs of having been changed.", _titles(strong + moderate + label)
    if pair := confirmed(findings):
        rest = [f for f in moderate if f not in pair]
        return "potentially_forged", "Two different checks agree that this invoice was changed.", _titles(pair + rest + label)
    if label:
        return "ai_generated", "The file itself says that an AI tool was used to make this picture.", _titles(label + moderate)
    if moderate or len({f.check for f in weak}) >= 2:
        return "suspicious", "Something on this invoice does not fit. Check it with the seller before you pay.", _titles(moderate + weak)
    missing = []
    needed = [c for c in EDITING.get(kind, ()) if not (portal_signed and e_invoice_agrees and c.startswith("image_"))]
    unproven = [c for c in needed if status.get(c) != "passed"]
    if kind not in EDITING or unproven:
        what = ", ".join(CHECK_LABELS[c][0].lower() + CHECK_LABELS[c][1:] if not CHECK_LABELS[c].startswith("AI") else CHECK_LABELS[c] for c in unproven) or "the file"
        missing.append(f"Not every check for editing could give an answer ({what}).")
        if kind in ("image", "scanned_pdf") and "image_detector" in unproven and status.get("image_detector") == "unavailable":
            missing.append("Edits in photos and scans are often invisible without the AI model, so VERIX does not call a photo genuine without it.")
    if not main_fields_read:  # an unread field is never a pass, whatever else agrees
        missing.append("The total, or both the invoice number and the date, could not be read reliably.")
    agreeing = [c for c in AGREEING if status.get(c) == "passed"]
    if not agreeing and not e_invoice_agrees:
        missing.append("Nothing on the page confirms the total independently (no sums, amount in words, signature or e-invoice code to compare).")
    if missing:
        return "unverified", "No sign of tampering was found, but there is not enough evidence to call it genuine.", _titles(weak) + missing
    reasons = ["No trace of editing was found in the file.", *(o.check.summary for o in outcomes if o.check.id in agreeing)]
    if e_invoice_agrees:
        reasons.append("The e-invoice QR code agrees with the page." + (" It was signed by the government's invoice portal." if portal_signed else ""))
    return "likely_genuine", "No sign of tampering was found and the invoice agrees with itself.", reasons + _titles(weak)


def _titles(findings: list[Finding]) -> list[str]:
    out: list[str] = []
    for f in findings:
        traced = f.check in ("pdf_history", "pdf_overlay", "pdf_annotations")
        change = "" if not (f.before and f.after) else f" ({f.before} → {f.after})" if traced else f" (expected {f.before}, page says {f.after})"
        if not change and f.after and f.check in ("image_detector", "image_ink", "image_paper", "gstin"):
            change = f" ({f.after})"
        line = f"{f.title}{change}."
        if line not in out:
            out.append(line)
    return out[:8]
