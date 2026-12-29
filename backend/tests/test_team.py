"""Organizations, roles, reviews and the audit trail, through the API with a stand-in for Google."""

import io
import json
import zipfile

import pytest
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

from app import team
from app.audit import KIND, Trail
from app.db import Store
from forensic_files import clean_pdf
from test_signin import ENV, ORIGIN, app, browser, google, sign_in  # noqa: F401  (fixtures)

ADMIN, REVIEWER, EMPLOYEE, STRANGER = "asha@example.com", "ravi@example.com", "meena@example.com", "other@example.com"


@pytest.fixture
def person(app, google):  # noqa: F811
    def make(email: str) -> TestClient:
        client = browser(app)
        google.claims = {"sub": f"sub-{email}", "email": email}
        assert sign_in(client, google).status_code == 302
        return client
    return make


@pytest.fixture
def company(person):
    """An organization with one person in each role."""
    admin = person(ADMIN)
    assert admin.post("/api/team", json={"name": "Kaveri Foods"}).status_code == 201
    people = {"admin": admin}
    for key, email, role in (("reviewer", REVIEWER, "reviewer"), ("employee", EMPLOYEE, "employee")):
        assert admin.post("/api/team/members", json={"email": email, "role": role}).status_code == 201
        people[key] = person(email)
        assert people[key].post("/api/team/invitation", json={"accept": True}).status_code == 200
    return people


def upload(client, name: str = "invoice.pdf", data: bytes | None = None) -> str:
    response = client.post("/api/documents", files={"file": (name, data or clean_pdf())})
    assert response.status_code == 202, response.text
    return response.json()["id"]


# --- belonging

def test_an_organization_needs_a_signed_in_person(app):  # noqa: F811
    assert browser(app).post("/api/team", json={"name": "Kaveri Foods"}).status_code == 401


def test_an_address_google_has_not_verified_is_no_identity(app, google):  # noqa: F811
    client = browser(app)
    google.claims = {"sub": "s", "email": ADMIN, "email_verified": False}
    sign_in(client, google)
    assert client.get("/api/team").json()["email"] is None
    assert client.post("/api/team", json={"name": "Kaveri Foods"}).status_code == 401


def test_an_invitation_changes_nothing_until_it_is_accepted(person):
    admin, guest = person(ADMIN), person(REVIEWER)
    own = upload(guest)
    admin.post("/api/team", json={"name": "Kaveri Foods"})
    admin.post("/api/team/members", json={"email": REVIEWER, "role": "reviewer"})
    assert guest.get("/api/team").json()["organization"]["state"] == "invited" and guest.get("/api/team").json()["space"] == "personal"
    assert "members" in guest.get("/api/team").json()["organization"] and guest.get("/api/team").json()["organization"]["members"] == []
    assert [d["id"] for d in guest.get("/api/documents").json()] == [own]
    assert admin.get("/api/documents").json() == []  # the guest's own invoice stays private
    guest.post("/api/team/invitation", json={"accept": True})
    assert guest.get("/api/documents").json() == [] and guest.get("/api/team").json()["space"] == "organization"
    guest.put("/api/team/space", json={"space": "personal"})
    assert [d["id"] for d in guest.get("/api/documents").json()] == [own]


def test_declining_and_joining_twice(company, person):
    company["admin"].post("/api/team/members", json={"email": STRANGER, "role": "employee"})
    guest = person(STRANGER)
    assert guest.post("/api/team/invitation", json={"accept": False}).json()["organization"] is None
    assert guest.post("/api/team/invitation", json={"accept": True}).status_code == 409
    assert guest.post("/api/team", json={"name": "Own Shop"}).status_code == 201
    assert company["admin"].post("/api/team/members", json={"email": STRANGER, "role": "employee"}).status_code == 409  # belongs elsewhere now


def test_the_last_administrator_stays(company):
    admin = company["admin"]
    assert admin.delete(f"/api/team/members/{ADMIN}").status_code == 409
    assert admin.put(f"/api/team/members/{ADMIN}", json={"role": "employee"}).status_code == 409
    assert admin.put(f"/api/team/members/{REVIEWER}", json={"role": "administrator"}).status_code == 200
    assert admin.delete(f"/api/team/members/{ADMIN}").status_code == 200


def test_a_removed_person_is_out_at_once(company):
    doc = upload(company["admin"])
    assert company["reviewer"].get(f"/api/documents/{doc}").status_code == 200
    company["admin"].delete(f"/api/team/members/{REVIEWER}")
    assert company["reviewer"].get(f"/api/documents/{doc}").status_code == 404
    assert company["reviewer"].get("/api/team").json()["organization"] is None


# --- what each role may do

