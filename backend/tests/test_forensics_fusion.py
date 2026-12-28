"""The rules that turn findings into a verdict, and the content checks that feed them."""

from datetime import date

import pytest

from app.business import Entry
from app.forensics import content, fusion
from app.forensics.content import Printed
from app.forensics.model import Finding, Outcome, flagged

EDITING = [Outcome(c, "passed", "") for c in fusion.EDITING["digital_pdf"]]
SUMS = Outcome("arithmetic", "passed", "The sums fit.")


def finding(check: str, strength: str) -> Outcome:
    return flagged(check, "", [Finding(check=check, strength=strength, title="t", detail="d")])


def verdict(*outcomes: Outcome, kind: str = "digital_pdf", read: bool = True, qr: bool = False) -> str:
    return fusion.decide(list(outcomes), kind, read, qr)[0]


def test_genuine_needs_editing_checks_main_fields_and_one_agreement():
    assert verdict(*EDITING, SUMS) == "likely_genuine"
    assert verdict(*EDITING, SUMS, read=False) == "unverified"
    assert verdict(*EDITING) == "unverified"
    assert verdict(*EDITING, qr=True) == "likely_genuine"
    assert verdict(SUMS) == "unverified"


@pytest.mark.parametrize("status", ["not_run", "not_applicable"])
@pytest.mark.parametrize("index", range(4))
def test_a_check_that_did_not_run_is_never_a_pass(index, status):
    outcomes = list(EDITING)
    outcomes[index] = Outcome(outcomes[index].check.id, status, "")
    assert verdict(*outcomes, SUMS) == "unverified"


def test_an_unknown_kind_of_file_is_never_genuine():
    assert verdict(*EDITING, SUMS, kind="unknown") == "unverified"


def test_strong_moderate_and_weak_findings():
    assert verdict(*EDITING, SUMS, finding("pdf_overlay", "strong")) == "potentially_forged"
    assert verdict(*EDITING, SUMS, finding("gstin", "moderate")) == "suspicious"
    assert verdict(*EDITING, SUMS, finding("gstin", "weak")) == "likely_genuine"
    assert verdict(*EDITING, SUMS, finding("gstin", "weak"), finding("file", "weak")) == "suspicious"
    assert verdict(*EDITING, SUMS, finding("duplicate", "info")) == "likely_genuine"


def test_several_moderate_findings_stay_suspicious_and_points_are_capped():
    many = [finding(c, "moderate") for c in ("gstin", "words", "dates", "pdf_fonts", "arithmetic")]
    assert verdict(*many) == "suspicious"
    assert fusion.risk_points([f for o in many for f in o.findings]) == 100
    assert fusion.risk_points([f for o in [finding("gstin", "weak")] * 9 for f in o.findings]) == 10


# --- sums, words, dates, earlier uploads

def values(sure: bool = True, **texts) -> dict:
    return {k: Printed(v, sure, {}) for k, v in texts.items()}


def test_sums():
    good = values(subtotal="10,000.00", tax="1,800.00", total="11,800.00")
    assert content.arithmetic(good, False).check.status == "passed"
    bad = content.arithmetic({**good, "total": Printed("91,800.00", True, {})}, False)
    assert (bad.findings[0].strength, bad.findings[0].before, bad.findings[0].after) == ("moderate", "11800.00", "91800.00")
    assert content.arithmetic(values(False, subtotal="10.00", tax="1.80", total="91.80"), False).findings[0].strength == "weak"
    assert content.arithmetic(values(subtotal="10,000.00", tax="18%: 1,800.00", total="11,800.00"), False).check.status == "passed"
    assert content.arithmetic(values(subtotal="10.00", tax="?", total="91.80"), False).check.status == "not_run"
    assert content.arithmetic(values(total="91.80"), False).check.status == "not_applicable"


@pytest.mark.parametrize("text,number", [
    ("Rupees Eleven Thousand Eight Hundred Only", 11800), ("Rs. four lakh twelve thousand five hundred and six only", 412506),
    ("two crore five lakh", 20500000), ("one hundred and five", 105), ("three million", 3000000),
    ("one item, two boxes", None), ("nothing here", None), ("one hundred. later: two hundred", None), ("hundred thousand", None),
])
def test_the_amount_in_words(text, number):
    assert content.amount_in_words(text) == number


def test_words_against_the_total():
    text = "Rupees Eleven Thousand Eight Hundred Only"
    assert content.in_words(values(total="11,800.00"), text).check.status == "passed"
    assert content.in_words(values(total="11,800.50"), text).check.status == "passed"
    assert content.in_words(values(total="91,800.00"), text).findings[0].before == "11800"


def test_dates():
    today = date(2025, 6, 1)
    assert content.dates(values(date="12/03/2025"), today).check.status == "passed"
    assert content.dates(values(date="12/03/2026"), today).check.status == "flagged"
    assert content.dates(values(date="soon"), today).check.status == "not_applicable"


def earlier(**changes) -> Entry:
    return Entry(**{"id": "b" * 32, "filename": "old.pdf", "created_at": "", "processing": "done", "number": "INV-2041",
                    "seller": "Sharma Traders", "total": "11800.00", "content_hash": "x", **changes})


def test_earlier_uploads():
    mine = values(invoice_number="INV 2041", total="11,800.00", vendor_name="Sharma Traders")
    run = lambda *others, v=mine, sha="y": content.duplicates(v, sha, "a" * 32, list(others))  # noqa: E731
    assert run().check.status == "passed"
    assert run(earlier(), sha="x").findings[0].title == "This file was uploaded before"
    assert [f.strength for f in run(earlier()).findings] == ["info"]
    assert run(earlier(total="1180.00")).findings[0].strength == "moderate"
    assert run(earlier(seller="Another Shop", total="5.00")).check.status == "passed"  # numbers repeat between sellers
    assert run(earlier(id="a" * 32), sha="x").check.status == "passed"  # itself
