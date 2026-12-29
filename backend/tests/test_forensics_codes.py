"""IRN, e-invoice QR codes, UPI codes and the GSTIN with its register slot."""

from datetime import date

import httpx
import pytest
from cryptography.hazmat.primitives import serialization

from app.forensics import codes, gstin
from forensic_files import GSTIN, certificate, qr_token

PRINTED = {"gstin": GSTIN, "invoice_number": "INV-2041", "date": "12/03/2025", "total": "11,800.00"}


@pytest.fixture(scope="module")
def portal():
    return certificate("Test portal")


def check(text: str | None, keys=(), printed=PRINTED, page_text: str = ""):
    found = [(text, (10, 10, 90, 90))] if text else []
    return codes.check(found, False, printed, page_text, list(keys), lambda box: {"page": 1, "bbox": list(box)})


def test_the_irn_matches_the_published_example():
    """The worked example of the e-invoice handshake document: 01AAAAB1234C1Z0, 2019-20, INV, AB1234."""
    assert codes.irn_for("01AAAAB1234C1Z0", date(2019, 5, 1), "INV", "AB1234") == (
        "35054cc24d97033afc24f49ec4444dbab81f542c555f9d30359dc75794e06bbe")


@pytest.mark.parametrize("day,year", [(date(2025, 3, 31), "2024-25"), (date(2025, 4, 1), "2025-26"), (date(1999, 5, 1), "1999-00")])
def test_the_financial_year_starts_in_april(day, year):
    assert codes.financial_year(day) == year


def test_a_code_that_agrees_passes_but_is_not_called_verified_without_a_certificate(portal):
    outcome, facts = check(qr_token(portal[0]))
    assert outcome.check.status == "passed" and facts.kind == "e_invoice" and facts.signature == "not_verified"
    assert codes.signature_check(facts).check.status == "unavailable"


def test_the_portal_signature_is_verified_when_a_certificate_is_configured(portal, tmp_path):
    folder = tmp_path / "irp"
    folder.mkdir()
    (folder / "irp.pem").write_bytes(portal[1].public_bytes(serialization.Encoding.PEM))
    keys = codes.load_keys(str(folder))
    assert check(qr_token(portal[0]), keys)[1].signature == "valid"
    assert codes.signature_check(check(qr_token(portal[0]), keys)[1]).check.status == "passed"
    _, facts = check(qr_token(certificate("Somebody else")[0]), keys)
    assert facts.signature == "invalid" and codes.signature_check(facts).findings[0].strength == "strong"


def test_a_broken_certificate_file_stops_the_start(tmp_path):
    (tmp_path / "irp.pem").write_text("nonsense")
    with pytest.raises(ValueError, match="irp.pem"):
        codes.load_keys(str(tmp_path / "irp.pem"))


@pytest.mark.parametrize("printed,field", [
    ({"total": "91,800.00"}, "total"), ({"invoice_number": "INV-2047"}, "invoice_number"), ({"date": "12/05/2025"}, "date"),
])
def test_a_page_that_disagrees_with_its_code_is_strong_evidence(portal, printed, field):
    outcome, _ = check(qr_token(portal[0]), printed={**PRINTED, **printed})
    assert [(f.field, f.strength) for f in outcome.findings] == [(field, "strong")]


def test_a_value_that_was_not_read_is_not_a_difference(portal):
    assert check(qr_token(portal[0]), printed={**PRINTED, "total": None, "date": None})[0].check.status == "passed"


def test_an_irn_of_another_invoice_is_found(portal):
    assert "IRN" in check(qr_token(portal[0], Irn="ab" * 32))[0].findings[0].title


def test_no_code_never_counts_against_an_invoice():
    outcome, facts = check(None)
    assert outcome.check.status == "not_applicable" and not outcome.findings and facts.kind == "none"


@pytest.mark.parametrize("amount,status", [("11800.00", "passed"), ("500.00", "flagged")])
def test_a_upi_code_is_compared_with_the_total(amount, status):
    outcome, facts = check(f"upi://pay?pa=shop@bank&pn=Sharma&am={amount}")
    assert outcome.check.status == status and facts.kind == "upi"


@pytest.mark.parametrize("text", ["a.b.c", "https://example.com", "x" * 500, "..", "e30.e30.e30"])
def test_other_codes_are_harmless(text):
    assert check(text)[0].check.status == "passed"


# --- GSTIN

class Register:
    name = "Test register"

    def __init__(self, answer):
        self.answer = answer

    def lookup(self, number):
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer


def test_without_a_register_the_report_says_so():
    (form, register), facts = gstin.check(GSTIN, True)
    assert form.check.status == "passed" and register.check.status == "unavailable"
    assert facts.registry == "unavailable" and "Verification unavailable" in register.check.summary
    assert facts.valid_format and facts.state == "Maharashtra"


def test_a_register_that_does_not_answer_is_not_a_confirmation():
    assert gstin.check(GSTIN, True, Register(TimeoutError()))[1].registry == "unavailable"


