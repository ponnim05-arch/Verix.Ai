"""The digital signature of a signed PDF: does it still fit the file?

Three things are checked by arithmetic: the signed part of the file still has the signed fingerprint, the signature was made
with the key of the certificate it carries, and nothing was added after signing. Whether that certificate belongs to who it says
is a check of its own (`signer`): it needs the root certificates of the licensed authorities (VERIX_SIGN_ROOTS), for India those of
the Controller of Certifying Authorities, and without them it is reported as unavailable.
"""

import hashlib
import io
import re
from pathlib import Path

from asn1crypto import cms, x509 as asn1_x509
from cryptography import x509
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, padding, rsa

from app.forensics.model import Finding, Outcome, flagged

_RANGE = re.compile(rb"/ByteRange\s*\[\s*(\d+)\s+(\d+)\s+(\d+)\s+(\d+)\s*\]")
_HASHES = {"sha1": hashes.SHA1, "sha256": hashes.SHA256, "sha384": hashes.SHA384, "sha512": hashes.SHA512}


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
    return Outcome("pdf_signature", "passed", f"Signed by “{names[-1]}” and unchanged since.")


def load_roots(folder_or_file: str | None) -> list[asn1_x509.Certificate]:
    """The root certificates this server trusts (PEM or DER files). An unreadable one is an error at start, not a silent skip."""
    if not folder_or_file:
        return []
    path = Path(folder_or_file)
    roots = []
    for file in sorted(p for p in path.iterdir() if p.is_file()) if path.is_dir() else [path]:
        raw = file.read_bytes()
        try:
            found = x509.load_pem_x509_certificates(raw) if b"-----BEGIN" in raw else [x509.load_der_x509_certificate(raw)]
        except ValueError as exc:
            raise ValueError(f"VERIX_SIGN_ROOTS: {file.name} is not a certificate") from exc
        roots += [asn1_x509.Certificate.load(c.public_bytes(serialization.Encoding.DER)) for c in found]
    return roots


def signer(data: bytes, roots: list[asn1_x509.Certificate]) -> Outcome:
    """Does the signer's certificate lead up to one of `roots`? Nothing is asked on the internet, so a withdrawn certificate is not noticed."""
    if not _RANGE.search(data):
        return Outcome("pdf_signer", "not_applicable", "The PDF is not digitally signed.")
    if not roots:
        return Outcome("pdf_signer", "unavailable", "Verification unavailable: this server has no root certificates, so it cannot say whether the signer is who the certificate names.")
    from pyhanko.pdf_utils.reader import PdfFileReader  # only for a signed file, and only when roots are set
    from pyhanko.sign.validation import validate_pdf_signature
    from pyhanko_certvalidator import ValidationContext

    signatures = PdfFileReader(io.BytesIO(data), strict=False).embedded_signatures
    if not signatures:
        return Outcome("pdf_signer", "not_run", "The signature could not be opened to look at its certificate.")
    names, untrusted = [], []
    for embedded in signatures:
        status = validate_pdf_signature(embedded, ValidationContext(trust_roots=roots, allow_fetching=False), skip_diff=True)
        name = str(embedded.signer_cert.subject.native.get("common_name") or "an unnamed signer")
        (names if status.trusted else untrusted).append(name)
    if untrusted:
        return flagged("pdf_signer", f"The certificate of “{untrusted[0]}” does not lead to a trusted authority.", [Finding(
            check="pdf_signer", strength="weak", title="The signer could not be confirmed",
            detail=f"The certificate of “{untrusted[0]}” was not issued by any authority this server trusts, or it has expired. Anyone can make such a certificate.",
        )])
    return Outcome("pdf_signer", "passed", f"The certificate of “{names[-1]}” was issued by an authority this server trusts. Whether it was withdrawn was not asked.")
