"""ensure_derived: per-field state, summary, outcome and validations."""

from datetime import date

import pytest

from app.derived import ensure_derived
from app.pipeline import process_document
from app.samples import render_sample
from app.schema import (
    Attempt, DocumentResult, FieldRecord, FieldStatus, Review, RuleResult, Suggestion,
)

TODAY = date(2026, 1, 1)
NOW = "2026-01-01T00:00:00Z"


def verified(field, value="X1"):
    return FieldRecord(field=field, original_value=value, final_value=value,
                       status=FieldStatus.VERIFIED, verification="rule passed")


def needs_review(field, value=None, **kw):
    return FieldRecord(field=field, original_value=value, final_value=None,
                       status=FieldStatus.NEEDS_REVIEW, **kw)


def doc(fields, **kw):
    return DocumentResult(id="a" * 32, filename="f.png", fields=fields, rule_results=[], **kw)


def states(result):
    return {f.field: f.state for f in result.fields}


def suggestion(value="1"):
    return Suggestion(value=value, method="format_correction", validation="not_checked",
                      basis="O replaced by 0", at=NOW)


# ----------------------------------------------------------------------------- state mapping
def test_every_state_is_mapped():
    recovered = FieldRecord(
        field="tax", original_value="3,B14", final_value="3,814", status=FieldStatus.RECOVERED_VERIFIED,
        verification="totals ok",
        recovery_history=[Attempt(attempt=1, method="ocr", result="3,B14", confidence=0.4),
                          Attempt(attempt=2, method="enhance_reocr", result="3,814", confidence=0.9)],
    )
    result = doc([
        verified("total"),
        recovered,
        needs_review("gstin", "27AAPFU0939F1ZO", suggestion=suggestion("27AAPFU0939F1Z0")),
        needs_review("subtotal", "21,1?6"),
        needs_review("date", "01/01/2025", review=Review(decision="confirmed", value="01/01/2025", at=NOW)),
        needs_review("customer_name", "Acme",
                     review=Review(decision="corrected", value="Acme Ltd", at=NOW)),
        needs_review("invoice_number", "INV-1",
                     review=Review(decision="accepted_suggestion", value="INV-12", at=NOW,
                                   previous_value="INV-1")),
    ])
    out = ensure_derived(result, TODAY)
    assert states(out) == {
        "total": "verified", "tax": "recovered", "gstin": "pending_verification",
        "subtotal": "needs_review", "date": "human_reviewed", "customer_name": "human_reviewed",
        "invoice_number": "human_reviewed",
    }


def test_a_rejected_review_is_state_rejected_and_wins_over_a_suggestion():
    f = needs_review("gstin", "27AAPFU0939F1ZO", suggestion=suggestion("27AAPFU0939F1Z0"),
                     review=Review(decision="rejected", value="27AAPFU0939F1ZO", at=NOW))
    out = ensure_derived(doc([verified("total"), f]), TODAY)
    assert states(out)["gstin"] == "rejected"


def test_not_processed_when_nothing_at_all_was_read():
    out = ensure_derived(doc([needs_review("total"), needs_review("date")]), TODAY)
    assert set(states(out).values()) == {"not_processed"}
    assert out.outcome == "not_processed"
    assert out.summary.not_processed == 2


def test_one_missing_field_among_read_ones_is_needs_review_not_not_processed():
    out = ensure_derived(doc([verified("total"), needs_review("date")]), TODAY)
    assert states(out)["date"] == "needs_review"


def test_a_reviewed_field_in_an_unreadable_page_is_human_reviewed():
    f = needs_review("total", review=Review(decision="corrected", value="10.00", at=NOW))
    out = ensure_derived(doc([f, needs_review("date")]), TODAY)
    assert states(out) == {"total": "human_reviewed", "date": "not_processed"}