def test_an_employee_sees_only_the_own_invoices(company):
    mine, other = upload(company["employee"], "mine.pdf"), upload(company["admin"], "secret.pdf", clean_pdf(["Other Seller", "Total: 5.00"]))
    employee = company["employee"]
    assert [d["id"] for d in employee.get("/api/documents").json()] == [mine]
    assert [d["id"] for d in employee.get("/api/authenticity").json()] == [mine]
    assert employee.get(f"/api/documents/{mine}").status_code == 200
    for path in ("", "/image", "/export", "/authenticity", "/authenticity/report", "/authenticity/evidence-pack", "/evidence/earlier", "/review", "/audit"):
        assert employee.get(f"/api/documents/{other}{path}").status_code == 403, path
    assert employee.post(f"/api/documents/{other}/review/request", json={}).status_code == 403
    assert {d["id"] for d in company["reviewer"].get("/api/documents").json()} == {mine, other}


@pytest.mark.parametrize("method,path", [
    ("DELETE", "/api/documents"), ("GET", "/api/export"), ("GET", "/api/stats"), ("GET", "/api/audit"), ("GET", "/api/business/entries"),
    ("GET", "/api/business/profit"), ("POST", "/api/business/ask"), ("POST", "/api/business/import"),
])
def test_an_employee_cannot_reach_what_covers_the_whole_company(company, method, path):
    assert company["employee"].request(method, path).status_code == 403


def test_a_reviewer_reads_and_decides_but_does_not_delete_or_manage(company):
    doc, reviewer = upload(company["employee"]), company["reviewer"]
    assert reviewer.get("/api/audit").status_code == 200
    assert reviewer.delete(f"/api/documents/{doc}").status_code == 403 and reviewer.delete("/api/documents").status_code == 403
    assert reviewer.post("/api/team/members", json={"email": STRANGER, "role": "administrator"}).status_code == 403
    assert reviewer.put(f"/api/team/members/{REVIEWER}", json={"role": "administrator"}).status_code == 403
    assert reviewer.put("/api/team", json={"name": "Mine"}).status_code == 403
    assert company["admin"].delete(f"/api/documents/{doc}").status_code == 204


def test_every_endpoint_is_closed_to_an_employee_unless_it_is_listed(app):  # noqa: F811
    """A new endpoint must not be open by accident."""
    reached = set()
    for route in app.routes:
        if isinstance(route, APIRoute):
            path = route.path.replace("{doc_id}", "a" * 32).replace("{name}", "x").replace("{email}", "a@b.co")
            for method in route.methods:
                if team.allowed("employee", method, path, lambda _: False):
                    reached.add(f"{method} {route.path}")
    assert reached == {
        "GET /api/health", "GET /api/session", "DELETE /api/session", "GET /api/session/google", "GET /api/session/google/callback", "GET /api/status",
        "GET /api/team", "POST /api/team", "PUT /api/team/space", "POST /api/team/invitation", "DELETE /api/team/members/{email}",
        "GET /api/samples", "POST /api/samples/{name}", "POST /api/documents", "GET /api/documents", "GET /api/authenticity", "POST /api/gst/ask",
    }


def test_a_person_can_leave_but_not_remove_others(company):
    assert company["employee"].delete(f"/api/team/members/{REVIEWER}").status_code == 403
    assert company["employee"].delete(f"/api/team/members/{EMPLOYEE}").status_code == 200
    assert company["employee"].get("/api/team").json()["organization"] is None


def test_somebody_elses_organization_is_out_of_reach(company, person):
    doc, stranger = upload(company["admin"]), person(STRANGER)
    assert stranger.get(f"/api/documents/{doc}").status_code == 404
    assert stranger.post(f"/api/documents/{doc}/review", json={"decision": "accepted"}).status_code == 404
    assert stranger.post("/api/team/members", json={"email": STRANGER, "role": "administrator"}).status_code == 404


# --- reviews

def test_a_decision_stands_beside_the_automatic_result_and_never_changes_it(company):
    doc = upload(company["employee"])
    before = (company["admin"].get(f"/api/documents/{doc}").json(), company["admin"].get(f"/api/documents/{doc}/authenticity").json())
    assert company["employee"].get(f"/api/documents/{doc}/review").json()["may_decide"] is False
    assert company["employee"].post(f"/api/documents/{doc}/review", json={"decision": "accepted"}).status_code == 403
    assert company["employee"].post(f"/api/documents/{doc}/review/request", json={"note": "Please look at the total."}).json()["status"] == "waiting"
    made = company["reviewer"].post(f"/api/documents/{doc}/review", json={"decision": "rejected", "note": "The seller never sent this."}).json()
    assert [(e["by"], e["decision"], e["automatic"]) for e in made["entries"]] == [
        (EMPLOYEE, "waiting", "Likely genuine"), (REVIEWER, "rejected", "Likely genuine")]
    assert (company["admin"].get(f"/api/documents/{doc}").json(), company["admin"].get(f"/api/documents/{doc}/authenticity").json()) == before
    row = company["admin"].get("/api/authenticity").json()[0]
    assert (row["verdict"], row["review"], row["sent_by"]) == ("likely_genuine", "rejected", EMPLOYEE)


