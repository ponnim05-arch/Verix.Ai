"""T3 A: the four review decisions, previous value, validation of the person's value, audit events."""

import json

import pytest

from docfactory import field, make_client, needs_review, standard_fields, store_doc, suggestion, verified

NOTE = "checked against the paper copy, ref ZEBRA-4417"


@pytest.fixture
def env(tmp_path):
    client, app = make_client(tmp_path)
    doc_id = store_doc(client, app, standard_fields())
    return client, app, doc_id


def url(doc_id, name):
    return f"/api/documents/{doc_id}/fields/{name}/review"


def put(client, doc_id, name, **body):
    return client.put(url(doc_id, name), json=body)


def review_events(doc):
    return [e for e in doc["events"] if e["kind"] == "review"]


def test_corrected_records_previous_value_and_a_passing_validation_without_verifying(env):
    client, _, doc_id = env
    response = put(client, doc_id, "total", decision="corrected", value="25,000.00", note=NOTE)
    assert response.status_code == 200
    doc = response.json()
    total = field(doc, "total")
    assert total["status"] == "needs_review" and total["final_value"] is None
    assert total["state"] == "human_reviewed"
    review = total["review"]
    assert review["decision"] == "corrected" and review["value"] == "25,000.00"
    assert review["previous_value"] == "25,0O0.00"
    assert review["validation"] == "passed"  # 21,186 + 3,814 = 25,000
    assert doc["summary"]["human_reviewed"] == 1 and doc["summary"]["verified"] == 2


def test_a_correction_that_breaks_the_rules_is_failed_but_never_blocked(env):
    client, _, doc_id = env
    doc = put(client, doc_id, "total", decision="corrected", value="26,000.00").json()
    assert field(doc, "total")["review"]["validation"] == "failed"
    assert field(doc, "total")["status"] == "needs_review"
    # other fields are untouched
    assert field(doc, "subtotal")["final_value"] == "21,186.00"


def test_the_persons_value_is_tested_for_that_field_only(env):
    client, _, doc_id = env
    # date has a rule on its own: a real past date passes, a future one fails
    assert field(put(client, doc_id, "date", decision="corrected", value="01/02/2026").json(), "date")[
        "review"]["validation"] == "passed"
    assert field(put(client, doc_id, "date", decision="corrected", value="01/02/2999").json(), "date")[
        "review"]["validation"] == "failed"


def test_a_field_without_a_confirming_rule_is_not_checked(tmp_path):
    client, app = make_client(tmp_path)
    doc_id = store_doc(client, app, [needs_review("customer_name", "Acme Lt")])
    doc = put(client, doc_id, "customer_name", decision="corrected", value="Acme Ltd").json()
    assert field(doc, "customer_name")["review"]["validation"] == "not_checked"


def test_confirmed_still_needs_the_exact_machine_reading(env):
    client, _, doc_id = env
    assert put(client, doc_id, "total", decision="confirmed", value="25,000.00").status_code == 422
    ok = put(client, doc_id, "total", decision="confirmed", value="25,0O0.00")
    assert ok.status_code == 200
    review = field(ok.json(), "total")["review"]
    assert review["decision"] == "confirmed" and review["previous_value"] == "25,0O0.00"
    assert review["validation"] == "failed"  # 25,0O0.00 cannot be read as an amount: never "passed"


def test_accepting_a_suggestion_requires_the_current_suggestion_value(env):
    client, _, doc_id = env
    wrong = put(client, doc_id, "total", decision="accepted_suggestion", value="25,001.00")
    assert wrong.status_code == 422
    assert wrong.json()["detail"] == "To accept the suggestion, the value must match it."
    assert "25,001" not in wrong.text
    assert field(client.get(f"/api/documents/{doc_id}").json(), "total")["review"] is None
    ok = put(client, doc_id, "total", decision="accepted_suggestion", value="25,000.00")
    assert ok.status_code == 200
    total = field(ok.json(), "total")
    assert total["review"]["decision"] == "accepted_suggestion" and total["review"]["validation"] == "passed"
    assert total["status"] == "needs_review" and total["final_value"] is None and total["state"] == "human_reviewed"
    # the suggestion itself stays on the record
    assert total["suggestion"]["value"] == "25,000.00"


def test_accepting_with_no_suggestion_is_refused(env):
    client, _, doc_id = env
    response = put(client, doc_id, "date", decision="accepted_suggestion", value="01/02/2026")
    assert response.status_code == 422
    assert response.json()["detail"] == "To accept the suggestion, the value must match it."


def test_rejected_needs_no_value_and_stores_the_rejected_suggestion(env):
    client, _, doc_id = env
    response = put(client, doc_id, "total", decision="rejected", note=NOTE)
    assert response.status_code == 200
    total = field(response.json(), "total")
    assert total["state"] == "rejected" and total["status"] == "needs_review" and total["final_value"] is None
    review = total["review"]
    assert review["decision"] == "rejected" and review["value"] == "25,000.00"  # the suggestion that was rejected
    assert review["previous_value"] == "25,0O0.00" and review["validation"] == "not_checked"
    assert response.json()["summary"]["rejected"] == 1


