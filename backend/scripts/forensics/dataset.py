"""Collect 30 public invoices and make one forged copy of each, with a manifest that says which is which.

    python scripts/forensics/dataset.py --out ../testdata/invoices

The genuine files come from three public repositories at fixed commits (see SOURCES for licences); nothing is downloaded
from anywhere else. "Genuine" means: the file exactly as published there. Four PDFs of invoice2data are left out because
their own metadata shows they were edited before publication (LibreOffice Draw, to remove personal details).
"""

import argparse
import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path

import cv2

sys.path.insert(0, str(Path(__file__).resolve().parent))
from forge import forge_image, forge_pdf, read_boxes, write_manifest  # noqa: E402

SOURCES = {
    "invoice2data": ("https://github.com/invoice-x/invoice2data", "5ba78cc53c07671515024cb0babdeb0b64a6a9a5", "MIT"),
    "zugferd": ("https://github.com/ZUGFeRD/corpus", "031269e9c4f15dc1ce79da7e4b3f7dd5d294f059", "Apache-2.0"),
    "sroie": ("https://github.com/zzzDavid/ICDAR-2019-SROIE", "27be4271b251c256f695acbade9a801bffe85994", "MIT"),
}
_I2D = "tests/compare/"
_Z1 = "ZUGFeRDv1/correct/"
_FX = "XML-Rechnung/FX/"
# (source, path, forgery, which value)
PDFS = [
    ("invoice2data", _I2D + "AmazonWebServices.pdf", "overlay", "amount"),
    ("invoice2data", _I2D + "AzureInterior.pdf", "overlay_flat", "amount"),
    ("invoice2data", _I2D + "FlipkartInvoice.pdf", "annotate", "amount"),
    ("invoice2data", _I2D + "NetpresseInvoice.pdf", "replace", "amount"),
    ("invoice2data", _I2D + "QualityHosting.pdf", "overlay", "date"),
    ("invoice2data", _I2D + "SammyMaystoneLinesTest.pdf", "raster", "amount"),
    ("invoice2data", _I2D + "oyo.pdf", "overlay_flat", "amount"),
    ("zugferd", _Z1 + "4s4u/additional-data-sample-1.pdf", "replace", "amount"),
    ("zugferd", _Z1 + "Konik/acme_invoice-42_ZUGFeRD.pdf", "overlay", "amount"),
    ("zugferd", _Z1 + "Mustangproject/MustangGnuaccountingBeispielRE-20170509_505.pdf", "annotate", "amount"),
    ("zugferd", _Z1 + "Intarsys/ZUGFeRD_1p0_BASIC_Einfach.pdf", "overlay_flat", "amount"),
    ("zugferd", _Z1 + "Intarsys/ZUGFeRD_1p0_COMFORT_Rabatte.pdf", "overlay", "date"),
    ("zugferd", _Z1 + "Intarsys/ZUGFeRD_1p0_EXTENDED_Warenrechnung.pdf", "raster", "amount"),
    ("zugferd", _FX + "EN16931_Einfach.pdf", "replace", "date"),
    ("zugferd", _FX + "EN16931_Reisekostenabrechnung.pdf", "overlay", "amount"),
    ("zugferd", _FX + "EN16931_Physiotherapeut.pdf", "overlay_flat", "number"),
]
# Receipts 000 to 025 are the first test set and 300 to 420 the second; the detectors were tuned on 026 to 279 only.
RECEIPT_METHODS = ["copy_move", "retype", "splice", "soft_retype"]
RECEIPTS = 14


def checkout(name: str, cache: Path, paths: list[str]) -> Path:
    url, commit, _ = SOURCES[name]
    folder = cache / name
    git = ["git", "-C", str(folder)]
    if not (folder / ".git").exists():
        folder.mkdir(parents=True, exist_ok=True)
        subprocess.run([*git, "init", "-q"], check=True)
        subprocess.run([*git, "remote", "add", "origin", url], check=True)
        subprocess.run([*git, "config", "gc.auto", "0"], check=True)
        subprocess.run([*git, "config", "remote.origin.promisor", "true"], check=True)
        subprocess.run([*git, "config", "remote.origin.partialclonefilter", "blob:none"], check=True)
        subprocess.run([*git, "fetch", "-q", "--depth", "1", "--filter=blob:none", "origin", commit], check=True)
    subprocess.run([*git, "checkout", "-q", commit, "--", *paths], check=True)
    return folder


