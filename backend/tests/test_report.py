"""T3 B: build_report is the single source for the JSON, CSV and PDF exports."""

from datetime import datetime, timezone

from app.report import STATUS_LABELS, build_report
from app.schema import DocumentResult
from docfactory import recovery_event, rich_fields

NOW = datetime(2026, 12, 15, 10, 0, 0, tzinfo=timezone.utc)


def make(fields=None, doc_id="a" * 32, filename="invoice.png", **extra):
    return DocumentResult(id=doc_id, filename=filename, fields=fields or rich_fields(), rule_results=[], **extra)


def test_report_has_metadata_summary_and_one_document():
    report = build_report(make(), now=NOW)
    assert report["app"] == "VERIX" and report["title"] == "VERIX — Verification Report"
    assert report["generated_at"] == "2026-12-15T10:00:00Z" and report["scope"] == "document"
    assert report["document_count"] == 1 and len(report["documents"]) == 1
    doc = report["documents"][0]
    assert doc["id"] == "a" * 32 and doc["filename"] == "invoice.png"
    summary = report["summary"]
    assert summary["fields"] == 7 and summary["verified"] == 2 and summary["healed"] == 1
    assert summary["derived"] == 1 and summary["from_history"] == 1 and summary["not_recoverable"] == 2
    assert summary["outcome"] == "partial" and summary["outcome_label"] == "Partial"
    assert doc["summary"]["fields"] == 7 and doc["outcome"] == "partial"


def test_rows_use_the_status_labels_and_only_stored_values():
    doc = build_report(make(), now=NOW)["documents"][0]
    rows = {r["field"]: r for r in doc["fields"]}
    assert rows["subtotal"]["status_label"] == "Verified" == STATUS_LABELS["verified"]
    assert rows["invoice_number"]["status_label"] == "Auto-healed"
    assert rows["total"]["status_label"] == "Derived (calculated)"
    assert rows["vendor_name"]["status_label"] == "Filled from history"
    assert rows["date"]["status_label"] == "Not recoverable"
    assert rows["customer_name"]["original_value"] == "Acme Lt" and rows["customer_name"]["final_value"] is None
    assert rows["invoice_number"]["final_value"] == "INV-001" and rows["invoice_number"]["original_value"] == "INV-0O1"
    assert rows["total"]["original_value"] is None and rows["total"]["final_value"] == "25,000.00"
    assert rows["date"]["original_value"] is None  # nothing invented
    assert rows["subtotal"]["source_page"] == 1
    assert rows["total"]["status"] == "derived" and rows["total"]["method"] == "derive"
    assert rows["date"]["verification_note"] == "Awaiting healing"
    assert rows["subtotal"]["recovery_status"] == "not_needed"
    assert rows["invoice_number"]["recovery_status"] == "healed"
    # a healed vendor/invoice field passed the confidence gate, not necessarily a rule: the label claims only the gate
    assert rows["invoice_number"]["recovery_status_label"] == "Auto-healed: re-read, passed the verification gate"
    assert rows["total"]["recovery_status"] == rows["vendor_name"]["recovery_status"] == "filled"
    assert rows["date"]["recovery_status"] == "not_attempted"
    assert rows["total"]["evidence_summary"] == "subtotal + tax (subtotal=21,186.00, tax=3,814.00)"
    assert rows["vendor_name"]["evidence_summary"] == "verified in earlier documents: " + "b" * 32
    assert rows["subtotal"]["evidence_summary"] == "page 1, region 10,10,20,20"
    assert rows["date"]["evidence_summary"] == "page 1, region 10,10,20,20"
    assert rows["invoice_number"]["attempts"] == 1 and rows["subtotal"]["attempts"] == 0
    assert rows["subtotal"]["checks_passed"] == ["confirmed by rule"] and rows["total"]["checks_passed"] == []
    assert not any(key.startswith("human") or key in ("state", "rejected_reading") for key in rows["date"])


def test_confidence_is_reported_as_estimated_and_none_when_absent():
    doc = build_report(make(), now=NOW)["documents"][0]
    for row in doc["fields"]:
        if row["confidence_score"] is None:
            assert row["confidence_level"] is None and row["confidence_estimated"] is None
        else:
            assert 0 <= row["confidence_score"] <= 1 and row["confidence_estimated"] is True
            assert row["confidence_level"] in ("high", "medium", "low")


def test_validation_result_per_field_and_validations_with_explanations():
    doc = build_report(make(), now=NOW)["documents"][0]
    rows = {r["field"]: r for r in doc["fields"]}
    assert rows["date"]["validation_result"] == "failed"  # an unread date cannot be checked
    assert rows["tax"]["validation_result"] in ("passed", "failed", "not_checked")
    failed = [v for v in doc["validations"] if v["status"] == "failed"]
    assert failed and all(v["reason"] and v["suggestion"] and v["expected"] for v in failed)
    assert len(failed) == doc["summary"]["validations_failed"]


