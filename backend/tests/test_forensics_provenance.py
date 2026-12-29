"""The label of an AI tool, the signer's certificate, hidden layers and the file's own history. The signed files are made here with
test certificates."""

import datetime
import io
import json

import pymupdf
import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, rsa
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID
from PIL import Image, PngImagePlugin

from app.forensics import pdf_forensics, provenance, signature
from forensic_files import clean_pdf, resaved_pdf, signed_pdf

AI = "http://cv.iptc.org/newscodes/digitalsourcetype/trainedAlgorithmicMedia"
CAMERA = "http://cv.iptc.org/newscodes/digitalsourcetype/digitalCapture"
START = datetime.datetime(2025, 1, 1, tzinfo=datetime.timezone.utc)
PEM = serialization.Encoding.PEM


def issued(name: str, key, issuer=None, issuer_key=None, ca: bool = False, usage=ExtendedKeyUsageOID.EMAIL_PROTECTION):
    who = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, name), x509.NameAttribute(NameOID.ORGANIZATION_NAME, name)])
    issuer_name = issuer.subject if issuer else who
    signing = issuer_key or key
    made = (
        x509.CertificateBuilder().subject_name(who).issuer_name(issuer_name).public_key(key.public_key()).serial_number(x509.random_serial_number())
        .not_valid_before(START).not_valid_after(START + datetime.timedelta(days=3650))
        .add_extension(x509.BasicConstraints(ca=ca, path_length=None), critical=True)
        .add_extension(x509.KeyUsage(not ca, not ca, False, False, False, ca, ca, False, False), critical=True)
        .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
        .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(signing.public_key()), critical=False)
    )
    if not ca:
        made = made.add_extension(x509.ExtendedKeyUsage([usage]), critical=False)
    return made.sign(signing, hashes.SHA256())


def picture(fmt: str = "PNG", **save) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (120, 90), (250, 250, 250)).save(out, fmt, **save)
    return out.getvalue()