def test_nobody_reviews_the_own_invoice_except_an_administrator(company):
    doc = upload(company["reviewer"])
    assert company["reviewer"].get(f"/api/documents/{doc}/review").json()["may_decide"] is False
    assert company["reviewer"].post(f"/api/documents/{doc}/review", json={"decision": "accepted"}).status_code == 403
    assert company["admin"].post(f"/api/documents/{doc}/review", json={"decision": "accepted"}).status_code == 201


def test_a_decision_cannot_carry_a_value(company):
    doc = upload(company["admin"])
    for body in ({"decision": "accepted", "total": "5"}, {"decision": "genuine"}, {}, {"decision": "accepted", "note": "x" * 1001}):
        assert company["admin"].post(f"/api/documents/{doc}/review", json=body).status_code == 422


def test_without_an_account_a_person_can_note_a_decision_on_the_own_invoice(app):  # noqa: F811
    client = browser(app)
    doc = upload(client)
    assert client.get(f"/api/documents/{doc}/review").json()["may_decide"] is True
    assert client.post(f"/api/documents/{doc}/review", json={"decision": "ask_seller"}).json()["entries"][0]["by"] == "This browser"


# --- the audit trail

def test_the_trail_names_who_did_what_and_survives_deletion_without_the_name(company):
    doc = upload(company["employee"], "salary-list.pdf")
    company["reviewer"].post(f"/api/documents/{doc}/review", json={"decision": "accepted"})
    company["admin"].get(f"/api/documents/{doc}/authenticity/report")
    lines = company["admin"].get(f"/api/documents/{doc}/audit").json()
    assert [(x["action"], x["by"]) for x in reversed(lines)] == [("uploaded", EMPLOYEE), ("checked", "VERIX"), ("review_decided", REVIEWER), ("report_downloaded", ADMIN)]
    assert all(len(x["sha256"]) == 64 and x["filename"] == "salary-list.pdf" for x in lines)
    company["admin"].delete("/api/documents")
    body = company["admin"].get("/api/audit").json()
    assert body["intact"] is True and body["lines"][0]["action"] == "all_deleted" and "salary-list" not in json.dumps(body)
    assert company["admin"].get("/api/team").json()["organization"]["name"] == "Kaveri Foods"  # deleting invoices keeps the organization


def test_a_changed_or_missing_line_breaks_the_chain(sqlite_backend, app):  # noqa: F811
    client = browser(app)
    upload(client)
    store, workspace = Store(sqlite_backend), sqlite_backend._conn.execute("SELECT workspace FROM documents").fetchone()[0]
    trail = Trail(store)
    assert trail.intact(workspace)
    record_id, line = store.records(workspace, KIND)[0]
    store.save_records(workspace, KIND, [(record_id, {**line, "by": "somebody else"})])
    assert not trail.intact(workspace)
    store.save_records(workspace, KIND, [(record_id, line)])
    assert trail.intact(workspace)
    last = max(store.records(workspace, KIND), key=lambda r: r[1]["number"])
    store.delete_record(workspace, KIND, last[0])
    assert not trail.intact(workspace)


def test_the_browsers_trail_joins_the_accounts_at_sign_in(app, google):  # noqa: F811
    client = browser(app)
    upload(client)
    google.claims = {"email": ADMIN}
    sign_in(client, google)
    body = client.get("/api/audit").json()
    assert body["intact"] and [x["action"] for x in reversed(body["lines"])] == ["uploaded", "checked"]


def test_the_trail_as_a_table(company):
    upload(company["admin"], "=cmd.pdf")
    text = company["admin"].get("/api/audit?format=csv").text
    assert "Invoice sent for checking" in text and ",=cmd.pdf" not in text


# --- the evidence pack

def test_the_evidence_pack_holds_everything_with_fingerprints(company):
    import hashlib

    doc = upload(company["employee"])
    company["reviewer"].post(f"/api/documents/{doc}/review", json={"decision": "accepted", "note": "Seen the original."})
    with zipfile.ZipFile(io.BytesIO(company["admin"].get(f"/api/documents/{doc}/authenticity/evidence-pack").content)) as pack:
        names = set(pack.namelist())
        assert {"report.pdf", "result.json", "read-values.json", "review.json", "page.png", "audit-trail.json", "SHA256SUMS.txt"} <= names
        sums = dict(reversed(x.split("  ")) for x in pack.read("SHA256SUMS.txt").decode().splitlines())
        assert all(hashlib.sha256(pack.read(n)).hexdigest() == sums[n] for n in names - {"SHA256SUMS.txt"})
        assert "Seen the original." in pack.read("review.json").decode()
    with zipfile.ZipFile(io.BytesIO(company["employee"].get(f"/api/documents/{doc}/authenticity/evidence-pack").content)) as pack:
        assert "audit-trail.json" not in pack.namelist()


def test_the_status_says_which_parts_are_there(app):  # noqa: F811
    assert browser(app).get("/api/status").json() == {"parts": {"ai_model": False, "gst_register": False, "portal_key": False, "signer_roots": False}}