def test_rejected_without_suggestion_stores_the_machine_reading_or_a_placeholder(env):
    client, _, doc_id = env
    # no reading and no suggestion: the placeholder
    review = field(put(client, doc_id, "date", decision="rejected").json(), "date")["review"]
    assert review["value"] == "(no reading)" and review["previous_value"] is None


def test_rejected_with_a_reading_and_no_suggestion_stores_the_reading(tmp_path):
    client, app = make_client(tmp_path)
    doc_id = store_doc(client, app, [needs_review("customer_name", "Acme Lt")])
    review = field(put(client, doc_id, "customer_name", decision="rejected").json(), "customer_name")["review"]
    assert review["value"] == "Acme Lt"


@pytest.mark.parametrize("body", [
    {"decision": "corrected"},
    {"decision": "confirmed"},
    {"decision": "accepted_suggestion"},
    {"decision": "corrected", "value": "  "},
    {"decision": "maybe", "value": "1"},
    {"decision": "rejected", "value": "x" * 201},
])
def test_invalid_bodies_are_422_with_fixed_strings(env, body):
    client, _, doc_id = env
    response = client.put(url(doc_id, "total"), json=body)
    assert response.status_code == 422
    assert "x" * 50 not in response.text


def test_only_needs_review_fields_can_be_reviewed(env):
    client, _, doc_id = env
    response = put(client, doc_id, "subtotal", decision="rejected")
    assert response.status_code == 409


def test_audit_event_has_decision_values_validation_and_never_the_note(env):
    client, _, doc_id = env
    doc = put(client, doc_id, "total", decision="corrected", value="25,000.00", note=NOTE).json()
    event = review_events(doc)[-1]
    assert event["field"] == "total" and event["at"].endswith("Z")
    assert event["message"].startswith("Review corrected for total")
    assert "25,0O0.00 -> 25,000.00" in event["message"] and "validation passed" in event["message"]
    assert NOTE not in json.dumps(doc["events"]) and "ZEBRA" not in json.dumps(doc["events"])
    assert len(event["message"]) <= 500


def test_audit_event_caps_long_values(tmp_path):
    client, app = make_client(tmp_path)
    doc_id = store_doc(client, app, [needs_review("customer_name", "y" * 200)])
    doc = put(client, doc_id, "customer_name", decision="corrected", value="z" * 200).json()
    message = review_events(doc)[-1]["message"]
    assert "y" * 130 not in message and "z" * 130 not in message and len(message) <= 500


def test_saving_the_same_review_twice_adds_no_second_event(env):
    client, _, doc_id = env
    first = put(client, doc_id, "total", decision="corrected", value="25,000.00", note=NOTE).json()
    second = put(client, doc_id, "total", decision="corrected", value="25,000.00", note=NOTE).json()
    assert len(review_events(second)) == len(review_events(first)) == 1
    assert field(second, "total")["review"] == field(first, "total")["review"]  # even `at` is kept
    third = put(client, doc_id, "total", decision="corrected", value="25,000.01", note=NOTE).json()
    assert len(review_events(third)) == 2  # a real change is a new audit line


def test_removing_a_review_is_audited(env):
    client, _, doc_id = env
    put(client, doc_id, "total", decision="rejected")
    response = client.delete(url(doc_id, "total"))
    assert response.status_code == 200
    doc = response.json()
    assert field(doc, "total")["review"] is None and field(doc, "total")["state"] == "pending_verification"
    last = review_events(doc)[-1]
    assert last["message"].startswith("Review removed for total") and "rejected" in last["message"]
    assert len(review_events(doc)) == 2
    assert client.delete(url(doc_id, "total")).status_code == 404  # nothing left: no event added
    assert len(review_events(client.get(f"/api/documents/{doc_id}").json())) == 2


def test_reviews_of_another_workspace_are_404(env):
    from fastapi.testclient import TestClient

    client, app, doc_id = env
    stranger = TestClient(app)
    assert stranger.put(url(doc_id, "total"), json={"decision": "rejected"}).status_code == 404


def test_braces_in_a_value_cannot_break_the_audit_message(tmp_path):
    client, app = make_client(tmp_path)
    doc_id = store_doc(client, app, [needs_review("customer_name", "{x} {0}")])
    response = put(client, doc_id, "customer_name", decision="corrected", value="{name} {}")
    assert response.status_code == 200
    assert "{name} {}" in review_events(response.json())[-1]["message"]


# ----------------------------------------------------------------------------- review fix I3: a rejection is not an update
def test_the_json_and_csv_exports_do_not_show_a_rejected_reading_as_the_persons_value(env):
    import csv, io

    client, _, doc_id = env
    put(client, doc_id, "total", decision="rejected")
    report = client.get(f"/api/documents/{doc_id}/export?format=json").json()["report"]["documents"][0]
    correction = next(c for c in report["human_corrections"] if c["field"] == "total")
    assert correction["updated_value"] is None and correction["rejected_reading"] == "25,000.00"
    assert correction["decision"] == "rejected"
    rows = list(csv.DictReader(io.StringIO(client.get(f"/api/documents/{doc_id}/export?format=csv").text)))
    total = next(r for r in rows if r["field"] == "total")
    assert total["human_decision"] == "rejected" and total["human_value"] == ""
