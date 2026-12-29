"""The QR code of an Indian e-invoice, the IRN, and UPI payment codes.

An e-invoice's QR code holds a token signed by the Invoice Registration Portal (IRP) with the seller's and buyer's GSTIN,
number, date, total and IRN. What it says is compared with what the page prints. The signature is checked only when the
IRP's public certificate is configured (VERIX_IRP_CERTS); otherwise the report says it was not verified. The IRN is the
SHA-256 of seller GSTIN + financial year + document type + document number, so it can be recomputed without the internet.

Many sellers do not have to issue e-invoices, so a missing code or IRN never counts against an invoice.
"""

import base64
import hashlib
import json
import re
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import numpy as np
from cryptography import x509
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa

from app.forensics.model import Finding, Outcome, QrFacts, flagged
from app.forensics.text import as_date, code
from app.money import parse_amount

_IRN = re.compile(r"(?<![0-9a-fA-F])[0-9a-fA-F]{64}(?![0-9a-fA-F])")
_KEYS = {
    "SellerGstin": "Seller GSTIN", "BuyerGstin": "Buyer GSTIN", "DocNo": "Invoice number", "DocTyp": "Type",
    "DocDt": "Date", "TotInvVal": "Total", "ItemCnt": "Items", "MainHsnCode": "Main HSN", "Irn": "IRN", "IrnDt": "IRN date",
}


def read_codes(images: list[np.ndarray]) -> tuple[list[tuple[str, tuple[int, int, int, int]]], bool]:
    """The text of every QR code on the first image that has one, with its box; and whether one was seen but not read."""
    import zxingcpp

    damaged = False
    for image in images:
        out = []
        for found in zxingcpp.read_barcodes(image, formats=zxingcpp.BarcodeFormat.QRCode, return_errors=True):
            if not found.valid or not found.text:
                damaged = True
                continue
            p = found.position
            xs, ys = [q.x for q in (p.top_left, p.top_right, p.bottom_left, p.bottom_right)], [q.y for q in (p.top_left, p.top_right, p.bottom_left, p.bottom_right)]
            out.append((found.text, (max(0, min(xs)), max(0, min(ys)), max(xs), max(ys))))
        if out:
            return out, False
    return [], damaged


def _unpad(part: str) -> bytes:
    return base64.urlsafe_b64decode(part + "=" * (-len(part) % 4))


def e_invoice(text: str) -> dict | None:
    """The fields of an e-invoice token, or None when the code is something else."""
    parts = text.strip().split(".")
    if len(parts) != 3:
        return None
    try:
        body = json.loads(_unpad(parts[1]))
        fields = json.loads(body["data"]) if isinstance(body.get("data"), str) else body.get("data") or body
        return fields if isinstance(fields, dict) and "SellerGstin" in fields and "DocNo" in fields else None
    except (ValueError, KeyError, TypeError, AttributeError):
        return None


def load_keys(folder_or_file: str | None) -> list[rsa.RSAPublicKey]:
    """The IRP's public certificates or keys (PEM or DER files). An unreadable one is an error at start, not a silent skip."""
    if not folder_or_file:
        return []
    path = Path(folder_or_file)
    keys = []
    for file in sorted(p for p in path.iterdir() if p.is_file()) if path.is_dir() else [path]:
        raw = file.read_bytes()
        pem = b"-----BEGIN" in raw
        try:
            if pem and b"PUBLIC KEY" in raw:
                key = serialization.load_pem_public_key(raw)
            else:
                key = (x509.load_pem_x509_certificate if pem else x509.load_der_x509_certificate)(raw).public_key()
        except ValueError as exc:
            raise ValueError(f"VERIX_IRP_CERTS: {file.name} is not a certificate or public key") from exc
        if not isinstance(key, rsa.RSAPublicKey):
            raise ValueError(f"{file.name} does not hold an RSA key")
        keys.append(key)
    return keys


def signed_by(text: str, keys: list[rsa.RSAPublicKey]) -> bool:
    head, body, signature = text.strip().split(".")
    try:
        if json.loads(_unpad(head)).get("alg") != "RS256":
            return False
        value = _unpad(signature)
    except (ValueError, AttributeError):
        return False
    for key in keys:
        try:
            key.verify(value, f"{head}.{body}".encode(), padding.PKCS1v15(), hashes.SHA256())
            return True
        except InvalidSignature:
            continue
    return False


def financial_year(day: date) -> str:
    start = day.year if day.month >= 4 else day.year - 1
    return f"{start}-{(start + 1) % 100:02d}"


def irn_for(gstin: str, day: date, kind: str, number: str) -> str:
    """The portal drops leading '0', '/' and '-' of the document number before hashing."""
    return hashlib.sha256(f"{gstin}{financial_year(day)}{kind}{number.lstrip('0/-')}".upper().encode()).hexdigest()


def _decimal(value) -> Decimal | None:
    try:
        return Decimal(str(value))
    except (InvalidOperation, TypeError):
        return None