@pytest.mark.parametrize("answer,status", [("found", "passed"), ("not_found", "flagged")])
def test_the_answer_of_a_register_is_used(answer, status):
    (_, register), facts = gstin.check(GSTIN, True, Register(answer))
    assert register.check.status == status and facts.registry == answer


@pytest.mark.parametrize("text", ["CIN", "000800589824", "GUOSGASEE7EE", "DE123456789", "", None])
def test_a_number_that_is_no_indian_gstin_is_not_an_invalid_one(text):
    outcomes, facts = gstin.check(text, True)
    assert {o.check.status for o in outcomes} == {"not_applicable"} and not any(o.findings for o in outcomes) and facts.valid_format is None


@pytest.mark.parametrize("sure,strength", [(True, "moderate"), (False, "weak")])
def test_a_wrong_check_character(sure, strength):
    wrong = GSTIN[:-1] + ("A" if GSTIN[-1] != "A" else "B")
    assert gstin.check(wrong, sure, exact=True)[0][0].findings[0].strength == strength


def test_a_number_that_one_look_alike_would_repair_is_inconclusive_on_a_picture_only():
    at = next(i for i, c in enumerate(GSTIN) if c in "058126")
    misread = GSTIN[:at] + {"0": "O", "5": "S", "8": "B", "1": "I", "2": "Z", "6": "G"}[GSTIN[at]] + GSTIN[at + 1:]
    form = gstin.check(misread, True)[0][0]
    assert form.check.status == "inconclusive" and not form.findings
    assert gstin.check(misread, True, exact=True)[0][0].check.status == "flagged"  # the PDF's own text cannot be misread


def test_the_register_names_somebody_else():
    register = Register(gstin.Registration("Kaveri Foods Private Limited", "Kaveri", "Active", "Erode"))
    (_, outcome), facts = gstin.check(GSTIN, True, register, seller="Sharma Traders")
    assert [(f.strength, f.before, f.after) for f in outcome.findings] == [("moderate", "Kaveri Foods Private Limited", "Sharma Traders")]
    assert facts.legal_name == "Kaveri Foods Private Limited" and facts.registration_status == "Active"
    assert gstin.check(GSTIN, True, register, seller="KAVERI FOODS PVT LTD")[0][1].check.status == "passed"


def test_a_cancelled_registration_is_flagged():
    (_, outcome), _ = gstin.check(GSTIN, True, Register(gstin.Registration("Sharma Traders", status="Cancelled suo-moto")), seller="Sharma Traders")
    assert "not active" in outcome.findings[0].title


# --- a provider of the register over the internet

URL = "https://gst.example/taxpayer/{gstin}"


def provider(reply, **settings):
    seen = []

    def handler(request):
        seen.append(request)
        return reply

    return gstin.HttpRegistry(URL, "secret-key", header="x-api-key", client=httpx.Client(transport=httpx.MockTransport(handler)), **settings), seen


def test_a_provider_is_asked_with_its_key_and_the_answer_is_read_wherever_it_is_wrapped():
    body = {"success": True, "data": {"lgnm": "SHARMA TRADERS", "tradeNam": "Sharma", "sts": "Active", "pradr": {"addr": {"bno": "14", "st": "Mount Road", "pncd": "600032"}}}}
    register, seen = provider(httpx.Response(200, json=body))
    answer = register.lookup(GSTIN)
    assert (answer.legal_name, answer.status, answer.address) == ("SHARMA TRADERS", "Active", "14, Mount Road, 600032")
    assert str(seen[0].url) == f"https://gst.example/taxpayer/{GSTIN}" and seen[0].headers["x-api-key"] == "secret-key"


@pytest.mark.parametrize("reply", [
    httpx.Response(404, text="no such page"), httpx.Response(401, json={"error": "bad key"}), httpx.Response(200, json={"message": "limit reached"}),
    httpx.Response(200, text="<html>"), httpx.Response(302, headers={"location": "https://elsewhere.example"}),
])
def test_an_answer_that_is_not_understood_never_accuses_the_seller(reply):
    (form, register), facts = gstin.check(GSTIN, True, provider(reply)[0])
    assert form.check.status == "passed" and register.check.status == "unavailable" and facts.registry == "unavailable"
    assert "secret-key" not in register.check.summary


def test_not_registered_only_in_the_providers_own_words():
    reply = httpx.Response(200, json={"error": "GSTIN not found"})
    (_, register), _ = gstin.check(GSTIN, True, provider(reply, not_found="gstin not found")[0])
    assert register.findings[0].title == "The GSTIN is not registered"


@pytest.mark.parametrize("url", ["http://gst.example/{gstin}", "https://gst.example/"])
def test_a_provider_address_must_be_secure_and_name_the_number(url):
    with pytest.raises(ValueError):
        gstin.HttpRegistry(url, "k")


def test_no_provider_without_both_settings():
    assert gstin.registry_from_env({"VERIX_GST_API_URL": URL}) is None
    assert gstin.registry_from_env({"VERIX_GST_API_URL": URL, "VERIX_GST_API_KEY": "k"}).name == "gst.example"
