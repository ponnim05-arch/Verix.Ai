import csv
import io

import pytest

from app.export import CSV_COLUMNS, neutralise, to_csv
from app.schema import DocumentResult, FieldRecord, FieldStatus


@pytest.mark.parametrize("cell", ["=1+1", "+91 99", "-5", "@SUM(A1)", "\tx", "\rx", '=HYPERLINK("x")'])
def test_dangerous_leading_characters_get_a_single_quote(cell):
    assert neutralise(cell) == "'" + cell


@pytest.mark.parametrize("cell", ["", "plain", "25,000.00", "a=b", "Rs. -5", " =x", "'already"])
def test_other_cells_are_unchanged(cell):
    assert neutralise(cell) == cell


def make_doc():
    return DocumentResult(
        id="a" * 32,
        filename='=HYPERLINK("x").png',
        fields=[
            FieldRecord(
                field="subtotal", original_value="1,000", final_value="1,000",
                status=FieldStatus.VERIFIED, method="ocr", checks_passed=["totals match", "ok"],
            ),
            FieldRecord(
                field="total", original_value="=1,18O", final_value=None,
                status=FieldStatus.NOT_RECOVERABLE, reason="+Awaiting healing",
            ),
            FieldRecord(field="tax", original_value=None, final_value=None,
                        status=FieldStatus.NOT_RECOVERABLE, reason="Not found on the document"),
        ],
        rule_results=[],
    )


def parse(text):
    return list(csv.reader(io.StringIO(text)))


def test_csv_has_the_documented_columns_and_one_row_per_field():
    rows = parse(to_csv([make_doc()]))
    assert rows[0] == [
        "document_id", "filename", "field", "status", "original_value", "final_value", "verification",
        "confidence_score", "confidence_level", "recovery_status", "validation_result", "source_page",
        "method", "evidence",
    ]
    assert list(rows[0]) == list(CSV_COLUMNS)
    assert len(rows) == 4
    assert rows[1][2:7] == ["subtotal", "verified", "1,000", "1,000", "totals match; ok"]
    assert rows[3][2:7] == ["tax", "not_recoverable", "", "", "Not found on the document"]


def test_csv_neutralises_formulas_in_every_cell():
    rows = parse(to_csv([make_doc()]))
    assert rows[1][1] == "'=HYPERLINK(\"x\").png"
    assert rows[2][4:7] == ["'=1,18O", "", "'+Awaiting healing"]
    assert all(not cell.startswith(("=", "+", "-", "@", "\t", "\r")) for row in rows for cell in row)


def test_csv_for_no_documents_is_just_the_header():
    assert parse(to_csv([])) == [list(CSV_COLUMNS)]
