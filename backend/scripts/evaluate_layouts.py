"""Measure field accuracy on the US-style invoice layout corpus (app.layout_samples) with known ground truth.

    cd backend && python scripts/evaluate_layouts.py [--only name,name] [--vision] [--out path]

Runs the real pipeline (pipeline.run_document: OCR, initial read, healing loop) on every corpus page, with no history,
no network and no vision model unless `--vision` (then the provider configured by the environment, e.g.
VERIX_VISION_PROVIDER=openrouter with its key). Per field and overall it prints:

- correct: the final value equals the truth (amounts by value, the rate by number, text exactly);
- wrong: a final value that differs from the truth (any status); wrong-verified and wrong-fill (healed / derived /
  from_history) are its two kinds; a value for a field the page does not print counts as wrong;
- not_recoverable: no value;
- high-confidence share: of the correct values with a confidence, the share whose level is `high`.

A field the page does not print (GSTIN, phone, e-mail, discount, shipping on this layout) is not counted, except that
any value for it is a wrong value and a `not_recoverable` record for it (which makes the document `partial`) is listed.
SYNTHETIC pages only: nothing here measures real documents.
"""

import argparse
import re
import sys
import tempfile
from collections import Counter, defaultdict
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.config import FIELDS  # noqa: E402
from app.heal import HealLimits  # noqa: E402
from app.layout_samples import CORPUS, corpus_truth, png_of  # noqa: E402
from app.layout_wave import WAVE_CORPUS, render_wave_invoice  # noqa: E402
from app.pipeline import run_document  # noqa: E402
from app.schema import DocumentResult  # noqa: E402

TODAY = date(2026, 6, 30)
AMOUNTS = {"subtotal", "tax", "total", "discount", "shipping"}
FILLED = {"healed", "derived", "from_history"}


def _number(text: str) -> Decimal | None:
    """The first number written in `text` ("Rs. 171.10" -> 171.10, "$15,406.25" -> 15406.25, "6.25%" -> 6.25)."""
    found = re.search(r"\d[\d,]*(?:\.\d+)?", text)
    try:
        return Decimal(found.group(0).replace(",", "")) if found else None
    except InvalidOperation:
        return None


def same_value(field: str, value: str, truth: str) -> bool:
    """Amounts and the rate compare by number ("154.06" is "$154.06"), everything else by exact text."""
    if field in AMOUNTS or field == "tax_rate":
        a, b = _number(value), _number(truth)
        return a is not None and a == b
    return value == truth


def run(names: set[str] | None, vision) -> list[tuple[str, DocumentResult, dict[str, str]]]:
    out = []
    with tempfile.TemporaryDirectory() as tmp:
        pages = [(v.name, png_of(v), corpus_truth(v)) for v in CORPUS]
        pages += [(name, *(lambda png, truth: (png, dict(truth)))(*render_wave_invoice(scale, degrade))) for name, scale, degrade in WAVE_CORPUS]
        for name, png, truth in pages:
            if names and name not in names:
                continue
            path = Path(tmp) / f"{name}.png"
            path.write_bytes(png)
            result, _ = run_document(path, vision=vision, history=[], limits=HealLimits(), today=TODAY)
            out.append((name, result, truth))
    return out


def report(runs: list[tuple[str, DocumentResult, dict[str, str]]]) -> tuple[str, dict]:
    per = defaultdict(Counter)
    lines, notes, outcomes = [], [], Counter()
    for name, result, truth in runs:
        outcomes[result.outcome] += 1
        records = {r.field: r for r in result.fields}
        row = []
        for field in FIELDS:
            record = records.get(field)
            if field not in truth:
                if record is not None and record.final_value is not None:
                    per[field]["wrong"] += 1
                    per[field][f"wrong_{'verified' if record.status.value == 'verified' else 'fill'}"] += 1
                    notes.append(f"  {name} {field}: a value {record.final_value!r} for a field the page does not print")
                elif record is not None:
                    notes.append(f"  {name} {field}: absent field recorded as {record.status.value}")
                continue
            c = per[field]
            c["present"] += 1
            status = record.status.value if record else "absent"
            final = record.final_value if record else None
            level = record.confidence.level if record and record.confidence else None
            if final is None:
                c["not_recoverable"] += 1
                row.append(f"{field}=NR({(record.original_value if record else None)!r})")
            elif same_value(field, final, truth[field]):
                c["correct"] += 1
                c["correct_with_conf"] += level is not None
                c["correct_high"] += level == "high"
                row.append(f"{field}=ok[{status},{level}]")
            else:
                c["wrong"] += 1
                c["wrong_verified" if status == "verified" else "wrong_fill"] += 1
                row.append(f"{field}=WRONG[{status}] {final!r}!={truth[field]!r}")
        lines.append(f"{name} ({result.outcome}): " + "; ".join(row))
    total = Counter()
    for c in per.values():
        total.update(c)

    def pct(a: int, b: int) -> str:
        return f"{100 * a / b:.1f}% ({a}/{b})" if b else f"n/a ({a}/{b})"

    table = [f"{'field':16} {'correct':>16} {'wrong':>12} {'w-verified':>10} {'w-fill':>7} {'NR':>4} {'high-conf':>16}"]
    for field in [f for f in FIELDS if f in per] + ["OVERALL"]:
        c = total if field == "OVERALL" else per[field]
        table.append(
            f"{field:16} {pct(c['correct'], c['present']):>16} {pct(c['wrong'], c['present']):>12} "
            f"{c['wrong_verified']:>10} {c['wrong_fill']:>7} {c['not_recoverable']:>4} "
            f"{pct(c['correct_high'], c['correct_with_conf']):>16}"
        )
    text = "\n".join([
        "VERIX layout evaluation: US-style (app.layout_samples) and wave (app.layout_wave) invoice corpora, SYNTHETIC pages",
        f"{len(runs)} documents; outcomes: " + ", ".join(f"{k} {v}" for k, v in sorted(outcomes.items())),
        "", *table, "", "PER DOCUMENT", *lines, "", "ABSENT FIELDS", *(notes or ["  none recorded"]),
    ]) + "\n"
    return text, {"overall": total, "per": per, "outcomes": outcomes}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    parser.add_argument("--only", help="comma list of corpus names")
    parser.add_argument("--vision", action="store_true", help="use the vision provider configured by the environment")
    parser.add_argument("--out", help="also write the report to this path")
    args = parser.parse_args(argv)
    vision = None
    if args.vision:
        import os

        from app.vision import make_provider
        vision = make_provider(os.environ)
    names = set(args.only.split(",")) if args.only else None
    text, _ = report(run(names, vision))
    sys.stdout.write(text)
    if args.out:
        Path(args.out).write_text(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
