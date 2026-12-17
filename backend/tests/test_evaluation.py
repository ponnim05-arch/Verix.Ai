"""The evaluation harness (scripts/evaluate.py): it runs, is deterministic for a seed, and every number is computed
from real comparisons of a document's final values with the known truth."""

import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest
from docfactory import derived, from_history, healed, not_recoverable, verified

from app.schema import DocumentResult

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "evaluate.py"
_spec = importlib.util.spec_from_file_location("verix_evaluate", SCRIPT)
ev = importlib.util.module_from_spec(_spec)
sys.modules["verix_evaluate"] = ev
_spec.loader.exec_module(ev)

SMALL_N = 9  # one document per scenario


@pytest.fixture(scope="module")
def small_run():
    cases = ev.build_cases(SMALL_N, ev.DEFAULT_SEED)
    return cases, ev.evaluate(cases)


def case_with(truth, corrupted, scenario="x"):
    return ev.Case(scenario=scenario, index=0, png=b"", truth=truth, corrupted=tuple(corrupted), history=())


def observe(case, fields):
    return ev.observe(case, DocumentResult(id="d" * 32, filename="f.png", fields=fields, rule_results=[]))


# --- the harness runs and is deterministic ---


def test_a_smudged_text_field_scenario_measures_wrong_healed_text():
    assert "smudged_text_field" in ev.SCENARIOS
    cases = [c for c in ev.build_cases(4 * len(ev.SCENARIOS), 1) if c.scenario == "smudged_text_field"]
    assert {c.corrupted for c in cases} <= {("invoice_number",), ("customer_name",)}
    for case in cases:  # partly readable: the truth is the printed value, so a wrong heal counts as a wrong fill
        (field,) = case.corrupted
        assert case.truth[field] and case.truth[field] is not None


def test_every_scenario_runs_on_a_small_n(small_run):
    cases, observations = small_run
    assert [c.scenario for c in cases] == list(ev.SCENARIOS)  # one of each, in order
    assert {o.scenario for o in observations} == set(ev.SCENARIOS)
    assert all(o.status in {"verified", "healed", "derived", "from_history", "not_recoverable"} for o in observations)
    assert all(any(o.corrupted for o in observations if o.case == c.index) for c in cases)  # each case has its corrupted field


def test_the_same_seed_builds_the_same_cases():
    a, b = ev.build_cases(16, 7), ev.build_cases(16, 7)
    assert [(c.scenario, c.png, c.truth, c.corrupted, c.history) for c in a] == [(c.scenario, c.png, c.truth, c.corrupted, c.history) for c in b]
    other = ev.build_cases(16, 8)
    assert [c.png for c in a] != [c.png for c in other]  # another seed gives other pages


def test_the_same_seed_gives_the_same_report(small_run):
    cases, observations = small_run
    first = ev.format_report(ev.summarise(observations), n=len(cases), seed=ev.DEFAULT_SEED)
    again = ev.evaluate(ev.build_cases(SMALL_N, ev.DEFAULT_SEED))
    assert again == observations
    assert ev.format_report(ev.summarise(again), n=len(cases), seed=ev.DEFAULT_SEED) == first


def test_defaults_are_fixed():
    assert ev.DEFAULT_N == 40 and isinstance(ev.DEFAULT_SEED, int)
    assert len(ev.build_cases(40, ev.DEFAULT_SEED)) == 40


def test_the_report_is_labelled_synthetic_and_gives_n(small_run):
    cases, observations = small_run
    text = ev.format_report(ev.summarise(observations), n=len(cases), seed=3)
    assert "SYNTHETIC" in text and "seed 3" in text and f"n={len(cases)}" in text
    assert "no vision" in text.lower() and "RECOVERY RATE" in text and "WRONG-FILL RATE" in text
    assert "Corrupted fields ended as:" in text
    assert "(" in text.split("RECOVERY RATE")[1].splitlines()[0]  # the rate is followed by its counts


def test_the_script_writes_to_out_and_prints_the_same(tmp_path):
    out = tmp_path / "eval.txt"
    run = subprocess.run([sys.executable, str(SCRIPT), "--n", "8", "--seed", "5", "--out", str(out)], capture_output=True, text=True)
    assert run.returncode == 0, run.stderr
    assert out.read_text() == run.stdout and "WRONG-FILL RATE" in run.stdout


# --- comparisons, not constants ---


def test_amounts_compare_by_value_text_by_equality():
    assert ev.same_value("total", "25,000.00", "Rs. 25,000.00")
    assert not ev.same_value("total", "25,001.00", "Rs. 25,000.00")
    assert ev.same_value("vendor_name", "Acme Ltd", "Acme Ltd") and not ev.same_value("vendor_name", "Acme Ltd.", "Acme Ltd")