def labelled(source: str, tool: str = "Test Painter") -> bytes:
    """A PNG with Content Credentials signed by a test authority."""
    c2pa = pytest.importorskip("c2pa")
    root_key, key = ec.generate_private_key(ec.SECP256R1()), ec.generate_private_key(ec.SECP256R1())
    root = issued("Test Authority", root_key, ca=True)
    leaf = issued("Test Studio", key, root, root_key)
    private = key.private_bytes(PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
    signer = c2pa.Signer.from_info(c2pa.C2paSignerInfo(alg=b"es256", sign_cert=leaf.public_bytes(PEM) + root.public_bytes(PEM), private_key=private, ta_url=None))
    manifest = {"claim_generator_info": [{"name": tool, "version": "1"}], "title": "x", "format": "image/png", "assertions": [
        {"label": "c2pa.actions", "data": {"actions": [{"action": "c2pa.created", "digitalSourceType": source}]}}]}
    out = io.BytesIO()
    c2pa.Builder(json.dumps(manifest)).sign(signer, "image/png", io.BytesIO(picture()), out)
    return out.getvalue()


# --- AI labels

def test_a_signed_label_of_an_ai_tool_is_strong():
    outcome, signed = provenance.check(labelled(AI), "png")
    assert [(f.check, f.strength) for f in outcome.findings] == [("provenance", "strong")]
    assert "Test Painter" in outcome.findings[0].detail and signed.state in ("Valid", "Trusted")


def test_a_signed_label_of_a_camera_passes():
    assert provenance.check(labelled(CAMERA), "png")[0].check.status == "passed"


def test_a_file_changed_after_it_was_labelled_is_not_called_ai_made_with_certainty():
    data = bytearray(labelled(AI))
    data[data.rindex(b"IDAT") + 6] ^= 1
    outcome, _ = provenance.check(bytes(data), "png")
    assert outcome.check.status in ("flagged", "not_run") and all(f.strength == "moderate" for f in outcome.findings)


def test_no_label_is_never_a_pass():
    for data, kind in ((picture(), "png"), (picture("JPEG"), "jpeg"), (clean_pdf(), "pdf")):
        outcome, _ = provenance.check(data, kind)
        assert outcome.check.status == "inconclusive" and "does not show" in outcome.check.summary


@pytest.mark.parametrize("key,text", [
    ("parameters", "an invoice\nSteps: 20, Sampler: Euler a, CFG scale: 7"), ("prompt", '{"3": {"class_type": "KSampler"}}'), ("Software", "Midjourney"),
])
def test_what_image_generators_write_into_a_png(key, text):
    info = PngImagePlugin.PngInfo()
    info.add_text(key, text)
    outcome, _ = provenance.check(picture(pnginfo=info), "png")
    assert [f.strength for f in outcome.findings] == ["moderate"]


def test_ordinary_words_in_the_details_are_not_an_ai_tool():
    info = PngImagePlugin.PngInfo()
    info.add_text("Software", "Tally Prime")
    info.add_text("Comment", "Steps: see page 2")
    assert not provenance.check(picture(pnginfo=info), "png")[0].findings


def test_the_unsigned_source_type_in_the_description():
    data = picture("JPEG", xmp=f'<x:xmpmeta xmlns:x="adobe:ns:meta/"><a Iptc4xmpExt:DigitalSourceType="{AI}"/></x:xmpmeta>'.encode())
    assert provenance.check(data, "jpeg")[0].findings[0].title == "The picture's details name an AI tool"


# --- the signer

def signed_by_authority():
    from pyhanko.keys import load_certs_from_pemder_data
    from pyhanko.pdf_utils.incremental_writer import IncrementalPdfFileWriter
    from pyhanko.sign import signers
    from pyhanko_certvalidator.registry import SimpleCertificateStore
    from asn1crypto import cms, keys as asn1_keys

    # pyHanko adds names to a table that an earlier test may have made asn1crypto cache
    cms.CMSAttributeType._reverse_map = {name: oid for oid, name in cms.CMSAttributeType._map.items()}

    root_key, key = (rsa.generate_private_key(public_exponent=65537, key_size=2048) for _ in range(2))
    root = issued("Test Root CA", root_key, ca=True)
    leaf = issued("Sharma Traders", key, root, root_key)
    store = SimpleCertificateStore()
    store.register_multiple(load_certs_from_pemder_data(root.public_bytes(PEM)))
    signer = signers.SimpleSigner(
        signing_cert=next(iter(load_certs_from_pemder_data(leaf.public_bytes(PEM)))),
        signing_key=asn1_keys.PrivateKeyInfo.load(key.private_bytes(serialization.Encoding.DER, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())),
        cert_registry=store,
    )
    out = signers.sign_pdf(IncrementalPdfFileWriter(io.BytesIO(clean_pdf())), signers.PdfSignatureMetadata(field_name="Signature1"), signer=signer)
    return out.getvalue(), root


def test_a_signer_under_a_trusted_authority_passes_and_under_another_does_not(tmp_path):
    data, root = signed_by_authority()
    trusted = tmp_path / "trusted"
    trusted.mkdir()
    (trusted / "root.pem").write_bytes(root.public_bytes(PEM))
    outcome = signature.signer(data, signature.load_roots(str(trusted)))
    assert outcome.check.status == "passed" and "Sharma Traders" in outcome.check.summary
    other = tmp_path / "other"
    other.mkdir()
    (other / "x.pem").write_bytes(issued("Other CA", rsa.generate_private_key(public_exponent=65537, key_size=2048), ca=True).public_bytes(PEM))
    assert [f.strength for f in signature.signer(data, signature.load_roots(str(other))).findings] == ["weak"]
    assert signature.check(data).check.status == "passed"  # the signature itself is intact either way


def test_without_root_certificates_the_signer_is_unavailable_never_a_pass():
    assert signature.signer(signed_pdf(clean_pdf()), []).check.status == "unavailable"
    assert signature.signer(clean_pdf(), []).check.status == "not_applicable"


def test_a_broken_root_file_stops_the_start(tmp_path):
    (tmp_path / "x.pem").write_text("nonsense")
    with pytest.raises(ValueError, match="VERIX_SIGN_ROOTS"):
        signature.load_roots(str(tmp_path))


# --- hidden layers, invisible text, history

def layers(data: bytes):
    with pymupdf.open(stream=data, filetype="pdf") as doc:
        views = [pdf_forensics.view(doc[0])]
        return pdf_forensics.layers(data, doc, views, True, pdf_forensics.Placer(doc, None))


def with_layer(text: str, on: bool) -> bytes:
    doc = pymupdf.open(stream=clean_pdf(), filetype="pdf")
    doc[0].insert_text((300, 700), text, oc=doc.add_ocg("draft", on=on))
    return doc.tobytes()


def test_another_value_on_a_layer_that_is_off_is_found():
    outcome = layers(with_layer("4,700.00", False))
    assert [(f.strength, f.before) for f in outcome.findings] == [("moderate", "4,700.00")]


@pytest.mark.parametrize("text,on", [("4,700.00", True), ("DRAFT COPY", False), ("11,800.00", False)])
def test_shown_layers_plain_words_and_the_same_value_are_harmless(text, on):
    assert layers(with_layer(text, on)).check.status == "passed"


def test_an_amount_drawn_as_invisible_text_is_a_weak_finding():
    doc = pymupdf.open(stream=clean_pdf(), filetype="pdf")
    doc[0].insert_text((300, 700), "4,700.00", render_mode=3)
    assert [f.strength for f in layers(doc.tobytes()).findings] == ["weak"]


def test_the_history_of_a_pdf_is_listed_in_order(tmp_path):
    doc = pymupdf.open(stream=clean_pdf(), filetype="pdf")
    doc.set_metadata({"creator": "Tally Prime", "producer": "Tally", "creationDate": "D:20250312101500+05'30'", "modDate": "D:20250901080000Z"})
    doc.set_xml_metadata(
        '<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#"><rdf:Description xmlns:xmpMM="http://ns.adobe.com/xap/1.0/mm/"'
        ' xmlns:stEvt="http://ns.adobe.com/xap/1.0/sType/ResourceEvent#"><xmpMM:History><rdf:Seq><rdf:li stEvt:action="saved" stEvt:when="2025-06-01T09:00:00Z"'
        ' stEvt:softwareAgent="Adobe Illustrator"/></rdf:Seq></xmpMM:History></rdf:Description></rdf:RDF></x:xmpmeta>')
    data = doc.tobytes()
    with pymupdf.open(stream=data, filetype="pdf") as made:
        lines = pdf_forensics.timeline(data, made)
    assert [m.at for m in lines] == ["2025-03-12T10:15:00+05:30", "2025-06-01T09:00:00Z", "2025-09-01T08:00:00Z"]
    assert "Tally Prime" in lines[0].what and "Adobe Illustrator" in lines[1].what
    again = resaved_pdf(tmp_path, data)
    with pymupdf.open(stream=again, filetype="pdf") as made:
        assert any("saved again" in m.what for m in pdf_forensics.timeline(again, made))
