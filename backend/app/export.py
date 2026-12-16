"""Export of results as CSV. Every cell is neutralised so a spreadsheet never runs one as a formula.

Rows come from app.report (the same data as the JSON and PDF exports). Column names are snake_case; the
report headings map as: Field Name = field, Extracted Value = original_value, Final Value = final_value,
Confidence Score = confidence_score, Verification Status = status (raw: verified, healed, derived,
from_history, not_recoverable), Recovery Status = recovery_status, Validation Result = validation_result,
Source Page = source_page. `method` (how the final value was obtained) and `evidence` (formula and inputs,
earlier documents, or page region) are appended after the original columns.
"""

import csv
import io

from app.report import build_report
from app.schema import DocumentResult

CSV_COLUMNS = (
    "document_id", "filename", "field", "status", "original_value", "final_value", "verification",
    "confidence_score", "confidence_level", "recovery_status", "validation_result", "source_page",
    "method", "evidence",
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
                row["original_value"] or "",
                row["final_value"] or "",
                row["verification_note"] or "",
                "" if score is None else f"{score:.2f}",
                row["confidence_level"] or "",
                row["recovery_status"],
                row["validation_result"],
                "" if page is None else str(page),
                row["method"] or "",
                row["evidence_summary"] or "",
            )
            writer.writerow([neutralise(c) for c in cells])
    return out.getvalue()
