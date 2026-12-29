"""The seller's GSTIN: its form and check character (always), and the GST register (only when a provider is connected).

There is no free official lookup for programs, and VERIX does not get round the GST portal's captcha. An authorised provider is
connected by three settings (VERIX_GST_API_URL, VERIX_GST_API_KEY, VERIX_GST_API_HEADER); until then every report says that the
register was not asked. An answer VERIX does not understand is reported as unavailable, never as "not registered".
"""

import json
import os
import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Literal, Protocol
from urllib.parse import quote, urlsplit

import httpx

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
UNAVAILABLE = "Verification unavailable: no GST register is connected to this server, so the registration was not checked."


@dataclass(frozen=True)
class Registration:
    """What the register says about a number."""

    legal_name: str | None = None
    trade_name: str | None = None
    status: str | None = None
    address: str | None = None


class Registry(Protocol):
    name: str

    def lookup(self, gstin: str) -> Literal["found", "not_found"] | Registration:
        """Ask the register. Raise any exception when it does not answer; that is reported as unavailable, never as a pass."""


class HttpRegistry:
    """An authorised GST provider that answers one web address per number with JSON. The names of the answer's fields are those of
    the GST network's own taxpayer answer (lgnm, tradeNam, sts, pradr), which providers usually pass on."""

    def __init__(self, url: str, key: str, header: str = "Authorization", not_found: str | None = None, name: str | None = None, client: httpx.Client | None = None):
        parts = urlsplit(url)
        if parts.scheme != "https" or "{gstin}" not in url:
            raise ValueError("VERIX_GST_API_URL must start with https:// and contain {gstin}")
        self.name = name or parts.hostname or "the GST provider"
        self._url, self._headers, self._not_found = url, {header: key, "Accept": "application/json"}, not_found
        self._client = client or httpx.Client(timeout=10, follow_redirects=False)

    def lookup(self, gstin: str) -> Literal["found", "not_found"] | Registration:
        answer = self._client.get(self._url.replace("{gstin}", quote(gstin)), headers=self._headers)
        if self._not_found and self._not_found.lower() in answer.text[:20_000].lower():
            return "not_found"  # only the provider's own words count: a wrong address must not accuse a seller
        answer.raise_for_status()
        found = _fields(json.loads(answer.text))
        if not found.get("lgnm") and not found.get("tradeNam"):
            raise ValueError("the answer holds no registration")
        return Registration(found.get("lgnm"), found.get("tradeNam"), found.get("sts"), found.get("address"))


def _fields(node: object, depth: int = 0) -> dict[str, str]:
    """lgnm, tradeNam, sts and the address, wherever the provider has wrapped them."""
    out: dict[str, str] = {}
    if depth > 6 or not isinstance(node, (dict, list)):
        return out
    for key, value in node.items() if isinstance(node, dict) else enumerate(node):
        if key in ("lgnm", "tradeNam", "sts") and isinstance(value, str) and value.strip():
            out.setdefault(key, value.strip()[:200])
        elif key == "pradr" and isinstance(value, dict):
            place = value.get("adr") or value.get("addr")
            if isinstance(place, dict):
                place = ", ".join(str(place[k]) for k in ("bno", "bnm", "flno", "st", "loc", "dst", "stcd", "pncd") if place.get(k))
            if place:
                out.setdefault("address", str(place)[:300])
        for name, text in _fields(value, depth + 1).items():
            out.setdefault(name, text)
    return out


def registry_from_env(env: Mapping[str, str] = os.environ) -> HttpRegistry | None:
    url, key = env.get("VERIX_GST_API_URL"), env.get("VERIX_GST_API_KEY")
    if not url or not key:
        return None
    return HttpRegistry(url, key, env.get("VERIX_GST_API_HEADER") or "Authorization", env.get("VERIX_GST_API_NOT_FOUND") or None)


# Letters and digits that Tesseract takes for each other: one of them in a number with a wrong check character may be the reading.
_LOOKALIKE = {"0": "ODQ", "O": "0", "D": "0", "Q": "0", "1": "IL", "I": "1", "L": "1", "2": "Z", "Z": "2", "5": "S", "S": "5", "8": "B", "B": "8", "6": "G", "G": "6", "4": "A", "A": "4", "7": "T", "T": "7"}


def could_be_misread(number: str) -> bool:
    """Changing one or two look-alike characters gives a number with a right check character."""
    if len(number) != 15:
        return True  # a character was lost or added: that is a reading problem
    spots = [(i, c) for i, own in enumerate(number) for c in _LOOKALIKE.get(own, "")]
    tries = [((i, c),) for i, c in spots] + [((i, c), (j, d)) for n, (i, c) in enumerate(spots) for j, d in spots[n + 1:] if i != j]
    for swaps in tries:
        text = list(number)
        for i, c in swaps:
            text[i] = c
        if text[13] == "Z" and "".join(text[:2]) in STATES and check_gstin("".join(text)).passed:
            return True
    return False


