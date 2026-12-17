"""ensure_derived: summary, outcome and validations."""

from datetime import date

import pytest

from app.derived import ensure_derived
from app.heal import HealLimits
from app.pipeline import process_document, run_document
from app.samples import render_sample
from app.schema import (
    Attempt, DocumentResult, Evidence, FieldRecord, FieldStatus, RuleResult,
)

TODAY = date(2026, 1, 1)
NOW = "2026-01-01T00:00:00Z"


def verified(field, value="X1"):
    return FieldRecord(field=field, original_value=value, final_value=value,
                       status=FieldStatus.VERIFIED, method="ocr", checks_passed=["rule passed"])


def not_recoverable(field, value=None, reason="Not found on the document", **kw):
    return FieldRecord(field=field, original_value=value, final_value=None,
                       status=FieldStatus.NOT_RECOVERABLE, reason=reason, **kw)


def healed(field, original="3,B14", final="3,814", attempts=2):
    history = [Attempt(attempt=1, method="ocr", result=original, confidence=0.4)]
    history += [Attempt(attempt=i + 1, method="enhance_reocr", result=original, confidence=0.5) for i in range(1, attempts - 1)]
    history.append(Attempt(attempt=attempts, method="alt_ocr", result=final, confidence=0.9))
    return FieldRecord(field=field, original_value=original, final_value=final, status=FieldStatus.HEALED,
                       method="alt_ocr", recovery_history=history)


def derived(field, value="Rs. 1,180.00"):
    return FieldRecord(
        field=field, original_value=None, final_value=value, status=FieldStatus.DERIVED, method="derive",
        evidence=Evidence(kind="formula", formula="subtotal + tax", inputs={"subtotal": "1,000.00", "tax": "180.00"}))


def from_history(field, value="Acme Traders"):
    return FieldRecord(
        field=field, original_value=None, final_value=value, status=FieldStatus.FROM_HISTORY, method="history",
        evidence=Evidence(kind="history", source_documents=["b" * 32]))


def doc(fields, **kw):
    return DocumentResult(id="a" * 32, filename="f.png", fields=fields, rule_results=[], **kw)


# ----------------------------------------------------------------------------- summary and outcome
def test_summary_counts_every_status():
    result = doc([
        verified("total"), verified("date"), healed("tax", attempts=3), derived("subtotal"),
        from_history("vendor_name"), not_recoverable("gstin", "x"), not_recoverable("customer_name"),
    ])
    out = ensure_derived(result, TODAY)
    s = out.summary
    assert (s.fields, s.verified, s.healed, s.derived, s.from_history, s.not_recoverable) == (7, 2, 1, 1, 1, 2)
    assert s.attempts == 2  # attempts after the original read
    assert s.validations_failed == sum(v.status == "failed" for v in out.validations)


def test_attempts_prefer_the_recovery_events():
    from app.schema import RecoveryEvent
    ev = RecoveryEvent(id="e1", run=1, at=NOW, field="total", attempt=1, original_value="1",
                       detected_error="x", error_category="arithmetic_mismatch", diagnosis="d",
                       method="preprocess_contrast", recovered_value=None, confidence_before=None,
                       confidence_after=None, validation_result="failed", outcome="unsuccessful")
    r = ensure_derived(doc([verified("subtotal", "Rs. 1.00"), verified("tax", "Rs. 0.00"),
                            not_recoverable("total", "Rs. 5.00")], recovery_events=[ev]), TODAY)
    assert vmap(r)["totals"].attempted == ["preprocess_contrast"]
    assert r.summary.attempts == 1


@pytest.mark.parametrize("fields,expected", [
    ([verified("total"), verified("date")], "complete"),
    ([verified("total"), healed("tax"), derived("subtotal"), from_history("vendor_name")], "complete"),
    ([not_recoverable("total", "1")], "partial"),
    ([verified("total"), not_recoverable("date")], "partial"),
    ([], "complete"),
])
def test_outcome_complete_means_no_not_recoverable_field(fields, expected):
    assert ensure_derived(doc(fields), TODAY).outcome == expected


@pytest.mark.parametrize("processing,expected", [
    ("queued", "processing"), ("running", "processing"), ("failed", "failed"), ("done", "complete"),
])
def test_outcome_follows_the_processing_state(processing, expected):
    out = ensure_derived(doc([verified("total")], processing=processing), TODAY)
    assert out.outcome == expected


def test_a_failed_document_is_failed_even_with_unrecoverable_fields():
    assert ensure_derived(doc([not_recoverable("total")], processing="failed"), TODAY).outcome == "failed"