def _against_page(fields: dict, printed: dict[str, str | None], where: dict) -> tuple[list[Finding], int]:
    """What the code says against what the page prints. A value the page read did not give is left out, not guessed."""
    findings, agreed = [], 0

    def differs(name: str, field: str, coded: str, page: str) -> None:
        findings.append(Finding(
            check="qr", strength="strong", field=field, title=f"The QR code and the page disagree on the {name}",
            detail=f"The e-invoice QR code says {coded}, the page says {page}.", before=coded, after=page, **where,
        ))

    if printed.get("gstin"):
        if code(printed["gstin"]) == code(fields.get("SellerGstin")):
            agreed += 1
        elif code(printed["gstin"]) != code(fields.get("BuyerGstin")):  # the page read may have picked the buyer's
            differs("seller's GSTIN", "gstin", str(fields.get("SellerGstin")), printed["gstin"])
    if printed.get("invoice_number") and fields.get("DocNo"):
        if code(printed["invoice_number"]) == code(str(fields["DocNo"])):
            agreed += 1
        else:
            differs("invoice number", "invoice_number", str(fields["DocNo"]), printed["invoice_number"])
    coded, page = as_date(str(fields.get("DocDt") or "")[:10]), as_date(printed.get("date"))
    if coded and page:
        if coded == page:
            agreed += 1
        else:
            differs("date", "date", coded.isoformat(), page.isoformat())
    value, total = _decimal(fields.get("TotInvVal")), parse_amount(printed.get("total") or "")
    if value is not None and total is not None:
        if abs(value - total) <= 1:
            agreed += 1
        else:
            differs("total", "total", str(value), str(total))
    return findings, agreed


def signature_check(facts: QrFacts) -> Outcome:
    """The portal's signature as a line of its own, so that "not verified" is never read as part of a pass."""
    if facts.kind != "e_invoice":
        return Outcome("qr_signature", "not_applicable", "There is no e-invoice QR code on the page.")
    if facts.signature == "valid":
        return Outcome("qr_signature", "passed", "The QR code was signed by the Invoice Registration Portal.")
    if facts.signature == "invalid":
        return flagged("qr_signature", "The QR code was not signed by the portal.", [Finding(
            check="qr_signature", strength="strong", title="The e-invoice QR code was not signed by the portal",
            detail="Its signature does not match any of the portal keys this server was given. A key newer than those would also fail.",
        )])
    return Outcome("qr_signature", "unavailable", "Verification unavailable: this server has no public key of the Invoice Registration Portal, so the signature was not verified.")


def check(
    found: list[tuple[str, tuple]], damaged: bool, printed: dict[str, str | None], page_text: str, keys: list, place,
) -> tuple[Outcome, QrFacts]:
    token = next(((t, f, box) for t, box in found if (f := e_invoice(t))), None)
    if token:
        text, fields, box = token
        where = place(box)
        shown = {label: str(fields[key])[:80] for key, label in _KEYS.items() if fields.get(key) not in (None, "")}
        findings, agreed = _against_page(fields, printed, where)
        day = as_date(str(fields.get("DocDt") or "")[:10])
        irn = str(fields.get("Irn") or "").lower()
        if irn and day:
            if irn_for(str(fields["SellerGstin"]), day, str(fields.get("DocTyp") or "INV"), str(fields["DocNo"])) != irn:
                findings.append(Finding(
                    check="qr", strength="moderate", title="The IRN does not belong to this invoice",
                    detail="Worked out again from the seller's GSTIN, year, type and number, the IRN comes out different from the one in the code.", **where,
                ))
            else:
                agreed += 1
        on_page = _IRN.findall(re.sub(r"\s+", " ", page_text))
        if irn and on_page and irn not in [i.lower() for i in on_page]:
            findings.append(Finding(check="qr", strength="weak", title="The printed IRN is not the one in the QR code",
                                    detail="The two 64-character codes differ. Reading errors in the printed one are possible.", **where))
        if keys:
            valid = signed_by(text, keys)
            signature, note = ("valid", "Signed by the Invoice Registration Portal.") if valid else (
                "invalid", "The signature does not match the configured portal certificates.")
        else:
            signature, note = "not_verified", "The portal's signature was not verified: this server has no portal certificate."
        facts = QrFacts(kind="e_invoice", signature=signature, note=note, fields=shown)
        if findings:
            return flagged("qr", "The e-invoice QR code does not fit the page.", findings), facts
        return Outcome("qr", "passed", f"The e-invoice QR code agrees with the page on {agreed} point(s). {note}"), facts
    upi = next(((parse_qs(urlsplit(t).query), box) for t, box in found if t.lower().startswith("upi:")), None)
    if upi:
        query, box = upi
        shown = {label: query[key][0][:80] for key, label in (("pa", "Pay to"), ("pn", "Name"), ("am", "Amount")) if query.get(key)}
        facts = QrFacts(kind="upi", signature="not_applicable", note="A payment code. Anyone can make one, so it proves nothing about the invoice.", fields=shown)
        value, total = _decimal(query.get("am", [None])[0]), parse_amount(printed.get("total") or "")
        if value and total is not None and abs(value - total) > 1:
            return flagged("qr", "The payment code asks for another amount than the page.", [Finding(
                check="qr", strength="moderate", field="total", title="The payment code asks for a different amount",
                detail=f"The UPI code asks for {value}, the page says {total}. A part payment would also look like this.", before=str(value), after=str(total), **place(box),
            )]), facts
        return Outcome("qr", "passed", "A UPI payment code was found; nothing in it contradicts the page."), facts
    if found:
        return Outcome("qr", "passed", "A QR code was found that is not an e-invoice code."), QrFacts(
            kind="other", signature="not_applicable", note="It holds no invoice data.", fields={"Content": found[0][0][:80]})
    if damaged:
        return Outcome("qr", "not_run", "A QR code was seen but it could not be read."), QrFacts(
            kind="unreadable", signature="not_applicable", note="Scan or export the page at a higher resolution to have it checked.")
    return Outcome("qr", "not_applicable", "No QR code was found. Many sellers do not have to print one."), QrFacts(
        kind="none", signature="not_applicable", note="No QR code was found. This does not count against the invoice.")