# ----------------------------------------------------------------------------- summary and outcome
def test_summary_counts():
    recovered = FieldRecord(
        field="tax", original_value="3,B14", final_value="3,814", status=FieldStatus.RECOVERED_VERIFIED,
        verification="ok",
        recovery_history=[Attempt(attempt=1, method="ocr", result="3,B14", confidence=0.4),
                          Attempt(attempt=2, method="enhance_reocr", result="3,B14", confidence=0.5),
                          Attempt(attempt=3, method="alt_ocr", result="3,814", confidence=0.9)],
    )
    result = doc([
        verified("total"), recovered, needs_review("subtotal", "1"),
        needs_review("gstin", "x", suggestion=suggestion("y")),
        needs_review("date", "d", review=Review(decision="confirmed", value="d", at=NOW)),
        needs_review("customer_name", "c", review=Review(decision="rejected", value="c", at=NOW)),
    ])
    s = ensure_derived(result, TODAY).summary
    assert (s.fields, s.verified, s.recovered, s.pending_verification, s.needs_review,
            s.human_reviewed, s.rejected, s.not_processed) == (6, 1, 1, 1, 1, 1, 1, 0)
    assert s.recovery_attempts == 2  # attempts after the original read
    assert s.validations_failed == sum(v.status == "failed" for v in ensure_derived(result, TODAY).validations)


@pytest.mark.parametrize("fields,expected", [
    ([verified("total"), verified("date")], "verified"),
    ([needs_review("total", "1")], "needs_review"),
    ([verified("total"), needs_review("date", "d", suggestion=suggestion())], "needs_review"),
    ([verified("total"), needs_review("date", "d", review=Review(decision="corrected", value="e", at=NOW))],
     "needs_review"),
    ([verified("total"), needs_review("date", "d", review=Review(decision="rejected", value="d", at=NOW))],
     "needs_review"),
])
def test_outcome(fields, expected):
    assert ensure_derived(doc(fields), TODAY).outcome == expected


def test_outcome_recovered_when_only_recovered_and_verified():
    rec = FieldRecord(
        field="tax", original_value="a", final_value="b", status=FieldStatus.RECOVERED_VERIFIED,
        verification="ok", recovery_history=[Attempt(attempt=1, method="ocr", result="a", confidence=0.3)],
    )
    assert ensure_derived(doc([verified("total"), rec]), TODAY).outcome == "recovered"


# ----------------------------------------------------------------------------- purity
def test_ensure_derived_returns_a_copy_and_is_idempotent():
    original = doc([verified("total")])
    out = ensure_derived(original, TODAY)
    assert original.fields[0].state is None and original.summary is None
    assert out is not original and out.fields[0].state == "verified"
    assert ensure_derived(out, TODAY) == out


# ----------------------------------------------------------------------------- validations on samples
@pytest.fixture(scope="module")
def sample_results(tmp_path_factory):
    out = {}
    for name in ("clean", "wrong_total", "bad_gstin", "missing_total"):
        path = tmp_path_factory.mktemp(name) / f"{name}.png"
        path.write_bytes(render_sample(name))
        out[name] = process_document(path, today=date(2026, 1, 1))
    return out


def vmap(result):
    return {v.rule: v for v in result.validations}


RULES = ["totals", "gst_rate", "date", "gstin", "required", "invoice_number"]


def test_clean_invoice_passes_every_validation(sample_results):
    r = sample_results["clean"]
    v = vmap(r)
    assert list(v) == RULES
    assert {x.status for x in v.values()} == {"passed"}
    assert r.outcome in ("verified", "recovered")
    assert v["totals"].actual == {"subtotal": "Rs. 21,186.00", "tax": "Rs. 3,814.00", "total": "Rs. 25,000.00"}
    assert v["totals"].expected and v["totals"].reason and v["totals"].suggestion
    assert v["gst_rate"].severity == "warning"
    assert v["required"].severity == "error"
    assert r.summary.validations_failed == 0


def test_wrong_total_explains_what_was_expected_and_read(sample_results):
    r = sample_results["wrong_total"]
    t = vmap(r)["totals"]
    assert t.status == "failed" and t.severity == "error"
    assert t.fields == ["subtotal", "tax", "total"]
    assert t.actual["total"] == "Rs. 26,000.00"
    assert "25000" in t.reason and "26000" in t.reason
    assert t.suggestion
    assert r.outcome == "needs_review"
    assert r.summary.validations_failed >= 1
    assert all(f.final_value is None for f in r.fields if f.field in ("subtotal", "tax", "total"))