# ----------------------------------------------------------------------------- purity
def test_ensure_derived_returns_a_copy_and_is_idempotent():
    original = doc([verified("total")])
    out = ensure_derived(original, TODAY)
    assert original.summary is None and original.outcome is None and original.validations == []
    assert out is not original and out.summary.verified == 1 and out.outcome == "complete"
    assert ensure_derived(out, TODAY) == out


def test_ensure_derived_never_changes_a_field():
    fields = [verified("total"), healed("tax"), derived("subtotal"), not_recoverable("date", "d")]
    out = ensure_derived(doc(fields), TODAY)
    assert out.fields == fields


def test_a_derived_amount_is_never_confirmed_by_the_equation_that_produced_it():
    fields = [verified("subtotal", "Rs. 1,000.00"), verified("tax", "Rs. 180.00"), derived("total", "Rs. 1,180.00")]
    totals = vmap(ensure_derived(doc(fields), TODAY))["totals"]
    assert totals.status == "not_applicable"
    assert "calculated" in totals.reason
    # the same numbers, all read directly, do pass
    fields[2] = verified("total", "Rs. 1,180.00")
    assert vmap(ensure_derived(doc(fields), TODAY))["totals"].status == "passed"


def test_validation_wording_has_no_human_steps():
    fields = [verified("subtotal", "Rs. 1,000.00"), verified("tax", "Rs. 180.00"), not_recoverable("total", "Rs. 9.00")]
    out = ensure_derived(doc(fields, validated_on="2026-01-01"), TODAY)
    ok = ensure_derived(doc([verified("subtotal", "Rs. 1,000.00"), verified("tax", "Rs. 180.00"), verified("total", "Rs. 1,180.00")], validated_on="2026-01-01"), TODAY)
    for v in [*out.validations, *ok.validations]:
        text = f"{v.reason} {v.suggestion}".lower()
        for phrase in ("review", "enter the value", "a person", "no action needed", "action", "please", "you ", "manual", "look at", "retry"):
            assert phrase not in text, (v.rule, phrase)


# ----------------------------------------------------------------------------- validations on samples
@pytest.fixture(scope="module")
def sample_results(tmp_path_factory):
    out = {}
    for name in ("clean", "wrong_total", "bad_gstin", "missing_total"):
        path = tmp_path_factory.mktemp(name) / f"{name}.png"
        path.write_bytes(render_sample(name))
        out[name] = process_document(path, today=date(2026, 1, 1))  # the initial read
    path = tmp_path_factory.mktemp("healed") / "wrong_total.png"
    path.write_bytes(render_sample("wrong_total"))
    out["wrong_total_healed"] = run_document(path, limits=HealLimits(), today=date(2026, 1, 1))[0]
    return out


def vmap(result):
    return {v.rule: v for v in result.validations}


RULES = ["totals", "gst_rate", "date", "gstin", "required", "invoice_number"]


def test_clean_invoice_passes_every_validation(sample_results):
    r = sample_results["clean"]
    v = vmap(r)
    assert list(v) == RULES
    assert {x.status for x in v.values()} == {"passed"}
    assert [f.field for f in r.fields if f.status == FieldStatus.NOT_RECOVERABLE] == []
    assert r.outcome == "complete"
    assert v["totals"].actual == {"subtotal": "Rs. 21,186.44", "tax": "Rs. 3,813.56", "total": "Rs. 25,000.00"}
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
    assert r.outcome == "partial"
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
    assert total.final_value is None and total.status == FieldStatus.NOT_RECOVERABLE
    assert total.confidence is None


def test_attempted_lists_the_recovery_methods_tried(sample_results):
    t = vmap(sample_results["wrong_total_healed"])["totals"]
    methods = {a.method for f in sample_results["wrong_total_healed"].fields
               if f.field in ("subtotal", "tax", "total") for a in f.recovery_history[1:]}
    assert methods, "the wrong-total sample must have attempted a recovery"
    assert set(t.attempted) == methods
    assert vmap(sample_results["clean"])["totals"].attempted == []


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
    r = doc([verified("total", "Rs. 1.00"), not_recoverable("gstin")])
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
    ("1" * 41, False), ("1" * 40, True), ("INV-2025-004?", False), ("INV- 2025-0042", False), ("INV|2025", False),
])
def test_invoice_number_validation(value, ok):
    out = ensure_derived(doc([verified("invoice_number", value)]), TODAY)
    v = vmap(out)["invoice_number"]
    assert (v.status == "passed") is ok
    assert v.severity == "warning"


def test_required_and_invoice_number_never_verify_a_field():
    # a field that only has a reading and passes "required" / "invoice_number" stays not_recoverable
    r = doc([not_recoverable("invoice_number", "INV-0042"), not_recoverable("date", "01/01/2025")])
    out = ensure_derived(r, TODAY, rules_enabled={"required", "invoice_number"})
    assert all(f.status == FieldStatus.NOT_RECOVERABLE and f.final_value is None for f in out.fields)
    assert vmap(out)["invoice_number"].status == "passed"


