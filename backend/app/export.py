"""Export of results as CSV. Every cell is neutralised so a spreadsheet never runs one as a formula."""

import csv
import io

from app.schema import DocumentResult

CSV_COLUMNS = (
    "document_id", "filename", "field", "status", "original_value", "final_value",
    "human_decision", "human_value", "verification",
)
_FORMULA_STARTS = ("=", "+", "-", "@", "\t", "\r")


def neutralise(cell: str) -> str:
    """A cell that a spreadsheet could read as a formula gets a leading single quote."""
    return "'" + cell if cell.startswith(_FORMULA_STARTS) else cell


def to_csv(results: list[DocumentResult]) -> str:
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(CSV_COLUMNS)
    for result in results:
        for record in result.fields:
            review = record.review
            cells = (
                result.id,
                result.filename,
                record.field,
                record.status.value,
                record.original_value or "",
                record.final_value or "",
                review.decision if review else "",
                review.value if review else "",
                record.verification or "",
            )
            writer.writerow([neutralise(c) for c in cells])
    return out.getvalue()
