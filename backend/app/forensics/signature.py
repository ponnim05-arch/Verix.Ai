"""The digital signature of a signed PDF: does it still fit the file?

Three things are checked by arithmetic: the signed part of the file still has the signed fingerprint, the signature was made
with the key of the certificate it carries, and nothing was added after signing. Whether that certificate belongs to who
it says (the chain up to a licensed authority) is NOT checked, and the summary says so.
"""

import hashlib
import re

from asn1crypto import cms, x509 as asn1_x509
from cryptography import x509
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec, padding, rsa

from app.forensics.model import Finding, Outcome, flagged

_RANGE = re.compile(rb"/ByteRange\s*\[\s*(\d+)\s+(\d+)\s+(\d+)\s+(\d+)\s*\]")
_HASHES = {"sha1": hashes.SHA1, "sha256": hashes.SHA256, "sha384": hashes.SHA384, "sha512": hashes.SHA512}
TRUST_NOTE = "Whether the certificate really belongs to that name was not checked."


class _Unreadable(Exception):
    pass


def _parts(data: bytes, match: re.Match) -> tuple[bytes, bytes, int]:
    """(the signed bytes, the signature, where the signed part ends)."""
    a, b, c, d = (int(v) for v in match.groups())
    if a != 0 or not 0 < b < c or c + d > len(data) or d < 0:
        raise _Unreadable("the signed range does not fit the file")
    blob = re.sub(rb"[<>\s]", b"", data[b:c])
    try:
        return data[a:a + b] + data[c:c + d], bytes.fromhex(blob.decode("ascii")), c + d
    except ValueError as exc:
        raise _Unreadable("the signature is not readable") from exc


def _verify(signed: bytes, blob: bytes) -> tuple[bool, str]:
    """(the fingerprint and the signature are right, the signer's name)."""
    content = cms.ContentInfo.load(blob)
    if content["content_type"].native != "signed_data":
        raise _Unreadable("not a signature")
    body = content["content"]
    signer = body["signer_infos"][0]
    algorithm = signer["digest_algorithm"]["algorithm"].native
    if algorithm not in _HASHES:
        raise _Unreadable("unknown fingerprint type")
    certificates = [c.chosen for c in body["certificates"] if isinstance(c.chosen, asn1_x509.Certificate)]
    sid = signer["sid"].chosen
    own = next((c for c in certificates if getattr(sid, "native", None) is not None and "serial_number" in (sid.native or {})
                and c.serial_number == sid.native["serial_number"]), certificates[0] if len(certificates) == 1 else None)
    if own is None:
        raise _Unreadable("the signer's certificate is missing")
    digest = hashlib.new(algorithm, signed).digest()
    attributes = signer["signed_attrs"]
    if attributes and len(attributes):
        stated = next((a["values"][0].native for a in attributes if a["type"].native == "message_digest"), None)
        intact, message = stated == digest, attributes.untag().dump(force=True)
    else:
        intact, message = True, signed
    certificate = x509.load_der_x509_certificate(own.dump())
    key, value, kind = certificate.public_key(), signer["signature"].native, _HASHES[algorithm]()
    try:
        if isinstance(key, rsa.RSAPublicKey):
            if signer["signature_algorithm"]["algorithm"].native == "rsassa_pss":
                key.verify(value, message, padding.PSS(padding.MGF1(kind), padding.PSS.AUTO), kind)
            else:
                key.verify(value, message, padding.PKCS1v15(), kind)
        elif isinstance(key, ec.EllipticCurvePublicKey):
            key.verify(value, message, ec.ECDSA(kind))
        else:
            raise _Unreadable("unknown key type")
    except InvalidSignature:
        intact = False
    return intact, str(own.subject.native.get("common_name") or "an unnamed signer")


def check(data: bytes) -> Outcome:
    found = list(_RANGE.finditer(data))
    if not found:
        return Outcome("pdf_signature", "not_applicable", "The PDF is not digitally signed. Most invoices are not.")
    findings: list[Finding] = []
    names, end = [], 0
    for match in found:
        try:
            signed, blob, stop = _parts(data, match)
            intact, name = _verify(signed, blob)
        except Exception as exc:  # damaged or an unusual kind: say so, never call it valid
            reason = str(exc) if isinstance(exc, _Unreadable) else "it could not be decoded"
            return Outcome("pdf_signature", "not_run", f"The PDF is signed but the signature could not be checked: {reason}.")
        end = max(end, stop)
        names.append(name)
        if not intact:
            findings.append(Finding(
                check="pdf_signature", strength="strong", title="The digital signature does not fit the file",
                detail=f"The file was signed by “{name}” and its signed part has been changed since.",
            ))
    if len(data) - end > 32:
        findings.append(Finding(
            check="pdf_signature", strength="weak", title="Something was added after the file was signed",
            detail=f"{len(data) - end} bytes follow the signed part. A time stamp or a form can do this too.",
        ))
    if findings:
        return flagged("pdf_signature", "The signature does not cover the file as it is now.", findings)
    return Outcome("pdf_signature", "passed", f"Signed by “{names[-1]}” and unchanged since. {TRUST_NOTE}")
