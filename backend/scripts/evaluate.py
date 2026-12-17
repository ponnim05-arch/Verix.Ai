"""Evaluate autonomous healing on SYNTHETIC corrupted invoices with known ground truth.

    cd backend && python scripts/evaluate.py [--n 40] [--seed 2026] [--out path]

Each seeded variant is a generated invoice (samples.make_variant) with one corruption: a blurred digit in the
total, a missing total, a missing tax, a missing vendor name or GSTIN (with earlier documents of the same vendor
as history), a wrong digit in the total, a similar vendor with a DIFFERENT GSTIN, and a missing invoice number
with history, and a partly readable smudged invoice number or customer name (no rule checks those). The ground truth of every field is known, so every number below comes from comparing a final value
with that truth. Runs in process: pipeline + healing loop + history lookup, no network and no vision key (the
vision strategy is skipped and says so). Nothing here is a claim about real documents.
"""

import argparse
import random
import sys
import tempfile
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from io import BytesIO
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import pytesseract  # noqa: E402
from PIL import Image, ImageFilter  # noqa: E402

from app import samples  # noqa: E402
from app.heal import HealLimits  # noqa: E402
from app.history import HistoryDoc  # noqa: E402
from app.money import parse_amount  # noqa: E402
from app.pipeline import run_document  # noqa: E402
from app.rules import gstin_check_char  # noqa: E402
from app.schema import DocumentResult, FieldStatus  # noqa: E402

DEFAULT_N = 40
DEFAULT_SEED = 2026
TODAY = date(2026, 6, 30)  # fixed, so the date rule judges the same way on every run
SCENARIOS = (
    "blurred_digit", "missing_total", "missing_tax", "missing_vendor_name", "missing_gstin",
    "wrong_digit_total", "similar_vendor_different_gstin", "missing_invoice_number_with_history", "smudged_text_field",
)
DESCRIPTIONS = {
    "blurred_digit": "one digit of the total is blurred; the true total is the printed one",
    "missing_total": "the Total line is not on the page; the true total is subtotal + tax",
    "missing_tax": "the GST amount line is not on the page; the true tax is 18% of the subtotal",
    "missing_vendor_name": "the vendor name is absent or smudged beyond reading; earlier documents carry it",
    "missing_gstin": "the GSTIN is absent or smudged beyond reading; earlier documents carry it",
    "wrong_digit_total": "one digit of the printed total is wrong; the true total is subtotal + tax",
    "similar_vendor_different_gstin": "REFUSAL: a similar vendor with another GSTIN is in history; nothing may be filled",
    "missing_invoice_number_with_history": "REFUSAL: the invoice number is unreadable; history has other numbers; it must not be filled",
    "smudged_text_field": "the invoice number or customer name is smudged at radius 3-5 (partly readable); a heal must be exact",
}
OK_STATUSES = frozenset({"verified", "healed", "derived", "from_history"})
FILLED_STATUSES = frozenset({"healed", "derived", "from_history"})
CUSTOMERS = ("Acme Traders Pvt Ltd", "Greenfield Agro Ltd", "Sharma and Sons", "Patel Hardware Co", "Kumar Textiles Pvt Ltd")
SIMILAR_NAME = "Bharat Office Supplier Pvt Ltd"  # one letter from the real vendor name
UNREADABLE = 8  # a smudge radius at which Tesseract reads nothing usable


def other_gstin() -> str:
    base = "27BBPFU0939F1Z"
    return base + gstin_check_char(base)


@dataclass(frozen=True)
class Case:
    """One corrupted document. `truth[field]` is the correct value, or None when NOTHING may be filled for it
    (a refusal case). `history` are the pages of earlier documents of the same vendor, newest first."""

    scenario: str
    index: int
    png: bytes
    truth: dict[str, str | None]
    corrupted: tuple[str, ...]
    history: tuple[bytes, ...]


@dataclass(frozen=True)
class Obs:
    """What one field of one document ended as, next to its truth."""

    scenario: str
    case: int
    field: str
    status: str
    final: str | None
    truth: str | None
    corrupted: bool


def same_value(field: str, value: str, truth: str) -> bool:
    """Amounts compare by value ("25,000.00" is "Rs. 25,000.00"), everything else by exact text."""
    if field in ("subtotal", "tax", "total", "discount", "shipping"):
        a, b = parse_amount(value), parse_amount(truth)
        if a is not None and b is not None:
            return a == b
    return value == truth


# --------------------------------------------------------------------------------------------- building cases

def _money(amount: Decimal) -> str:
    return samples._money(amount)