def test_bad_gstin_fails_the_gstin_validation(sample_results):
    g = vmap(sample_results["bad_gstin"])["gstin"]
    assert g.status == "failed" and "check character" in g.reason
    assert g.actual["gstin"] and g.expected


def test_missing_total_fails_totals_and_required_without_inventing_a_value(sample_results):
    r = sample_results["missing_total"]
    v = vmap(r)
    assert v["totals"].status == "failed"
    assert v["totals"].actual["total"] is None
    assert "total" in v["totals"].reason
    assert v["required"].status == "failed" and v["required"].actual["total"] is None
    total = next(f for f in r.fields if f.field == "total")
    assert total.final_value is None and total.status == FieldStatus.NEEDS_REVIEW
    assert total.confidence is None
    assert total.state == "needs_review"


def test_attempted_lists_the_recovery_methods_tried(sample_results):
    t = vmap(sample_results["wrong_total"])["totals"]
    methods = {a.method for f in sample_results["wrong_total"].fields
               if f.field in ("subtotal", "tax", "total") for a in f.recovery_history[1:]}
    assert methods, "the wrong-total sample must have attempted a recovery"
    assert set(t.attempted) == methods
    assert vmap(sample_results["clean"])["totals"].attempted == []


def test_attempted_also_reads_recovery_events():
    from app.schema import RecoveryEvent
    ev = RecoveryEvent(id="e1", run=1, at=NOW, field="total", attempt=1, original_value="1",
                       detected_error="x", error_category="arithmetic_mismatch", diagnosis="d",
                       method="preprocess_contrast", recovered_value=None, confidence_before=None,
                       confidence_after=None, validation_result="failed", outcome="unsuccessful")
    r = ensure_derived(doc([verified("subtotal", "Rs. 1.00"), verified("tax", "Rs. 0.00"),
                            needs_review("total", "Rs. 5.00")], recovery_events=[ev]), TODAY)
    assert vmap(r)["totals"].attempted == ["preprocess_contrast"]
    assert r.summary.recovery_attempts == 1


# ----------------------------------------------------------------------------- configuration
def _simple():
    return doc([verified("subtotal", "Rs. 100.00"), verified("tax", "Rs. 18.00"),
                verified("total", "Rs. 118.00"), verified("date", "01/01/2025"),
                verified("invoice_number", "INV-0042"), verified("gstin", "27AAPFU0939F1ZV")])


def test_disabled_rule_is_not_applicable_never_passed():
    out = ensure_derived(_simple(), TODAY, rules_enabled={"totals"})
    v = vmap(out)
    assert v["totals"].status == "passed"
    for name in RULES[1:]:
        assert v[name].status == "not_applicable", name
        assert v[name].reason
    assert out.summary.validations_failed == 0


def test_rules_enabled_defaults_to_the_environment(monkeypatch):
    monkeypatch.setenv("VERIX_RULES", "date,gstin")
    v = vmap(ensure_derived(_simple(), TODAY))
    assert {k for k, x in v.items() if x.status != "not_applicable"} == {"date", "gstin"}


def test_required_fields_are_configurable(monkeypatch):
    r = doc([verified("total", "Rs. 1.00"), needs_review("gstin")])
    assert vmap(ensure_derived(r, TODAY))["required"].status == "failed"  # date, invoice_number missing
    monkeypatch.setenv("VERIX_REQUIRED_FIELDS", "total")
    required = vmap(ensure_derived(r, TODAY))["required"]
    assert required.status == "passed" and required.fields == ["total"]
    monkeypatch.setenv("VERIX_REQUIRED_FIELDS", "total,gstin")
    required = vmap(ensure_derived(r, TODAY))["required"]
    assert required.status == "failed" and required.fields == ["total", "gstin"]
    assert required.actual == {"total": "Rs. 1.00", "gstin": None}