def check(text: str | None, sure: bool, registry: Registry | None = None, seller: str | None = None, exact: bool = False) -> tuple[list[Outcome], GstinFacts]:
    """The form of the number, and what the register says. `sure`: it was read reliably. `exact`: it comes from the PDF's own text, so
    it cannot be a misreading. `seller`: the printed seller's name, when it was read reliably."""
    number = "".join((text or "").split()).upper()
    if not number or not _LOOKS_INDIAN.fullmatch(number):  # another country's tax number, or a label that was read as the value
        why, note = ("No GSTIN was read on the page.", "There is no GSTIN to look up.") if not number else (
            "The tax number that was read is not an Indian GSTIN.", "No Indian GSTIN was read.")
        return [Outcome("gstin", "not_applicable", why), Outcome("gst_register", "not_applicable", note)], GstinFacts(
            number=None, valid_format=None, registry="not_checked", registry_note=note)
    state = STATES.get(number[:2])
    if not check_gstin(number).passed or state is None:
        reason = "its check character is wrong" if _GSTIN.fullmatch(number) and state else "it does not have the form of a GSTIN"
        note = "An invalid number is not looked up."
        facts = GstinFacts(number=number[:20], valid_format=False, state=state, registry="not_checked", registry_note=note)
        register = Outcome("gst_register", "not_applicable", note)
        if not exact and could_be_misread(number):  # B for 8, O for 0: the picture was misread as easily as the number is wrong
            return [Outcome("gstin", "inconclusive", f"“{number[:20]}” is not a valid number as it was read, but one or two characters are easy to misread. Compare it with the invoice."), register], facts
        return [flagged("gstin", f"The GSTIN is not valid: {reason}.", [Finding(
            check="gstin", strength="moderate" if sure else "weak", field="gstin", title="The GSTIN is not a valid number",
            detail=f"“{number[:20]}”: {reason}." + ("" if sure else " The print is hard to read, so this may be a reading error."), after=number[:20],
        )]), register], facts
    form = Outcome("gstin", "passed", f"{number} has a valid form and check character ({state}). This does not show that it is registered.")

    def unavailable(note: str) -> tuple[list[Outcome], GstinFacts]:
        return [form, Outcome("gst_register", "unavailable", note)], GstinFacts(
            number=number, valid_format=True, state=state, registry="unavailable", registry_note=note)

    if registry is None:
        return unavailable(UNAVAILABLE)
    try:
        answer = registry.lookup(number)
    except Exception:
        return unavailable(f"Verification unavailable: {registry.name} did not give a usable answer.")
    if answer == "not_found":
        facts = GstinFacts(number=number, valid_format=True, state=state, registry="not_found", registry_note=f"Answer of {registry.name}.")
        return [form, flagged("gst_register", f"{number} is not in the register.", [Finding(
            check="gst_register", strength="moderate", field="gstin", title="The GSTIN is not registered",
            detail=f"{registry.name} does not know {number}. A number that was given out very recently can be missing too.", after=number,
        )])], facts
    entry = answer if isinstance(answer, Registration) else Registration()
    facts = GstinFacts(number=number, valid_format=True, state=state, registry="found", registry_note=f"Answer of {registry.name}.",
                       legal_name=entry.legal_name, trade_name=entry.trade_name, registration_status=entry.status, registered_address=entry.address)
    findings = []
    if entry.status and entry.status.strip().lower() not in ("active", "act"):
        findings.append(Finding(check="gst_register", strength="moderate", field="gstin", title="The GST registration is not active",
                                detail=f"{registry.name} gives its status as “{entry.status}”.", after=number))
    names = [n for n in (entry.legal_name, entry.trade_name) if n]
    if seller and names and not any(same_business(seller, n) for n in names):
        findings.append(Finding(
            check="gst_register", strength="moderate", field="vendor_name", title="The GSTIN belongs to another name",
            detail=f"The register gives {number} to “{names[0]}”; the invoice is from “{seller}”. A shop name that differs from the legal name is possible.",
            before=names[0], after=seller,
        ))
    if findings:
        return [form, flagged("gst_register", "The register does not fit the invoice.", findings)], facts
    who = f" to {names[0]}" if names else ""
    compared = " The seller's name could not be compared." if names and not seller else ""
    return [form, Outcome("gst_register", "passed", f"{number} is registered{who} ({registry.name}).{compared}")], facts


_COMMON = frozenset({"pvt", "private", "ltd", "limited", "llp", "and", "co", "company", "the", "m", "s", "ms", "sri", "shri", "shree", "india"})


def same_business(a: str, b: str) -> bool:
    """The names share a word that means something, or one is the other without spaces."""
    parts = [[w for w in re.findall(r"[a-z0-9]+", n.lower()) if w not in _COMMON] for n in (a, b)]
    return bool(set(parts[0]) & set(parts[1])) or "".join(parts[0]) == "".join(parts[1]) or not parts[0] or not parts[1]