def _amounts(rng: random.Random) -> tuple[dict[str, str], dict[str, Decimal]]:
    subtotal = Decimal(rng.randint(100_000, 24_000_000)) / 100
    tax = (subtotal * Decimal("0.18")).quantize(Decimal("0.01"), ROUND_HALF_UP)
    texts = {
        "invoice_number": f"INV-2025-{rng.randint(1, 9999):04d}",
        "date": f"{rng.randint(1, 28):02d}/{rng.randint(1, 12):02d}/2025",
        "customer_name": rng.choice(CUSTOMERS),
        "subtotal": _money(subtotal), "tax": _money(tax), "total": _money(subtotal + tax),
    }
    return texts, {"subtotal": subtotal, "tax": tax, "total": subtotal + tax}


def _blur_digit(png: bytes, total_text: str, rng: random.Random) -> bytes:
    """Smudge ONE character of the printed total (a digit), leaving the rest of the page sharp."""
    y = next(row_y for field, _, row_y in samples.ROWS if field == "total")
    font = samples._font(44)
    index = rng.choice([i for i, c in enumerate(total_text) if c.isdigit()])
    x0 = samples.VALUE_X + font.getlength(total_text[:index])
    x1 = samples.VALUE_X + font.getlength(total_text[: index + 1])
    box = (int(x0) - 2, y - 6, int(x1) + 3, y + 44 + 14)
    with Image.open(BytesIO(png)) as image:
        page = image.convert("RGB")
    page.paste(page.crop(box).filter(ImageFilter.GaussianBlur(rng.choice((3, 4, 5, 6)))), box[:2])
    return samples._png(page)


def _wrong_digit(total_text: str, rng: random.Random) -> str:
    """The total text with one digit of the whole-rupee part changed (never the paise)."""
    point = total_text.rindex(".")
    digits = [i for i, c in enumerate(total_text[:point]) if c.isdigit()]
    index = rng.choice(digits)
    digit = rng.choice([d for d in "0123456789" if d != total_text[index] and not (index == digits[0] and d == "0")])
    return total_text[:index] + digit + total_text[index + 1:]


def _history_pages(rng: random.Random, count: int) -> tuple[bytes, ...]:
    return tuple(samples.make_variant("clean", texts=_amounts(rng)[0])[0] for _ in range(count))


def _build(scenario: str, index: int, rng: random.Random) -> Case:
    texts, amounts = _amounts(rng)
    true_total = _money(amounts["total"])
    omit: tuple[str, ...] = ()
    smudge: tuple[str, ...] = ()
    history = 0
    corrupted: tuple[str, ...]
    overrides: dict[str, str | None] = {}
    blur_digit = False
    radius = UNREADABLE
    if scenario == "blurred_digit":
        corrupted, blur_digit = ("total",), True
    elif scenario == "missing_total":
        corrupted, omit = ("total",), ("total",)
    elif scenario == "missing_tax":
        corrupted, omit = ("tax",), ("tax",)
    elif scenario == "missing_vendor_name":
        corrupted, history = ("vendor_name",), rng.choice((1, 2))
        omit, smudge = rng.choice(((("vendor_name",), ()), ((), ("vendor_name",))))
        overrides["vendor_name"] = samples.VENDOR_NAME
    elif scenario == "missing_gstin":
        corrupted, history = ("gstin",), 2
        omit, smudge = rng.choice(((("gstin",), ()), ((), ("gstin",))))
        overrides["gstin"] = samples.VALID_GSTIN
    elif scenario == "wrong_digit_total":
        corrupted = ("total",)
        texts["total"] = _wrong_digit(true_total, rng)
    elif scenario == "similar_vendor_different_gstin":
        history = 2
        variant = rng.choice("ABC")
        if variant == "A":  # unreadable name, but this document's GSTIN is another company's
            corrupted, smudge = ("vendor_name",), ("vendor_name",)
            texts["gstin"] = other_gstin()
            overrides["vendor_name"] = None
        elif variant == "B":  # a name one letter off the history vendor, GSTIN unreadable
            corrupted, omit = ("gstin",), ("gstin",)
            texts["vendor_name"] = SIMILAR_NAME
            overrides["gstin"] = None
        else:  # the same name, another GSTIN, and the customer is missing
            corrupted, omit = ("customer_name",), ("customer_name",)
            texts["gstin"] = other_gstin()
            overrides["customer_name"] = None
    elif scenario == "smudged_text_field":  # no rule checks these: only the text gate stands between a smudge and a value
        corrupted = smudge = (rng.choice(("invoice_number", "customer_name")),)
        radius = rng.choice((3, 4, 5))
    else:  # missing_invoice_number_with_history
        corrupted, history = ("invoice_number",), 2
        omit, smudge = rng.choice(((("invoice_number",), ()), ((), ("invoice_number",))))
        overrides["invoice_number"] = None
    png, truth = samples.make_variant("clean", texts=texts, omit=omit, smudge=smudge, smudge_radius=radius)
    if blur_digit:
        png = _blur_digit(png, texts["total"], rng)
    truth = {**truth, **overrides}
    if scenario in ("missing_total", "wrong_digit_total"):
        truth["total"] = true_total  # what the page SHOULD say, whatever it prints
    if scenario == "missing_tax":
        truth["tax"] = _money(amounts["tax"])
    return Case(scenario, index, png, truth, corrupted, _history_pages(rng, history))