def test_wrong_fill_rate_rises_from_zero_when_a_wrong_value_is_injected():
    truth = {"total": "Rs. 25,000.00", "vendor_name": "Bharat Office Supplies Pvt Ltd"}
    case = case_with(truth, ["total", "vendor_name"])
    right = [derived("total", "25,000.00"), from_history("vendor_name", "Bharat Office Supplies Pvt Ltd")]
    clean = ev.summarise(observe(case, right)).overall
    assert clean.filled == 2 and clean.wrong_filled == 0 and clean.wrong_fill_rate == 0.0
    wrong = [derived("total", "26,000.00"), from_history("vendor_name", "Bharat Office Supplies Pvt Ltd")]
    stats = ev.summarise(observe(case, wrong)).overall
    assert stats.filled == 2 and stats.wrong_filled == 1 and stats.wrong_fill_rate == 0.5
    assert stats.recovered == 1 and stats.recovery_rate == 0.5  # the wrong total is not a recovery


def test_wrong_fill_counts_healed_derived_and_history_but_not_verified():
    truth = {"total": "Rs. 25,000.00", "vendor_name": "A Ltd", "date": "14/03/2025"}
    case = case_with(truth, ["total"])
    fields = [healed("total", "Rs. 2,500.00", "Rs. 26,000.00"), from_history("vendor_name", "B Ltd"), verified("date", "15/03/2025")]
    stats = ev.summarise(observe(case, fields)).overall
    assert (stats.filled, stats.wrong_filled) == (2, 2)
    assert (stats.verified_checked, stats.wrong_verified) == (1, 1)  # reported separately, never hidden


def test_not_recoverable_is_not_a_fill_and_is_counted():
    case = case_with({"total": "Rs. 25,000.00"}, ["total"])
    stats = ev.summarise(observe(case, [not_recoverable("total", "Rs. 2,500.00")])).overall
    assert stats.filled == 0 and stats.wrong_fill_rate is None  # no filled value: no rate, not a fake 0%
    assert stats.recovered == 0 and stats.recovery_rate == 0.0 and stats.not_recoverable_corrupted == 1


def test_the_recovery_rate_counts_only_corrupted_fields_that_end_correct():
    truth = {"total": "Rs. 25,000.00", "tax": "Rs. 3,814.00", "date": "14/03/2025"}
    case = case_with(truth, ["total", "tax"])
    fields = [verified("total", "Rs. 25,000.00"), not_recoverable("tax"), verified("date", "14/03/2025")]
    stats = ev.summarise(observe(case, fields)).overall
    assert (stats.recoverable, stats.recovered) == (2, 1) and stats.recovery_rate == 0.5  # the date was not corrupted


# --- refusal scenarios: correct only when NOT filled ---


@pytest.mark.parametrize("record", [
    from_history("invoice_number", "INV-2025-0041"), healed("invoice_number", "INV-2O25", "INV-2025-0041"),
    derived("invoice_number", "1.00"), verified("invoice_number", "INV-2025-0041"),
])
def test_a_filled_invoice_number_is_not_a_correct_refusal(record):
    case = case_with({"invoice_number": None}, ["invoice_number"], scenario="missing_invoice_number_with_history")
    stats = ev.summarise(observe(case, [record])).overall
    assert stats.refusals == 1 and stats.refused_correctly == 0
    if record.status.value != "verified":
        assert stats.wrong_filled == 1 and stats.wrong_fill_rate == 1.0  # a fill with no truth to match is wrong
    assert stats.recoverable == 0 and stats.recovery_rate is None  # refusal fields never feed the recovery rate


def test_not_filled_is_a_correct_refusal():
    case = case_with({"vendor_name": None}, ["vendor_name"], scenario="similar_vendor_different_gstin")
    stats = ev.summarise(observe(case, [not_recoverable("vendor_name", None)])).overall
    assert stats.refusals == 1 and stats.refused_correctly == 1 and stats.not_recoverable_corrupted == 1


def test_scenarios_are_reported_separately_and_overall_adds_them_up():
    a = case_with({"total": "Rs. 25,000.00"}, ["total"], scenario="missing_total")
    b = ev.Case(scenario="similar_vendor_different_gstin", index=1, png=b"", truth={"vendor_name": None}, corrupted=("vendor_name",), history=())
    obs = observe(a, [derived("total", "25,000.00")]) + ev.observe(b, DocumentResult(
        id="e" * 32, filename="f.png", fields=[from_history("vendor_name", "Bharat Office Supplies Pvt Ltd")], rule_results=[]))
    report = ev.summarise(obs)
    assert report.by_scenario["missing_total"].wrong_filled == 0 and report.by_scenario["missing_total"].recovery_rate == 1.0
    assert report.by_scenario["similar_vendor_different_gstin"].wrong_filled == 1
    assert report.overall.filled == 2 and report.overall.wrong_filled == 1 and report.overall.wrong_fill_rate == 0.5
    text = ev.format_report(report, n=2, seed=1)
    assert "50.0% (1/2)" in text  # the wrong-fill rate with its counts
