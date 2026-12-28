"""PDF checks: a changed value is found and shown with what stood there before; ordinary saves are left alone."""

import pymupdf
import pytest

from app.forensics import pdf_forensics as pdf
from app.forensics import signature
from forensic_files import LINES, clean_pdf, facturx, overlay_pdf, resaved_pdf, signed_pdf, total_box


def examine(data: bytes) -> dict:
    with pymupdf.open(stream=data, filetype="pdf") as doc:
        place = pdf.Placer(doc, None)
        pages = pdf.pages_to_check(doc)
        views = [pdf.view(doc[i]) for i in pages]
        notes, boxes = pdf.annotations(doc, pages, views, place)
        outcomes = [
            notes, pdf.overlays(views, place, boxes), pdf.fonts(doc, pages, views, place), pdf.history(data, place)[0],
            pdf.producer(doc)[1], pdf.embedded_data(doc, views, True, place),
        ]
    return {o.check.id: o for o in outcomes}


def test_a_clean_invoice_raises_nothing():
    assert {k: o.check.status for k, o in examine(clean_pdf()).items()} == {
        "pdf_annotations": "passed", "pdf_overlay": "passed", "pdf_fonts": "passed", "pdf_history": "passed",
        "image_editor": "passed", "pdf_embedded_data": "not_applicable",
    }


def test_a_total_painted_over_is_found_with_both_values(tmp_path):
    found = examine(overlay_pdf(tmp_path, clean_pdf()))
    for check in ("pdf_overlay", "pdf_history"):
        finding = found[check].findings[0]
        assert (finding.strength, finding.before, finding.after) == ("strong", "11,800.00", "91,800.00")
    assert found["pdf_fonts"].check.status == "flagged"


def test_the_overlay_is_found_after_the_file_was_saved_as_new(tmp_path):
    found = examine(overlay_pdf(tmp_path, clean_pdf(), incremental=False))
    assert found["pdf_history"].check.status == "passed"  # its past is gone
    assert found["pdf_overlay"].findings[0].before == "11,800.00"


def test_saving_a_file_again_is_not_suspicious(tmp_path):
    data = resaved_pdf(tmp_path, clean_pdf())
    assert len(pdf.versions(data)) == 1
    history = examine(data)["pdf_history"]
    assert history.check.status == "passed" and "2 times" in history.check.summary


def test_a_text_note_over_the_total_is_found():
    doc = pymupdf.open(stream=clean_pdf(), filetype="pdf")
    page = doc[0]
    page.add_freetext_annot(total_box(page) + (-2, -2, 10, 2), "91,800.00", fontsize=12, fill_color=(1, 1, 1))
    finding = examine(doc.tobytes())["pdf_annotations"].findings[0]
    assert (finding.strength, finding.before, finding.after) == ("strong", "11,800.00", "91,800.00")


def test_a_stamp_beside_the_text_is_only_context():
    doc = pymupdf.open(stream=clean_pdf(), filetype="pdf")
    doc[0].add_stamp_annot(pymupdf.Rect(400, 700, 560, 760), stamp=0)
    notes = examine(doc.tobytes())["pdf_annotations"]
    assert notes.check.status == "passed" and [f.strength for f in notes.findings] == ["info"]


def test_text_under_a_logo_is_not_a_hidden_value():
    doc = pymupdf.open(stream=clean_pdf(), filetype="pdf")
    page = doc[0]
    page.draw_rect(page.search_for("Sharma Traders")[0], color=None, fill=(0, 0, 1))
    assert examine(doc.tobytes())["pdf_overlay"].check.status == "passed"


@pytest.mark.parametrize("total,status", [("11800.00", "passed"), ("1180.00", "flagged")])
def test_the_data_inside_a_hybrid_invoice_must_be_on_the_page(total, status):
    outcome = examine(facturx(clean_pdf([*LINES, "Kept for your records in this file"]), total))["pdf_embedded_data"]
    assert outcome.check.status == status


def test_an_editing_program_is_named():
    doc = pymupdf.open(stream=clean_pdf(), filetype="pdf")
    doc.set_metadata({"creator": "Adobe Photoshop 25.0"})
    assert examine(doc.tobytes())["image_editor"].findings[0].strength == "moderate"


# --- signatures

def test_an_unsigned_file_is_not_held_against_it():
    assert signature.check(clean_pdf()).check.status == "not_applicable"


def test_an_intact_signature_passes_and_says_what_was_not_checked():
    outcome = signature.check(signed_pdf(clean_pdf()))
    assert outcome.check.status == "passed"
    assert "Sharma Traders" in outcome.check.summary and signature.TRUST_NOTE in outcome.check.summary


def test_a_changed_byte_breaks_the_signature():
    data = bytearray(signed_pdf(clean_pdf()))
    data[40] ^= 1
    assert signature.check(bytes(data)).findings[0].strength == "strong"


def test_bytes_added_after_signing_are_reported():
    assert [f.strength for f in signature.check(signed_pdf(clean_pdf()) + b"% more\n" * 10).findings] == ["weak"]


def test_a_signature_that_cannot_be_read_is_never_a_pass():
    data = signed_pdf(clean_pdf())
    start = data.rindex(b"/Contents <") + 11
    assert signature.check(data[:start] + b"00" * 100 + data[start + 200:]).check.status == "not_run"


def test_a_page_full_of_drawings_is_examined_quickly():
    import time

    doc = pymupdf.open(stream=clean_pdf(), filetype="pdf")
    shape = doc[0].new_shape()
    for i in range(20_000):
        shape.draw_rect(pymupdf.Rect(400 + i % 100, 600 + i // 200, 401 + i % 100, 601 + i // 200))
    shape.finish(fill=(0, 0, 0), color=None)
    shape.commit()
    started = time.time()
    assert examine(doc.tobytes())["pdf_overlay"].check.status == "passed"
    assert time.time() - started < 20
