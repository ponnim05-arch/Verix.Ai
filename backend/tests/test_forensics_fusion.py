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


@pytest.mark.parametrize("status", ["not_run", "not_applicable", "inconclusive", "unavailable"])
@pytest.mark.parametrize("index", range(5))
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


# --- the cases of the specification

PHOTO = [Outcome(c, "passed", "") for c in fusion.EDITING["image"]]


def spot(check: str, strength: str = "moderate") -> Outcome:
    return flagged(check, "", [Finding(check=check, strength=strength, title="t", detail="d", page=1, bbox=[10, 10, 90, 30])])


def test_a_failed_gstin_alone_is_a_reason_to_look_not_a_forgery():
    assert verdict(*EDITING, SUMS, finding("gstin", "moderate")) == "suspicious"


def test_replaced_amounts_confirmed_by_two_kinds_of_evidence_are_edited():
    assert verdict(spot("image_detector"), spot("image_paper"), kind="image") == "potentially_forged"
    assert verdict(spot("image_detector"), finding("arithmetic", "moderate"), kind="image") == "potentially_forged"
    assert verdict(finding("words", "moderate"), finding("arithmetic", "moderate")) == "suspicious"  # nothing was seen on the page
    assert verdict(spot("image_detector", "weak"), spot("image_paper", "weak"), kind="image") == "suspicious"


def test_a_scan_that_cannot_be_judged_is_unverified():
    blurred = [Outcome("image_ink", "not_applicable", ""), Outcome("image_detector", "passed", "")]
    assert verdict(*blurred, SUMS, kind="image") == "unverified"


def test_a_photo_is_only_genuine_when_the_ai_model_looked_or_the_portal_signed():
    no_model = [PHOTO[0], Outcome("image_detector", "unavailable", "")]
    assert verdict(*PHOTO, SUMS, kind="image") == "likely_genuine"
    assert verdict(*no_model, SUMS, kind="image") == "unverified"
    assert fusion.decide(no_model, "image", True, True, portal_signed=True)[0] == "likely_genuine"
    assert fusion.decide(no_model, "image", True, False, portal_signed=True)[0] == "unverified"


def test_a_label_of_an_ai_tool_gives_its_own_result():
    label = flagged("provenance", "", [Finding(check="provenance", strength="strong", title="An AI tool made this picture", detail="d")])
    unsigned = flagged("provenance", "", [Finding(check="provenance", strength="moderate", title="The picture's details name an AI tool", detail="d")])
    passed_on = flagged("provenance", "", [Finding(check="provenance", strength="moderate", title="The PDF was saved by an AI tool", detail="d")])
    assert verdict(*PHOTO, SUMS, label, kind="image") == "ai_generated" == verdict(*PHOTO, SUMS, unsigned, kind="image")
    assert verdict(*EDITING, SUMS, passed_on) == "suspicious"
    assert verdict(*PHOTO, label, spot("image_copy", "strong"), kind="image") == "potentially_forged"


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
    unread = run(earlier(total=None))  # a total that was not confirmed: the match is told, and nothing is accused
    assert [f.strength for f in unread.findings] == ["info"] and "could not be compared" in unread.check.summary
    assert run(earlier(total=None), earlier(total="1180.00")).findings[0].strength == "moderate"
    assert run(earlier(seller="Another Shop", total="5.00")).check.status == "passed"  # numbers repeat between sellers
    assert run(earlier(id="a" * 32), sha="x").check.status == "passed"  # itself


@pytest.mark.parametrize("amounts, inclusive, status", [
    ({"subtotal": "17.75", "tax": "1.07", "total": "18.80"}, False, "passed"),  # rounded to five cents
    ({"subtotal": "17.75", "tax": "1.07", "total": "18.90"}, False, "flagged"),
    ({"subtotal": "45.00", "total": "47.70"}, False, "inconclusive"),  # exactly 6 % more: the tax was not read
    ({"subtotal": "45.00", "total": "49.70"}, False, "flagged"),
    ({"subtotal": "13.00", "tax": "13.00", "total": "13.80"}, False, "inconclusive"),  # the "tax" is the subtotal again
    ({"subtotal": "100.00", "tax": "18.00", "total": "118.00"}, True, "passed"),  # "incl." printed next to the items
    ({"subtotal": "100.00", "tax": "18.00", "total": "181.00"}, True, "flagged"),
])
def test_a_sum_is_only_called_wrong_when_its_parts_were_really_read(amounts, inclusive, status):
    assert content.arithmetic(values(**amounts), inclusive).check.status == status


def test_a_year_far_ahead_is_a_hint_and_not_a_finding_to_stop_a_payment():
    today = date(2026, 12, 29)
    assert [content.dates(values(date=d), today).findings[0].strength for d in ("2027-02-01", "2078-03-10")] == ["moderate", "weak"]
