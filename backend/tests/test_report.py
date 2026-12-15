"""T3 B: build_report is the single source for the JSON, CSV and PDF exports."""

from datetime import datetime, timezone

from app.report import STATE_LABELS, build_report
from app.schema import DocumentResult, Review
from docfactory import AT, recovery_event, rich_fields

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
    assert summary["fields"] == 6 and summary["verified"] == 2 and summary["recovered"] == 1
    assert summary["pending_verification"] == 1 and summary["needs_review"] == 2
    assert summary["human_reviewed"] == 0 and summary["rejected"] == 0 and summary["not_processed"] == 0
    assert summary["outcome"] == "needs_review" and summary["outcome_label"] == "Needs Human Review"
    assert doc["summary"]["fields"] == 6 and doc["outcome"] == "needs_review"


def test_rows_use_the_spec_labels_and_only_stored_values():
    doc = build_report(make(), now=NOW)["documents"][0]
    rows = {r["field"]: r for r in doc["fields"]}
    assert rows["subtotal"]["verification_status"] == "Verified" == STATE_LABELS["verified"]
    assert rows["invoice_number"]["verification_status"] == "Recovered — verified by rule"
    assert rows["total"]["verification_status"] == "Recovered — Pending Verification"
    assert rows["date"]["verification_status"] == "Needs Human Review"
    assert rows["total"]["extracted_value"] == "25,0O0.00" and rows["total"]["final_value"] is None
    assert rows["invoice_number"]["final_value"] == "INV-001" and rows["invoice_number"]["extracted_value"] == "INV-0O1"
    assert rows["date"]["extracted_value"] is None  # nothing invented
    assert rows["subtotal"]["source_page"] == 1
    assert rows["total"]["status"] == "needs_review" and rows["total"]["state"] == "pending_verification"
    assert rows["subtotal"]["recovery_status"] == "not_needed"
    assert rows["invoice_number"]["recovery_status"] == "recovered"
    assert rows["total"]["recovery_status"] == "pending_verification"
    assert rows["date"]["recovery_status"] == "not_attempted"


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


def test_human_corrections_list_and_state_labels():
    fields = rich_fields()
    fields[5].review = Review(
        decision="corrected", value="Acme Ltd", note="seen on paper", at=AT,
        previous_value="Acme Lt", validation="not_checked",
    )
    fields[2].review = Review(decision="rejected", value="25,000.00", at=AT, previous_value="25,0O0.00")
    doc = build_report(make(fields), now=NOW)["documents"][0]
    rows = {r["field"]: r for r in doc["fields"]}
    assert rows["customer_name"]["verification_status"] == "Reviewed by you (not machine-verified)"
    assert rows["customer_name"]["final_value"] is None  # a review never fills the final value
    assert rows["total"]["verification_status"] == "Rejected"
    assert rows["customer_name"]["human_decision"] == "corrected" and rows["customer_name"]["human_value"] == "Acme Ltd"
    assert rows["customer_name"]["human_note"] == "seen on paper"
    corrections = {c["field"]: c for c in doc["human_corrections"]}
    assert set(corrections) == {"customer_name", "total"}
    c = corrections["customer_name"]
    assert (c["original_value"], c["updated_value"], c["decision"], c["validation"], c["at"], c["note"]) == (
        "Acme Lt", "Acme Ltd", "corrected", "not_checked", AT, "seen on paper")
    assert doc["summary"]["human_reviewed"] == 1 and doc["summary"]["rejected"] == 1


def test_recovery_history_and_original_vs_recovered_values():
    events = [
        recovery_event("total", 1), recovery_event("total", 2, recovered_value="25,000.00", outcome="awaiting_verification"),
    ]
    doc = build_report(make(recovery_events=events, recovery_runs=1), now=NOW)["documents"][0]
    assert [e["id"] for e in doc["recovery_events"]] == ["r1-total-1", "r1-total-2"]
    assert doc["summary"]["recovery_attempts"] == 2
    by_field = {r["field"]: r for r in doc["recoveries"]}
    assert by_field["invoice_number"]["original_value"] == "INV-0O1"
    assert by_field["invoice_number"]["recovered_value"] == "INV-001" and by_field["invoice_number"]["kind"] == "verified"
    assert by_field["total"]["recovered_value"] == "25,000.00" and by_field["total"]["kind"] == "suggestion"


def test_library_report_aggregates_and_empty_library_is_valid():
    one, two = make(doc_id="a" * 32), make(doc_id="b" * 32)
    report = build_report([one, two], now=NOW)
    assert report["scope"] == "library" and report["document_count"] == 2
    assert report["summary"]["fields"] == 12 and report["summary"]["verified"] == 4
    empty = build_report([], now=NOW)
    assert empty["scope"] == "library" and empty["documents"] == [] and empty["summary"]["fields"] == 0
    assert empty["summary"]["outcome"] is None and empty["summary"]["outcome_label"] == "No documents"


def test_report_is_derived_even_from_an_unprepared_result():
    # make() never ran ensure_derived; the report completes it
    assert make().summary is None
    assert build_report(make(), now=NOW)["documents"][0]["summary"]["fields"] == 6


def test_verified_field_is_not_failed_because_of_another_fields_check():
    """invoice_number and date are listed in the failed Required-fields check that failed only for total."""
    from docfactory import verified, needs_review

    fields = [verified("invoice_number", "INV-001"), verified("date", "01/01/2025"),
              verified("subtotal", "1,000.00"), verified("tax", "180.00"), needs_review("total"),
              needs_review("gstin", None)]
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
    from docfactory import verified, needs_review

    fields = [verified("subtotal", "1,000.00"), needs_review("tax"), needs_review("total", "1,180.00")]
    doc = build_report(make(fields), now=NOW)["documents"][0]
    rows = {r["field"]: r for r in doc["fields"]}
    assert rows["subtotal"]["validation_result"] == "not_checked"  # totals failed for tax; gst_rate failed for tax
    assert rows["tax"]["validation_result"] == "failed"


# ----------------------------------------------------------------------------- review fixes (I3, M2)
def test_a_rejected_review_is_never_presented_as_the_persons_updated_value():
    fields = rich_fields()
    fields[2].review = Review(decision="rejected", value="25,000.00", at=AT, previous_value="25,0O0.00")
    fields[5].review = Review(decision="corrected", value="Acme Ltd", at=AT, previous_value="Acme Lt", validation="not_checked")
    doc = build_report(make(fields), now=NOW)["documents"][0]
    rows = {r["field"]: r for r in doc["fields"]}
    assert rows["total"]["human_decision"] == "rejected" and rows["total"]["human_value"] is None
    assert rows["total"]["rejected_reading"] == "25,000.00"
    assert rows["customer_name"]["human_value"] == "Acme Ltd" and rows["customer_name"]["rejected_reading"] is None
    corrections = {c["field"]: c for c in doc["human_corrections"]}
    assert corrections["total"]["updated_value"] is None and corrections["total"]["rejected_reading"] == "25,000.00"
    assert corrections["total"]["original_value"] == "25,0O0.00" and corrections["total"]["decision"] == "rejected"
    assert corrections["customer_name"]["updated_value"] == "Acme Ltd" and corrections["customer_name"]["rejected_reading"] is None


def test_a_hint_alone_never_makes_a_field_passed():
    """tax is covered by totals (failed: total unread) and by the gst_rate hint (passed): that is not_checked."""
    from docfactory import verified, needs_review

    fields = [verified("subtotal", "1,000.00"), verified("tax", "180.00"), needs_review("total", None)]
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
