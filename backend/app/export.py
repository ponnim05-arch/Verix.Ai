"""Export of results as CSV. Every cell is neutralised so a spreadsheet never runs one as a formula.

Rows come from app.report (the same data as the JSON and PDF exports). Column names are snake_case; the
report headings map as: Field Name = field, Extracted Value = original_value, Final Value = final_value,
Confidence Score = confidence_score, Verification Status = status (raw: verified, recovered_verified,
needs_review) plus human_decision, Recovery Status = recovery_status, Validation Result = validation_result,
Source Page = source_page. Review notes are never written to the CSV.
"""

import csv
import io

from app.report import build_report
from app.schema import DocumentResult

CSV_COLUMNS = (
    "document_id", "filename", "field", "status", "original_value", "final_value",
    "human_decision", "human_value", "verification",
    "confidence_score", "confidence_level", "recovery_status", "validation_result", "source_page",
)
_FORMULA_STARTS = ("=", "+", "-", "@", "\t", "\r")


def neutralise(cell: str) -> str:
    """A cell that a spreadsheet could read as a formula gets a leading single quote."""
    return "'" + cell if cell.startswith(_FORMULA_STARTS) else cell


def to_csv(results: list[DocumentResult]) -> str:
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(CSV_COLUMNS)
    for doc in build_report(results)["documents"]:
        for row in doc["fields"]:
            score = row["confidence_score"]
            page = row["source_page"]
            cells = (
                doc["id"],
                doc["filename"],
                row["field"],
                row["status"],
                row["extracted_value"] or "",
                row["final_value"] or "",
                row["human_decision"] or "",
                row["human_value"] or "",
                row["verification_note"] or "",
                "" if score is None else f"{score:.2f}",
                row["confidence_level"] or "",
                row["recovery_status"],
                row["validation_result"],
                "" if page is None else str(page),
            )
            writer.writerow([neutralise(c) for c in cells])
    return out.getvalue()