def build_cases(n: int, seed: int) -> list[Case]:
    """`n` cases, the scenarios in rotation, every random choice from one seeded generator."""
    rng = random.Random(seed)
    return [_build(SCENARIOS[i % len(SCENARIOS)], i, rng) for i in range(n)]


# ------------------------------------------------------------------------------------------------- running

def _run(png: bytes, history: list[HistoryDoc], directory: Path, name: str) -> DocumentResult:
    path = directory / name
    path.write_bytes(png)
    result, _ = run_document(path, vision=None, history=history, limits=HealLimits(), today=TODAY)
    return result


def _history_doc(doc_id: str, result: DocumentResult) -> HistoryDoc:
    """Only `verified` fields of an earlier document are evidence (the same filter as history.load_history)."""
    return HistoryDoc(doc_id, {
        r.field: r.final_value for r in result.fields
        if r.status == FieldStatus.VERIFIED and r.final_value and r.final_value.strip()
    })


def observe(case: Case, result: DocumentResult) -> list[Obs]:
    """Every field record of the result next to its truth (a corrupted field with no record is `absent`)."""
    records = {r.field: r for r in result.fields}
    obs = [
        Obs(case.scenario, case.index, r.field, r.status.value, r.final_value, case.truth.get(r.field), r.field in case.corrupted)
        for r in result.fields
    ]
    obs += [
        Obs(case.scenario, case.index, f, "absent", None, case.truth.get(f), True) for f in case.corrupted if f not in records
    ]
    return obs


def evaluate(cases: list[Case]) -> list[Obs]:
    observations: list[Obs] = []
    with tempfile.TemporaryDirectory() as tmp:
        directory = Path(tmp)
        for case in cases:
            history = [
                _history_doc(f"hist-{case.index}-{k}", _run(page, [], directory, f"hist-{case.index}-{k}.png"))
                for k, page in enumerate(case.history)
            ]
            observations += observe(case, _run(case.png, history, directory, f"case-{case.index}.png"))
    return observations


# ------------------------------------------------------------------------------------------------ the numbers

@dataclass(frozen=True)
class Stats:
    docs: int = 0
    corrupted: int = 0  # corrupted fields in all cases
    recoverable: int = 0  # ... whose truth is a value
    recovered: int = 0  # ... that ended verified/healed/derived/from_history with exactly that value
    refusals: int = 0  # corrupted fields whose truth is "do not fill"
    refused_correctly: int = 0  # ... that ended not_recoverable with no value
    not_recoverable_corrupted: int = 0
    collateral_not_recoverable: int = 0  # not_recoverable fields that were not corrupted
    filled: int = 0  # final values with status healed/derived/from_history, any field
    wrong_filled: int = 0  # ... that differ from the truth (no truth counts as a difference)
    verified_checked: int = 0  # verified values, any field
    wrong_verified: int = 0  # ... that differ from the truth
    ended: tuple[tuple[str, int], ...] = ()  # how the corrupted fields ended: (status, count)

    @property
    def recovery_rate(self) -> float | None:
        return self.recovered / self.recoverable if self.recoverable else None

    @property
    def wrong_fill_rate(self) -> float | None:
        return self.wrong_filled / self.filled if self.filled else None


@dataclass(frozen=True)
class Report:
    overall: Stats
    by_scenario: dict[str, Stats]
    wrong: tuple[Obs, ...]  # every wrong fill and every wrong verified value, for the record


def _correct(o: Obs) -> bool:
    return o.final is not None and o.truth is not None and same_value(o.field, o.final, o.truth)


