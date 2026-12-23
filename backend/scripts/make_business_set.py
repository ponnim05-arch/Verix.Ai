"""Write the synthetic shop invoices of tests/business_set.py to a folder, to try the business report by hand.

    python scripts/make_business_set.py OUT_DIR

Makes sales/, purchases/ and answers.csv (what each page prints and whether a report should count it).
"""

import csv
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(BACKEND), str(BACKEND / "tests")]

from business_set import INVOICES, PROFILE, render  # noqa: E402


def main(out: Path) -> None:
    for name in ("sales", "purchases"):
        (out / name).mkdir(parents=True, exist_ok=True)
    with (out / "answers.csv").open("w", newline="", encoding="utf-8") as handle:
        rows = csv.writer(handle)
        rows.writerow(["folder", "file", "title", "number", "date", "seller", "buyer", "before_tax", "tax", "total", "left_out"])
        for inv in INVOICES:
            folder = f"{inv.section}s"
            (out / folder / inv.file).write_bytes(render(inv))
            rows.writerow([folder, inv.file, inv.title, inv.number, inv.date or "(smudged)", inv.seller[0], inv.buyer,
                           inv.net, inv.tax, inv.total, inv.why or ""])
    print(f"{len(INVOICES)} invoices in {out}. Business profile to enter: {PROFILE['name']}, GSTIN {PROFILE['gstin']}")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