def test_gst_rate_failure_is_a_warning_hint_and_changes_no_field():
    r = doc([verified("subtotal", "Rs. 100.00"), verified("tax", "Rs. 3.00"), verified("total", "Rs. 103.00")])
    out = ensure_derived(r, TODAY)
    g = vmap(out)["gst_rate"]
    assert g.status == "failed" and g.severity == "warning"
    assert all(f.status == FieldStatus.VERIFIED for f in out.fields)
    assert out.outcome == "complete"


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
    fields = [verified("invoice_number", "INV-001"), verified("date", "01/01/2025"), not_recoverable("total")]
    out = ensure_derived(doc(fields), TODAY, required_fields=("invoice_number", "date", "total"))
    assert failing(out)["required"] == ["total"]


def test_arithmetic_failure_names_all_three_amounts():
    fields = [verified("subtotal", "1,000.00"), verified("tax", "180.00"), not_recoverable("total", "1,500.00")]
    out = ensure_derived(doc(fields), TODAY)
    assert failing(out)["totals"] == ["subtotal", "tax", "total"]


def test_uncheckable_arithmetic_names_the_fields_that_could_not_be_read():
    fields = [verified("subtotal", "1,000.00"), verified("tax", "180.00"), not_recoverable("total")]
    out = ensure_derived(doc(fields), TODAY)
    assert failing(out)["totals"] == ["total"]
    assert failing(out)["gst_rate"] == []  # the rate check only needs subtotal and tax, which were read


def test_single_field_checks_name_that_field():
    fields = [not_recoverable("date", "31/02/2025"), not_recoverable("gstin", "27AAPFU0939F1ZO"),
              not_recoverable("invoice_number", "ABC")]
    got = failing(ensure_derived(doc(fields), TODAY))
    assert got["date"] == ["date"] and got["gstin"] == ["gstin"] and got["invoice_number"] == ["invoice_number"]


# ----------------------------------------------------------------------------- what was tried, and what came of it
def _event(field, attempt, method, outcome, recovered=None, diagnosis="d"):
    from app.schema import RecoveryEvent
    return RecoveryEvent(id=f"r0-{field}-{attempt}", run=0, at=NOW, field=field, attempt=attempt, original_value=None,
                         detected_error="x", error_category="missing_value", diagnosis=diagnosis, method=method,
                         recovered_value=recovered, confidence_before=None, confidence_after=None,
                         validation_result="not_checked", outcome=outcome)


def test_tried_says_what_came_of_each_attempt_and_never_claims_a_fill():
    gstin = not_recoverable("gstin", recovery_history=[
        Attempt(attempt=1, method="vision_model", result=None, confidence=None),
        Attempt(attempt=2, method="history", result=None, confidence=None),
    ])
    events = [
        _event("gstin", 1, "vision_model", "skipped", diagnosis="d Vision step skipped: no vision provider."),
        _event("gstin", 2, "history", "unsuccessful"),
    ]
    v = vmap(ensure_derived(doc([gstin], recovery_events=events), TODAY))["gstin"]
    assert v.attempted == ["vision_model", "history"]  # the first attempt is kept: this field had no OCR read
    assert v.tried == ["vision model (skipped: no vision provider)", "history lookup (no match)"]


def test_tried_names_a_calculation_and_a_fill_that_worked():
    total = derived("total")
    total.recovery_history = [Attempt(attempt=1, method="derive", result="Rs. 1,180.00", confidence=None)]
    vendor = from_history("vendor_name")
    vendor.recovery_history = [Attempt(attempt=1, method="history", result="Acme Traders", confidence=None)]
    out = ensure_derived(doc([total, vendor, verified("subtotal", "Rs. 1,000.00"), verified("tax", "Rs. 180.00")],
                             recovery_events=[_event("total", 1, "derive", "recovered", "Rs. 1,180.00")]), TODAY)
    assert vmap(out)["totals"].tried == ["calculation (calculated)"]
    assert out.summary.attempts == 1  # the recovery events, as before


def test_tried_without_recovery_events_reads_the_attempt_log():
    # a legacy row: attempts but no events. A re-read that did not settle the field was not successful.
    record = not_recoverable("total", "Rs. 5.00", recovery_history=[
        Attempt(attempt=1, method="ocr", result="Rs. 5.00", confidence=0.4),
        Attempt(attempt=2, method="enhance_reocr", result="Rs. 6.00", confidence=0.5),
    ])
    out = ensure_derived(doc([verified("subtotal", "Rs. 1.00"), verified("tax", "Rs. 0.00"), record]), TODAY)
    assert vmap(out)["totals"].tried == ["enhanced re-read (rejected)"]
    assert out.summary.attempts == 1
