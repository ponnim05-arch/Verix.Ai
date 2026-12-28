"""From findings to one of four verdicts, by rules a person can follow. No model and no hidden weights.

1. Any strong finding (a direct trace of a changed value)            -> Potentially forged
2. Else a moderate finding, or weak findings from two or more checks -> Suspicious
3. Else, only when the checks that look for editing really ran, the main fields were read and one independent check agrees
   (sums, words, embedded data, e-invoice QR code or signature)      -> Likely genuine
4. Else                                                              -> Unverified, a person should look

A check that could not run is never counted as passed. The points only order the list; they are not a probability.
"""

from app.forensics.model import CHECK_LABELS, Finding, Outcome, Verdict

POINTS = {"strong": 60, "moderate": 25, "weak": 10, "info": 0}
LABELS: dict[str, str] = {
    "likely_genuine": "Likely genuine", "suspicious": "Suspicious", "potentially_forged": "Potentially forged",
    "unverified": "Unverified: a person should look at it",
}
# What must have run, by kind of file, before "no trace of editing" means anything.
EDITING = {
    "digital_pdf": ("pdf_history", "pdf_overlay", "pdf_annotations", "pdf_fonts"),
    "scanned_pdf": ("image_ink",),
    "image": ("image_ink",),
}
AGREEING = ("arithmetic", "words", "pdf_embedded_data", "pdf_signature")


def risk_points(findings: list[Finding]) -> int:
    """Each check counts once, with its strongest finding, so ten covered values do not outweigh everything else."""
    best: dict[str, int] = {}
    for f in findings:
        best[f.check] = max(best.get(f.check, 0), POINTS[f.strength])
    return min(100, sum(best.values()))


def decide(outcomes: list[Outcome], kind: str, main_fields_read: bool, e_invoice_agrees: bool) -> tuple[Verdict, str, list[str]]:
    findings = [f for o in outcomes for f in o.findings]
    status = {o.check.id: o.check.status for o in outcomes}
    strong, moderate, weak = ([f for f in findings if f.strength == s] for s in ("strong", "moderate", "weak"))
    if strong:
        return "potentially_forged", "This invoice shows direct signs of having been changed.", _titles(strong + moderate)
    if moderate or len({f.check for f in weak}) >= 2:
        return "suspicious", "Something on this invoice does not fit. Check it with the seller before paying.", _titles(moderate + weak)
    missing = []
    needed = EDITING.get(kind, ())
    unproven = [c for c in needed if status.get(c) != "passed"]
    if not needed or unproven:
        what = ", ".join(CHECK_LABELS[c].lower() for c in unproven) or "the file"
        missing.append(f"The checks for editing could not all be carried out ({what}).")
    if not main_fields_read and status.get("pdf_embedded_data") != "passed":  # that check has compared the total itself
        missing.append("The total, or both the invoice number and the date, could not be read reliably.")
    agreeing = [c for c in AGREEING if status.get(c) == "passed"]
    if not agreeing and not e_invoice_agrees:
        missing.append("Nothing on the page confirms the total independently (no sums, amount in words, signature or e-invoice code to compare).")
    if missing:
        return "unverified", "No sign of tampering was found, but there is not enough to call it genuine.", _titles(weak) + missing
    reasons = ["No trace of editing was found in the file.", *(o.check.summary for o in outcomes if o.check.id in agreeing)]
    if e_invoice_agrees:
        reasons.append("The e-invoice QR code agrees with the page.")
    return "likely_genuine", "No sign of tampering was found and the invoice agrees with itself.", reasons + _titles(weak)


def _titles(findings: list[Finding]) -> list[str]:
    out: list[str] = []
    for f in findings:
        traced = f.check in ("pdf_history", "pdf_overlay", "pdf_annotations")
        change = "" if not (f.before and f.after) else f" ({f.before} → {f.after})" if traced else f" (expected {f.before}, page says {f.after})"
        line = f"{f.title}{change}."
        if line not in out:
            out.append(line)
    return out[:8]