def receipt_files(ids: range) -> list[str]:
    return [f"data/{kind}/{i:03d}.{ext}" for i in ids for kind, ext in (("img", "jpg"), ("box", "csv"), ("key", "json"))]


def load_receipt(folder: Path, number: int) -> tuple[Path, list, str]:
    name = f"{number:03d}"
    total = json.loads((folder / f"data/key/{name}.json").read_text(encoding="utf-8")).get("total", "")
    return folder / f"data/img/{name}.jpg", read_boxes(folder / f"data/box/{name}.csv"), total


def forge_receipts(folder: Path, ids: list[int], methods: list[str], genuine: Path, forged: Path, limit: int, seed: int) -> list[dict]:
    """Up to `limit` receipts, each as published and forged; a receipt with no amount on its own is skipped."""
    rows: list[dict] = []
    for i in ids:
        if len(rows) >= 2 * limit:
            break
        method = methods[len(rows) // 2 % len(methods)]
        source, boxes, total = load_receipt(folder, i)
        donor_path, donor_boxes, _ = load_receipt(folder, ids[(ids.index(i) + 3) % len(ids)])
        out = forged / f"receipt_{i:03d}__forged_{method}.jpg"
        try:
            edit = forge_image(source, boxes, total, (cv2.imread(str(donor_path)), donor_boxes), method, out, seed + i)
        except (ValueError, IndexError):
            continue
        copy = genuine / f"receipt_{i:03d}.jpg"
        shutil.copyfile(source, copy)
        rows += [
            {"file": f"{genuine.name}/{copy.name}", "label": "genuine", "source": "sroie", "path": f"data/img/{i:03d}.jpg"},
            {"file": f"{forged.name}/{out.name}", "label": "forged", "source": "sroie", "path": f"data/img/{i:03d}.jpg", "edit": edit.as_dict()},
        ]
    return rows


def finish(rows: list[dict], out: Path) -> list[dict]:
    for row in rows:
        url, commit, licence = SOURCES[row["source"]]
        row.update(repository=url, commit=commit, licence=licence, sha256=hashlib.sha256((out / row["file"]).read_bytes()).hexdigest())
    write_manifest(out / "manifest.json", rows)
    return rows


def build_receipts(out: Path, cache: Path, count: int = 24) -> list[dict]:
    """The second test set: receipts only, made after the first evaluation and never used to change anything."""
    for folder in (out / "genuine", out / "forged"):
        folder.mkdir(parents=True, exist_ok=True)
    ids = range(300, 421)
    folder = checkout("sroie", cache, receipt_files(ids))
    return finish(forge_receipts(folder, list(ids), RECEIPT_METHODS, out / "genuine", out / "forged", count, 3000), out)


def build(out: Path, cache: Path) -> list[dict]:
    genuine, forged = out / "genuine", out / "forged"
    for folder in (genuine, forged):
        folder.mkdir(parents=True, exist_ok=True)
    rows: list[dict] = []
    for name in ("invoice2data", "zugferd"):
        checkout(name, cache, [p for s, p, *_ in PDFS if s == name])
    for n, (source, path, method, kind) in enumerate(PDFS):
        origin = cache / source / path
        copy, fake = genuine / origin.name, forged / f"{origin.stem}__forged_{method}_{kind}.pdf"
        shutil.copyfile(origin, copy)
        edit = forge_pdf(origin, method, kind, fake, 1000 + n)
        rows += [
            {"file": f"genuine/{copy.name}", "label": "genuine", "source": source, "path": path},
            {"file": f"forged/{fake.name}", "label": "forged", "source": source, "path": path, "edit": {**edit.as_dict(), "value": kind}},
        ]
    ids = range(0, 26)
    folder = checkout("sroie", cache, receipt_files(ids))
    rows += forge_receipts(folder, list(ids), RECEIPT_METHODS, genuine, forged, RECEIPTS, 2000)
    return finish(rows, out)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--cache", type=Path, default=Path.home() / ".cache" / "verix-invoices")
    parser.add_argument("--second", action="store_true", help="make the second test set (24 more receipts) instead")
    args = parser.parse_args()
    made = (build_receipts if args.second else build)(args.out, args.cache)
    print(f"{sum(r['label'] == 'genuine' for r in made)} genuine and {sum(r['label'] == 'forged' for r in made)} forged files in {args.out}")