@pytest.mark.parametrize("value,ok", [
    ("INV-2025-0042", True), ("AB1", True), ("AB", False), ("INVOICE", False),
    ("1" * 41, False), ("1" * 40, True),
])
def test_invoice_number_validation(value, ok):
    out = ensure_derived(doc([verified("invoice_number", value)]), TODAY)
    v = vmap(out)["invoice_number"]
    assert (v.status == "passed") is ok
    assert v.severity == "warning"


def test_required_and_invoice_number_never_verify_a_field():
    # a field that only has a reading and passes "required" / "invoice_number" stays needs_review
    r = doc([needs_review("invoice_number", "INV-0042"), needs_review("date", "01/01/2025")])
    out = ensure_derived(r, TODAY, rules_enabled={"required", "invoice_number"})
    assert all(f.status == FieldStatus.NEEDS_REVIEW and f.final_value is None for f in out.fields)
    assert vmap(out)["invoice_number"].status == "passed"


def test_gst_rate_failure_is_a_warning_hint_and_changes_no_field():
    r = doc([verified("subtotal", "Rs. 100.00"), verified("tax", "Rs. 3.00"), verified("total", "Rs. 103.00")])
    out = ensure_derived(r, TODAY)
    g = vmap(out)["gst_rate"]
    assert g.status == "failed" and g.severity == "warning"
    assert all(f.status == FieldStatus.VERIFIED for f in out.fields)
    assert out.outcome == "verified"


def test_existing_rule_results_are_not_touched():
    rr = RuleResult(name="totals", passed=True, detail="d", fields=["total"])
    r = doc([verified("total")])
    r.rule_results = [rr]
    assert ensure_derived(r, TODAY).rule_results == [rr]


# ----------------------------------------------------------------------------- failing_fields (who caused a failed check)
def failing(result):
    return {v.rule: v.failing_fields for v in result.validations}


def test_failing_fields_defaults_empty_and_old_rows_load():
    from app.schema import Validation

    v = Validation(rule="date", label="Date check", status="passed", severity="error", fields=["date"],
                   actual={"date": "01/01/2025"}, expected="x", reason="ok", suggestion="none")
    assert v.failing_fields == []


def test_passed_checks_have_no_failing_fields():
    fields = [verified("subtotal", "1,000.00"), verified("tax", "180.00"), verified("total", "1,180.00"),
              verified("date", "01/01/2025"), verified("invoice_number", "INV-001")]
    out = ensure_derived(doc(fields), TODAY)
    assert all(v.failing_fields == [] for v in out.validations if v.status == "passed")


def test_required_names_only_the_missing_fields():
    fields = [verified("invoice_number", "INV-001"), verified("date", "01/01/2025"), needs_review("total")]
    out = ensure_derived(doc(fields), TODAY, required_fields=("invoice_number", "date", "total"))
    assert failing(out)["required"] == ["total"]


def test_arithmetic_failure_names_all_three_amounts():
    fields = [verified("subtotal", "1,000.00"), verified("tax", "180.00"), needs_review("total", "1,500.00")]
    out = ensure_derived(doc(fields), TODAY)
    assert failing(out)["totals"] == ["subtotal", "tax", "total"]


def test_uncheckable_arithmetic_names_the_fields_that_could_not_be_read():
    fields = [verified("subtotal", "1,000.00"), verified("tax", "180.00"), needs_review("total")]
    out = ensure_derived(doc(fields), TODAY)
    assert failing(out)["totals"] == ["total"]
    assert failing(out)["gst_rate"] == []  # the rate check only needs subtotal and tax, which were read


def test_single_field_checks_name_that_field():
    fields = [needs_review("date", "31/02/2025"), needs_review("gstin", "27AAPFU0939F1ZO"),
              needs_review("invoice_number", "ABC")]
    got = failing(ensure_derived(doc(fields), TODAY))
    assert got["date"] == ["date"] and got["gstin"] == ["gstin"] and got["invoice_number"] == ["invoice_number"]