def test_recovery_history_and_original_vs_filled_values():
    events = [recovery_event("total", 1), recovery_event("total", 2, recovered_value="25,000.00", outcome="recovered")]
    doc = build_report(make(recovery_events=events), now=NOW)["documents"][0]
    assert [e["id"] for e in doc["recovery_events"]] == ["r1-total-1", "r1-total-2"]
    assert doc["summary"]["attempts"] == 2
    by_field = {r["field"]: r for r in doc["recoveries"]}
    assert set(by_field) == {"invoice_number", "total", "vendor_name"}  # verified and not_recoverable are not listed
    assert by_field["invoice_number"]["original_value"] == "INV-0O1"
    assert by_field["invoice_number"]["recovered_value"] == "INV-001" and by_field["invoice_number"]["kind"] == "healed"
    assert by_field["total"]["kind"] == "derived" and "subtotal + tax" in by_field["total"]["basis"]
    assert by_field["vendor_name"]["kind"] == "from_history" and "b" * 32 in by_field["vendor_name"]["basis"]


def test_library_report_aggregates_and_empty_library_is_valid():
    one, two = make(doc_id="a" * 32), make(doc_id="b" * 32)
    report = build_report([one, two], now=NOW)
    assert report["scope"] == "library" and report["document_count"] == 2
    assert report["summary"]["fields"] == 14 and report["summary"]["verified"] == 4
    empty = build_report([], now=NOW)
    assert empty["scope"] == "library" and empty["documents"] == [] and empty["summary"]["fields"] == 0
    assert empty["summary"]["outcome"] is None and empty["summary"]["outcome_label"] == "No documents"


def test_report_is_derived_even_from_an_unprepared_result():
    # make() never ran ensure_derived; the report completes it
    assert make().summary is None
    assert build_report(make(), now=NOW)["documents"][0]["summary"]["fields"] == 7


def test_verified_field_is_not_failed_because_of_another_fields_check():
    """invoice_number and date are listed in the failed Required-fields check that failed only for total."""
    from docfactory import verified, not_recoverable

    fields = [verified("invoice_number", "INV-001"), verified("date", "01/01/2025"),
              verified("subtotal", "1,000.00"), verified("tax", "180.00"), not_recoverable("total"),
              not_recoverable("gstin", None)]
    doc = build_report(make(fields), now=NOW)["documents"][0]
    rows = {r["field"]: r for r in doc["fields"]}
    required = next(v for v in doc["validations"] if v["rule"] == "required")
    assert required["status"] == "failed" and required["failing_fields"] == ["total"]
    assert rows["invoice_number"]["validation_result"] == "passed"
    assert rows["date"]["validation_result"] == "passed"
    assert rows["total"]["validation_result"] == "failed"
    # the totals check failed only because total was unread; the rate check is a hint and confirms nothing
    assert rows["subtotal"]["validation_result"] == "not_checked"
    assert rows["gstin"]["validation_result"] == "failed"  # unread GSTIN is the cause of its own failed check


def test_field_covered_by_no_check_is_not_checked():
    from docfactory import verified

    doc = build_report(make([verified("customer_name", "Acme")]), now=NOW)["documents"][0]
    assert doc["fields"][0]["validation_result"] == "not_checked"


def test_field_in_a_failed_check_it_did_not_cause_and_no_passing_check_is_not_checked():
    from docfactory import verified, not_recoverable

    fields = [verified("subtotal", "1,000.00"), not_recoverable("tax"), not_recoverable("total", "1,180.00")]
    doc = build_report(make(fields), now=NOW)["documents"][0]
    rows = {r["field"]: r for r in doc["fields"]}
    assert rows["subtotal"]["validation_result"] == "not_checked"  # totals failed for tax; gst_rate failed for tax
    assert rows["tax"]["validation_result"] == "failed"


# ----------------------------------------------------------------------------- calculated and hint-only checks
def test_a_calculated_total_is_never_reported_as_passed_by_its_own_equation():
    from docfactory import derived, verified

    fields = [verified("subtotal", "1,000.00"), verified("tax", "180.00"), derived("total", "1,180.00")]
    doc = build_report(make(fields), now=NOW)["documents"][0]
    rows = {r["field"]: r["validation_result"] for r in doc["fields"]}
    assert next(v for v in doc["validations"] if v["rule"] == "totals")["status"] == "not_applicable"
    assert rows["total"] == "not_checked" and rows["subtotal"] == "not_checked"


def test_a_hint_alone_never_makes_a_field_passed():
    """tax is covered by totals (failed: total unread) and by the gst_rate hint (passed): that is not_checked."""
    from docfactory import verified, not_recoverable

    fields = [verified("subtotal", "1,000.00"), verified("tax", "180.00"), not_recoverable("total", None)]
    doc = build_report(make(fields), now=NOW)["documents"][0]
    assert next(v for v in doc["validations"] if v["rule"] == "gst_rate")["status"] == "passed"
    rows = {r["field"]: r for r in doc["fields"]}
    assert rows["subtotal"]["validation_result"] == "not_checked"
    assert rows["tax"]["validation_result"] == "not_checked"
    assert rows["total"]["validation_result"] == "failed"


def test_a_confirming_check_still_makes_a_field_passed():
    from docfactory import verified

    fields = [verified("subtotal", "1,000.00"), verified("tax", "180.00"), verified("total", "1,180.00"),
              verified("date", "01/01/2025"), verified("invoice_number", "INV-001")]
    rows = {r["field"]: r["validation_result"] for r in build_report(make(fields), now=NOW)["documents"][0]["fields"]}
    assert rows["subtotal"] == rows["tax"] == rows["total"] == rows["date"] == rows["invoice_number"] == "passed"
