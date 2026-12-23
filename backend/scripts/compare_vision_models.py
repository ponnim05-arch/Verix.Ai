"""Compare candidate vision models on blurred invoice totals.

Needs a real key in the environment (OPENROUTER_API_KEY, or NVIDIA_API_KEY with
--provider nvidia), so run it on your own computer:

    OPENROUTER_API_KEY=... python backend/scripts/compare_vision_models.py \
        --models qwen/qwen4-35b-a3b,moonshotai/kimi-k3.1-pro,google/gemini-4-hydrogen

Pick the model with the lowest wrong-answer rate first, then the highest match rate, then price.
For NVIDIA: NVIDIA_API_KEY=... python backend/scripts/compare_vision_models.py \
        --provider nvidia --models nvidia/nemotron-3.5-super-vl-120b-a12b

A wrong answer is worse than UNKNOWN (the rules check would still catch it, but a model that
admits it cannot read is safer).
"""

import argparse
import os
import sys
import tempfile
import time
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

from app.loader import load_first_page  # noqa: E402
from app.money import parse_amount  # noqa: E402
from app.vision import NvidiaVisionProvider, OpenRouterVisionProvider, classify_reply  # noqa: E402
from make_fixtures import LAYOUT, make_invoice  # noqa: E402

AMOUNTS = [
    ("21186", "3814"), ("98765.43", "17777.78"), ("1250", "225"), ("45000", "8100"),
    ("7399.50", "1331.91"), ("250000", "45000"), ("560", "100.80"), ("120450", "21681"),
    ("33333.33", "6000"), ("89999", "16199.82"),
]
PAD = 12


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    parser.add_argument("--provider", choices=["openrouter", "nvidia"], default="openrouter")
    parser.add_argument("--models", required=True, help="comma-separated model ids for that provider")
    parser.add_argument("--samples", type=int, default=10)
    parser.add_argument("--reasoning-effort", default="none", help="'omit' to leave it out")
    args = parser.parse_args()

    key_name = "NVIDIA_API_KEY" if args.provider == "nvidia" else "OPENROUTER_API_KEY"
    key = os.environ.get(key_name)
    if not key:
        print(f"{key_name} is not set. Export it and run again.", file=sys.stderr)
        return 2

    effort = None if args.reasoning_effort == "omit" else args.reasoning_effort
    samples = []
    with tempfile.TemporaryDirectory() as tmp:
        for i, (subtotal, tax) in enumerate(AMOUNTS[: args.samples]):
            path = Path(tmp) / f"s{i}.png"
            truth = make_invoice(path, subtotal=Decimal(subtotal), tax=Decimal(tax), blur_total=True)
            image = load_first_page(path).image
            x0, y0, x1, y1 = LAYOUT["total"]
            crop = image[max(y0 - PAD, 0) : y1 + PAD, max(x0 - PAD, 0) : x1 + PAD]
            samples.append((crop, parse_amount(truth["total"])))

    print(f"{'model':<34}{'match':>8}{'unknown':>9}{'wrong':>8}{'mean s':>9}")
    for model in args.models.split(","):
        if args.provider == "nvidia":
            provider = NvidiaVisionProvider(key, model=model)
        else:
            provider = OpenRouterVisionProvider(key, model=model, reasoning_effort=effort)
        counts = {"match": 0, "unknown": 0, "wrong": 0}
        problems: list[str] = []
        elapsed = 0.0
        for crop, expected in samples:
            started = time.monotonic()
            reply, problem = provider.read_region_ex(crop, "total")
            elapsed += time.monotonic() - started
            counts[classify_reply(expected, reply)] += 1
            if problem and problem not in problems:
                problems.append(problem)
        n = len(samples)
        print(
            f"{model:<34}{counts['match'] / n:>8.0%}{counts['unknown'] / n:>9.0%}"
            f"{counts['wrong'] / n:>8.0%}{elapsed / n:>9.2f}"
        )
        for problem in problems:  # a provider problem is not the same as "the model cannot read"
            print(f"  ! {model}: {problem}  (those samples are counted as unknown)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
