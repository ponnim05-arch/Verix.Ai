"""The seller's GSTIN: its form and check character (always), and an official register lookup (only when one is set up).

There is no free official lookup for programs, and VERIX does not get round the GST portal's captcha. A licensed provider can
be connected by writing one class with a `lookup` method and passing it to `run.Settings`; until then every report says that
the register was not asked.
"""

import re
from typing import Literal, Protocol

from app.forensics.model import Finding, GstinFacts, Outcome, flagged
from app.rules import _GSTIN, check_gstin

STATES = {
    "01": "Jammu and Kashmir", "02": "Himachal Pradesh", "03": "Punjab", "04": "Chandigarh", "05": "Uttarakhand", "06": "Haryana",
    "07": "Delhi", "08": "Rajasthan", "09": "Uttar Pradesh", "10": "Bihar", "11": "Sikkim", "12": "Arunachal Pradesh", "13": "Nagaland",
    "14": "Manipur", "15": "Mizoram", "16": "Tripura", "17": "Meghalaya", "18": "Assam", "19": "West Bengal", "20": "Jharkhand",
    "21": "Odisha", "22": "Chhattisgarh", "23": "Madhya Pradesh", "24": "Gujarat", "25": "Daman and Diu", "26": "Dadra and Nagar Haveli and Daman and Diu",
    "27": "Maharashtra", "28": "Andhra Pradesh (before 2014)", "29": "Karnataka", "30": "Goa", "31": "Lakshadweep", "32": "Kerala", "33": "Tamil Nadu",
    "34": "Puducherry", "35": "Andaman and Nicobar Islands", "36": "Telangana", "37": "Andhra Pradesh", "38": "Ladakh",
    "97": "Other territory", "99": "Centre jurisdiction",
}
# 15 characters with a letter among the ten in the middle (the PAN): meant to be a GSTIN, whether or not it is a valid one.
_LOOKS_INDIAN = re.compile(r"(?=.{2,11}[A-Z])[0-9A-Z]{2}(?=[0-9A-Z]*[A-Z]{3})[0-9A-Z]{13}")
UNAVAILABLE = "External verification unavailable: no GSTIN register is connected to this server."


class Registry(Protocol):
    name: str

    def lookup(self, gstin: str) -> Literal["found", "not_found"]:
        """Ask the register. Raise any exception when it does not answer; that is reported as unavailable, never as a pass."""


def check(text: str | None, sure: bool, registry: Registry | None = None) -> tuple[Outcome, GstinFacts]:
    """`sure`: the number was read reliably (a PDF's own text, or a confident reading), so a wrong check character is the invoice's."""
    number = "".join((text or "").split()).upper()
    if not number:
        return Outcome("gstin", "not_applicable", "No GSTIN was read on the page."), GstinFacts(
            number=None, valid_format=None, registry="not_checked", registry_note="There is no GSTIN to look up.")
    if not _LOOKS_INDIAN.fullmatch(number):  # another country's tax number, or a label that was read as the value
        return Outcome("gstin", "not_applicable", "The tax number that was read is not an Indian GSTIN."), GstinFacts(
            number=None, valid_format=None, registry="not_checked", registry_note="No Indian GSTIN was read.")
    state = STATES.get(number[:2])
    if not check_gstin(number).passed or state is None:
        reason = "its check character is wrong" if _GSTIN.fullmatch(number) and state else "it does not have the form of a GSTIN"
        facts = GstinFacts(number=number[:20], valid_format=False, state=state, registry="not_checked", registry_note="An invalid number is not looked up.")
        return flagged("gstin", f"The GSTIN is not valid: {reason}.", [Finding(
            check="gstin", strength="moderate" if sure else "weak", field="gstin", title="The GSTIN is not a valid number",
            detail=f"“{number[:20]}”: {reason}." + ("" if sure else " The print is hard to read, so this may be a reading error."), after=number[:20],
        )]), facts
    if registry is None:
        return Outcome("gstin", "passed", f"{number} has a valid form and check character ({state}). {UNAVAILABLE}"), GstinFacts(
            number=number, valid_format=True, state=state, registry="unavailable", registry_note=UNAVAILABLE)
    try:
        answer = registry.lookup(number)
    except Exception:
        note = f"External verification unavailable: {registry.name} did not answer."
        return Outcome("gstin", "passed", f"{number} has a valid form and check character ({state}). {note}"), GstinFacts(
            number=number, valid_format=True, state=state, registry="unavailable", registry_note=note)
    facts = GstinFacts(number=number, valid_format=True, state=state, registry=answer, registry_note=f"Answer of {registry.name}.")
    if answer == "found":
        return Outcome("gstin", "passed", f"{number} is registered ({registry.name})."), facts
    return flagged("gstin", f"{number} is not in the register.", [Finding(
        check="gstin", strength="strong" if sure else "moderate", field="gstin", title="The GSTIN is not registered",
        detail=f"{registry.name} does not know {number}.", after=number,
    )]), facts
