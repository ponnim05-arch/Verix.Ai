"""Run the authenticity check on the labelled test set and count what it gets right and wrong.

    python scripts/forensics/dataset.py --out ../testdata/invoices
    python scripts/forensics/evaluate.py --set ../testdata/invoices --out ../testdata/results.json

With VERIX_TAMPER_MODEL set, the AI model takes part (use --jobs 1: it needs over 1 GB). Run once with it and once without to compare.
Every file goes through the same reading and the same checks as an upload (no vision model, no earlier documents).
"Caught" = the verdict is Edited, Potentially AI-generated or Suspicious. "Right place" = a finding names the changed value or points to it.
Precision = of the files VERIX flagged, how many were really changed. Recall = of the changed files, how many it flagged.
"""

import argparse
import json
import math
import sys
import time
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

BAD = ("suspicious", "potentially_forged", "ai_generated")


def check(path: Path, name: str):
    """(report, result, seconds) for one file. Settings come from the environment, as on the server."""
    from app.forensics.run import Settings, analyse
    from app.heal import HealLimits
    from app.loader import load_first_page
    from app.pipeline import run_document

    started = time.time()
    loaded = load_first_page(path)
    read: list = [[], None]
    result, _ = run_document(path, loaded=loaded, limits=HealLimits(max_seconds=30), on_words=lambda w, t: read.__setitem__(slice(None), [w, t]))
    report, _ = analyse(path.read_bytes(), name, result, loaded=loaded, words=read[0], layer=read[1], settings=Settings.from_env())
    return report, result, time.time() - started


def _digits(text: str | None) -> str:
    return "".join(c for c in text or "" if c.isdigit())


def one(job: tuple[str, dict]) -> dict:
    from app.loader import UnsupportedDocument

    folder, row = job
    try:
        report, result, seconds = check(Path(folder) / row["file"], Path(row["file"]).name)
    except UnsupportedDocument as exc:  # an upload like this is answered with an error, so nothing is caught
        return {"file": row["file"], "label": row["label"], "source": row["source"], "method": (row.get("edit") or {}).get("method"),
                "verdict": "refused", "points": 0, "right_place": False, "seconds": 0.0, "findings": [], "reasons": [str(exc)],
                "not_run": [], "read": {}}
    against = [f for f in report.findings if f.strength != "info"]
    edit = row.get("edit")
    named = bool(edit) and any(
        _digits(v) and _digits(v) in (_digits(edit["before"]), _digits(edit["after"])) for f in against for v in (f.before, f.after))
    return {
        "file": row["file"], "label": row["label"], "source": row["source"], "method": edit["method"] if edit else None,
        "verdict": report.verdict, "points": report.risk_points, "right_place": named, "seconds": round(seconds, 1),
        "findings": [f"{f.strength}: {f.check}: {f.detail}" for f in against], "reasons": report.reasons,
        "not_run": [c.id for c in report.checks if c.status == "not_run"],
        "read": {f.field: [f.status.value, f.original_value, f.final_value] for f in result.fields},
    }


def interval(k: int, n: int) -> str:
    """95 % Wilson interval: with so few files the true rate can be far from the measured one."""
    if n == 0:
        return "n/a"
    z, p = 1.96, k / n
    middle, half = (p + z * z / (2 * n)) / (1 + z * z / n), z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return f"{k}/{n} = {p:.0%} (95% interval {max(0, middle - half):.0%} to {min(1, middle + half):.0%})"


def summary(rows: list[dict]) -> str:
    genuine, forged = [r for r in rows if r["label"] == "genuine"], [r for r in rows if r["label"] == "forged"]
    def caught(group):
        return sum(r["verdict"] in BAD for r in group)

    hits, false = caught(forged), caught(genuine)
    precision, recall = hits / (hits + false) if hits + false else 0.0, hits / len(forged)
    f1 = 2 * precision * recall / (precision + recall) if hits else 0.0
    lines = [
        f"Precision {precision:.0%}, recall {recall:.0%}, F1 {f1:.2f}, false-positive rate {false / len(genuine):.0%}",
        f"Forged files caught:        {interval(caught(forged), len(forged))}",
        f"  changed value named:      {sum(r['right_place'] and r['verdict'] in BAD for r in forged)}/{len(forged)}",
        f"Genuine files wrongly flagged: {interval(caught(genuine), len(genuine))}",
        f"Forged files called 'Likely genuine': {sum(r['verdict'] == 'likely_genuine' for r in forged)}/{len(forged)}",
        "", "Verdicts:",
    ]
    for name, group in (("genuine", genuine), ("forged", forged)):
        lines.append(f"  {name}: " + ", ".join(f"{v} {n}" for v, n in Counter(r["verdict"] for r in group).most_common()))
    lines += ["", "Forged, by kind of edit:"]
    for pdf in (True, False):
        part = [r for r in forged if r["file"].endswith(".pdf") == pdf]
        lines.append(f"  {'PDF' if pdf else 'photo or scan'}: {interval(caught(part), len(part))}")
        for method in sorted({r["method"] for r in part}):
            group = [r for r in part if r["method"] == method]
            lines.append(f"    {method:14} {caught(group)}/{len(group)}")
    times = sorted(r["seconds"] for r in rows)
    lines += ["", f"Time per file, reading included: median {times[len(times) // 2]} s, longest {times[-1]} s"]
    return "\n".join(lines)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--set", type=Path, required=True)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--jobs", type=int, default=2)
    args = parser.parse_args()
    manifest = json.loads((args.set / "manifest.json").read_text(encoding="utf-8"))
    with ProcessPoolExecutor(args.jobs) as pool:
        results = list(pool.map(one, [(str(args.set), row) for row in manifest]))
    if args.out:
        args.out.write_text(json.dumps(results, indent=1, ensure_ascii=False), encoding="utf-8")
    print(summary(results))
