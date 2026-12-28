"""Invoices built in memory for the authenticity tests: a clean PDF, edited copies of it, a noisy scan, a signed PDF, a QR token."""

import base64
import datetime
import io
import json

import cv2
import numpy as np
import pymupdf
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from cryptography.hazmat.primitives.serialization import pkcs7
from cryptography.x509.oid import NameOID

from app.rules import gstin_check_char

GSTIN = "27AAPFU0939F1Z" + gstin_check_char("27AAPFU0939F1Z")
LINES = [
    "Sharma Traders", "12 Market Road, Pune 411001", f"GSTIN: {GSTIN}", "TAX INVOICE", "Invoice No: INV-2041", "Date: 12/03/2025",
    "Customer: Mehta Stores", "Item Quantity Rate Amount", "Steel shelf 10 1,000.00 10,000.00", "Subtotal: 10,000.00",
    "GST 18%: 1,800.00", "Total: 11,800.00", "Rupees Eleven Thousand Eight Hundred Only", "Thank you for your business",
]
TOTAL_LINE = LINES.index("Total: 11,800.00")


def clean_pdf(lines: list[str] = LINES) -> bytes:
    doc = pymupdf.open()
    page = doc.new_page()
    for i, line in enumerate(lines):
        page.insert_text((60, 80 + 28 * i), line, fontsize=12, fontname="helv")
    return doc.tobytes()


def total_box(page: pymupdf.Page) -> pymupdf.Rect:
    return page.search_for("11,800.00")[0]


def overlay_pdf(tmp_path, data: bytes, new: str = "91,800.00", *, incremental: bool = True) -> bytes:
    path = tmp_path / "edited.pdf"
    path.write_bytes(data)
    doc = pymupdf.open(path)
    page = doc[0]
    box = total_box(page)
    page.draw_rect(box, color=None, fill=(1, 1, 1))
    page.insert_text((box.x0, box.y1 - 3), new, fontsize=12, fontname="tiro")
    if not incremental:
        return doc.tobytes(garbage=3)
    doc.saveIncr()
    return path.read_bytes()


def resaved_pdf(tmp_path, data: bytes) -> bytes:
    """Saved again with only its title changed, as invoicing programs do."""
    path = tmp_path / "resaved.pdf"
    path.write_bytes(data)
    doc = pymupdf.open(path)
    doc.set_metadata({"title": "Invoice"})
    doc.saveIncr()
    return path.read_bytes()


def certificate(name: str = "Sharma Traders"):
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    who = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, name)])
    start = datetime.datetime(2025, 1, 1, tzinfo=datetime.timezone.utc)
    cert = (
        x509.CertificateBuilder().subject_name(who).issuer_name(who).public_key(key.public_key()).serial_number(77)
        .not_valid_before(start).not_valid_after(start + datetime.timedelta(days=3650)).sign(key, hashes.SHA256())
    )
    return key, cert


def signed_pdf(data: bytes) -> bytes:
    """A detached PKCS#7 signature in a /ByteRange, the way PDF signatures are stored."""
    key, cert = certificate()
    room = 8192
    head = data + b"\n99 0 obj\n<< /Type /Sig /Filter /Adobe.PPKLite /SubFilter /adbe.pkcs7.detached /ByteRange [0 AAAAAAAAAA BBBBBBBBBB CCCCCCCCCC] /Contents "
    tail = b" >>\nendobj\n%%EOF\n"
    start, stop = len(head), len(head) + room + 2
    for mark, value in ((b"AAAAAAAAAA", start), (b"BBBBBBBBBB", stop), (b"CCCCCCCCCC", len(tail))):
        head = head.replace(mark, str(value).encode().ljust(10))
    signature = (
        pkcs7.PKCS7SignatureBuilder().set_data(head + tail).add_signer(cert, key, hashes.SHA256())
        .sign(serialization.Encoding.DER, [pkcs7.PKCS7Options.DetachedSignature, pkcs7.PKCS7Options.Binary])
    )
    return head + b"<" + signature.hex().encode().ljust(room, b"0") + b">" + tail


def qr_token(key: rsa.RSAPrivateKey, **changes) -> str:
    from app.forensics.codes import irn_for

    fields = {
        "SellerGstin": GSTIN, "BuyerGstin": "29AAGCB7383J1Z4", "DocNo": "INV-2041", "DocTyp": "INV", "DocDt": "12/03/2025",
        "TotInvVal": 11800, "ItemCnt": 1, "MainHsnCode": "9403", "Irn": irn_for(GSTIN, datetime.date(2025, 3, 12), "INV", "INV-2041"),
        "IrnDt": "2025-03-12 10:00:00", **changes,
    }

    def pack(value: dict) -> str:
        return base64.urlsafe_b64encode(json.dumps(value).encode()).decode().rstrip("=")

    body = f"{pack({'alg': 'RS256', 'typ': 'JWT'})}.{pack({'data': json.dumps(fields), 'iss': 'NIC'})}"
    signature = key.sign(body.encode(), padding.PKCS1v15(), hashes.SHA256())
    return f"{body}.{base64.urlsafe_b64encode(signature).decode().rstrip('=')}"


AMOUNTS = ["120.00", "245.50", "310.75", "98.20", "450.00", "675.30", "81.45", "933.10"]


def scan(seed: int = 1) -> tuple[np.ndarray, list[tuple[str, tuple[int, int, int, int]]]]:
    """A photo-like page: grey paper with grain, slightly soft print. Returns it with the box of every amount."""
    page = np.full((900, 700), 214, np.uint8)
    boxes = []
    for i, text in enumerate(AMOUNTS):
        y = 110 + 90 * i
        cv2.putText(page, f"Item {chr(65 + i)}", (60, y), cv2.FONT_HERSHEY_SIMPLEX, 0.9, 50, 2, cv2.LINE_AA)
        cv2.putText(page, text, (430, y), cv2.FONT_HERSHEY_SIMPLEX, 0.9, 50, 2, cv2.LINE_AA)
        (w, h), _ = cv2.getTextSize(text, cv2.FONT_HERSHEY_SIMPLEX, 0.9, 2)
        boxes.append((text, (430, y - h - 2, 430 + w + 2, y + 4)))
    soft = cv2.GaussianBlur(page, (0, 0), 1.3).astype(np.float32)
    noisy = np.clip(soft + np.random.default_rng(seed).normal(0, 5, soft.shape), 0, 255).astype(np.uint8)
    return cv2.cvtColor(noisy, cv2.COLOR_GRAY2BGR), boxes


def jpeg(image: np.ndarray, quality: int = 92) -> bytes:
    return cv2.imencode(".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, quality])[1].tobytes()


def facturx(data: bytes, total: str, day: str = "20250312") -> bytes:
    """The PDF with an invoice data file inside it, as hybrid e-invoices have."""
    xml = (
        '<rsm:CrossIndustryInvoice xmlns:rsm="r" xmlns:ram="a" xmlns:udt="u"><rsm:ExchangedDocument><ram:ID>INV-2041</ram:ID>'
        f'<ram:IssueDateTime><udt:DateTimeString format="102">{day}</udt:DateTimeString></ram:IssueDateTime></rsm:ExchangedDocument>'
        f"<ram:GrandTotalAmount>{total}</ram:GrandTotalAmount></rsm:CrossIndustryInvoice>"
    )
    doc = pymupdf.open(stream=data, filetype="pdf")
    doc.embfile_add("factur-x.xml", xml.encode())
    out = io.BytesIO()
    doc.save(out)
    return out.getvalue()