def _stats(obs: list[Obs]) -> Stats:
    s: dict = {k: 0 for k in Stats.__dataclass_fields__ if k != "ended"}
    s["docs"] = len({(o.scenario, o.case) for o in obs})
    for o in obs:
        if o.corrupted:
            s["corrupted"] += 1
            if o.truth is None:
                s["refusals"] += 1
                s["refused_correctly"] += o.status == "not_recoverable" and o.final is None
            else:
                s["recoverable"] += 1
                s["recovered"] += o.status in OK_STATUSES and _correct(o)
            s["not_recoverable_corrupted"] += o.status == "not_recoverable"
        elif o.status == "not_recoverable":
            s["collateral_not_recoverable"] += 1
        if o.status in FILLED_STATUSES and o.final is not None:
            s["filled"] += 1
            s["wrong_filled"] += not _correct(o)
        if o.status == "verified" and o.final is not None:
            s["verified_checked"] += 1
            s["wrong_verified"] += not _correct(o)
    statuses = [o.status for o in obs if o.corrupted]
    return Stats(**s, ended=tuple((status, statuses.count(status)) for status in sorted(set(statuses))))


def summarise(obs: list[Obs]) -> Report:
    wrong = tuple(
        o for o in obs
        if o.final is not None and o.status in (FILLED_STATUSES | {"verified"}) and not _correct(o)
    )
    return Report(_stats(obs), {name: _stats([o for o in obs if o.scenario == name]) for name in SCENARIOS if any(o.scenario == name for o in obs)}, wrong)


# ------------------------------------------------------------------------------------------------- output

def _rate(count: int, total: int) -> str:
    return f"{100 * count / total:.1f}% ({count}/{total})" if total else f"n/a ({count}/{total})"


def _ended(s: Stats) -> str:
    return ", ".join(f"{status} {count}" for status, count in s.ended) or "none"


def _tesseract() -> str:
    try:
        return str(pytesseract.get_tesseract_version())
    except Exception:
        return "unknown"


def format_report(report: Report, *, n: int, seed: int) -> str:
    o = report.overall
    lines = [
        "VERIX autonomous-healing evaluation",
        f"SYNTHETIC DATA: {n} generated invoices (n={n}), seed {seed}, one seeded corruption each with known ground truth.",
        f"Pipeline: Tesseract {_tesseract()} OCR on page 1 of a PNG, the healing loop and history lookup, in process.",
        "No vision model (no key, no network: the vision strategy is skipped), no PDF text layer, one synthetic vendor.",
        "Nothing here measures real documents.",
        "",
        "OVERALL",
        f"RECOVERY RATE: {_rate(o.recovered, o.recoverable)} of corrupted fields (n={o.recoverable}) ended with the correct value"
        " via verified/healed/derived/from_history",
        f"WRONG-FILL RATE: {_rate(o.wrong_filled, o.filled)} of filled values (n={o.filled}) healed/derived/from_history differ from the truth",
        f"Correct refusals: {o.refused_correctly}/{o.refusals} corrupted fields that must not be filled ended not_recoverable (n={o.refusals})",
        f"not_recoverable: {o.not_recoverable_corrupted} corrupted fields, {o.collateral_not_recoverable} other fields",
        f"Corrupted fields ended as: {_ended(o)}",
        f"Verified values that differ from the truth: {_rate(o.wrong_verified, o.verified_checked)} (n={o.verified_checked}), reported separately",
        "",
        "PER SCENARIO",
    ]
    for name, s in report.by_scenario.items():
        lines += [
            f"{name} (n={s.docs} documents): {DESCRIPTIONS[name]}",
            f"  recovery rate:   {_rate(s.recovered, s.recoverable)}",
            f"  wrong-fill rate: {_rate(s.wrong_filled, s.filled)}",
            f"  corrupted fields ended as: {_ended(s)}",
            f"  correct refusals: {s.refused_correctly}/{s.refusals}; not_recoverable: {s.not_recoverable_corrupted} corrupted,"
            f" {s.collateral_not_recoverable} other; wrong verified values: {s.wrong_verified}/{s.verified_checked}",
        ]
    lines += ["", "WRONG VALUES (filled or verified, differing from the truth)"]
    lines += [
        f"  {w.scenario} #{w.case} {w.field} [{w.status}]: got {w.final!r}, truth {w.truth!r}" for w in report.wrong
    ] or ["  none"]
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    parser.add_argument("--n", type=int, default=DEFAULT_N, help=f"documents (default {DEFAULT_N})")
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED, help=f"random seed (default {DEFAULT_SEED})")
    parser.add_argument("--out", help="also write the report to this path")
    args = parser.parse_args(argv)
    if args.n < 1:
        parser.error("--n must be at least 1")
    cases = build_cases(args.n, args.seed)
    text = format_report(summarise(evaluate(cases)), n=len(cases), seed=args.seed)
    sys.stdout.write(text)
    if args.out:
        Path(args.out).write_text(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
