"""Sign in with Google (server-side code flow) against a stand-in for Google. No test talks to the network."""

import base64
import hashlib
import json
import time
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from fastapi.testclient import TestClient

from app.main import create_app, workspace_key
from app.recovery import NullVisionProvider
from app.signin import config_from_env, workspace_of
from docfactory import store_doc, verified

ENV = {
    "VERIX_GOOGLE_CLIENT_ID": "id-1.apps.googleusercontent.com",
    "VERIX_GOOGLE_CLIENT_SECRET": "secret-value-1",
    "VERIX_PUBLIC_URL": "http://localhost:8080",
}
ORIGIN = "http://localhost:8080"


class Google:
    """The token endpoint. `claims` overrides what the ID token says."""

    def __init__(self):
        self.claims, self.status, self.asked, self.nonce, self.challenge = {}, 200, [], None, None
        self.client = httpx.Client(transport=httpx.MockTransport(self.answer))

    def answer(self, request):
        form = {k: v[0] for k, v in parse_qs(request.content.decode()).items()}
        self.asked.append((str(request.url), form))
        digest = hashlib.sha256(form["code_verifier"].encode()).digest()
        assert base64.urlsafe_b64encode(digest).decode().rstrip("=") == self.challenge  # PKCE
        claims = {
            "iss": "https://accounts.google.com", "aud": ENV["VERIX_GOOGLE_CLIENT_ID"], "sub": "1234567890",
            "exp": int(time.time()) + 3600, "nonce": self.nonce, "email": "owner@example.com", "email_verified": True,
            **self.claims,
        }
        body = base64.urlsafe_b64encode(json.dumps(claims).encode()).decode().rstrip("=")
        return httpx.Response(self.status, json={"id_token": f"e30.{body}.sig", "access_token": "at"})


@pytest.fixture
def google():
    return Google()


@pytest.fixture
def app(tmp_path, monkeypatch, google):
    for key, value in ENV.items():
        monkeypatch.setenv(key, value)
    return create_app(inline_jobs=True, data_dir=tmp_path / "data", vision=NullVisionProvider(), http_client=google.client)


def browser(app):
    client = TestClient(app, base_url=ORIGIN, follow_redirects=False)
    client.get("/api/health")
    return client


def start(client, google):
    response = client.get("/api/session/google")
    assert response.status_code == 302
    url = urlsplit(response.headers["location"])
    query = {k: v[0] for k, v in parse_qs(url.query).items()}
    google.nonce, google.challenge = query["nonce"], query["code_challenge"]
    return url, query


def sign_in(client, google):
    _, query = start(client, google)
    return client.get("/api/session/google/callback", params={"code": "c-1", "state": query["state"]})


def test_start_sends_the_person_to_google_with_the_right_question(app, google):
    url, query = start(browser(app), google)
    assert f"{url.scheme}://{url.netloc}{url.path}" == "https://accounts.google.com/o/oauth2/v2/auth"
    assert query["client_id"] == ENV["VERIX_GOOGLE_CLIENT_ID"] and query["response_type"] == "code"
    assert query["scope"] == "openid email" and query["code_challenge_method"] == "S256"
    assert query["redirect_uri"] == f"{ORIGIN}/api/session/google/callback"
    assert "secret" not in url.query


def test_signing_in_gives_a_session_and_the_secret_goes_only_to_google(app, google):
    client = browser(app)
    assert client.get("/api/session").json() == {"available": True, "signed_in": False, "email": None, "sign_in_url": f"{ORIGIN}/api/session/google"}
    response = sign_in(client, google)
    assert response.status_code == 302 and response.headers["location"] == f"{ORIGIN}/#/profile"
    [(address, form)] = google.asked
    assert address == "https://oauth2.googleapis.com/token" and form["client_secret"] == ENV["VERIX_GOOGLE_CLIENT_SECRET"]
    assert form["grant_type"] == "authorization_code" and form["code"] == "c-1"
    session = next(c for c in response.headers.get_list("set-cookie") if c.startswith("verix_session="))
    assert "HttpOnly" in session and "samesite=lax" in session.lower()
    assert "owner" not in session and "1234567890" not in session  # sealed, not just encoded
    assert client.get("/api/session").json()["email"] == "owner@example.com"


def test_the_browsers_invoices_move_into_the_account_and_show_on_another_device(app, google):
    laptop, phone = browser(app), browser(app)
    doc = store_doc(laptop, app, [verified("total", "100.00")], filename="laptop.png")
    sign_in(laptop, google)
    assert [d["id"] for d in laptop.get("/api/documents").json()] == [doc]
    assert phone.get("/api/documents").json() == []
    other = store_doc(phone, app, [verified("total", "200.00")], filename="phone.png")
    sign_in(phone, google)
    assert {d["id"] for d in phone.get("/api/documents").json()} == {doc, other}
    assert {d["id"] for d in laptop.get("/api/documents").json()} == {doc, other}


def test_two_accounts_never_see_each_other(app, google):
    one, two = browser(app), browser(app)
    doc = store_doc(one, app, [verified("total", "100.00")])
    sign_in(one, google)
    google.claims = {"sub": "999"}
    sign_in(two, google)
    assert two.get("/api/documents").json() == [] and two.get(f"/api/documents/{doc}").status_code == 404
    assert two.get(f"/api/documents/{doc}/image").status_code == 404


def test_signing_out_ends_access_in_this_browser_only(app, google):
    client = browser(app)
    store_doc(client, app, [verified("total", "100.00")])
    sign_in(client, google)
    assert client.delete("/api/session").status_code == 204
    assert client.get("/api/session").json()["signed_in"] is False
    assert client.get("/api/documents").json() == []
    sign_in(client, google)
    assert len(client.get("/api/documents").json()) == 1


FAILED = f"{ORIGIN}/?signin=failed#/profile"


@pytest.mark.parametrize("claims", [
    {"aud": "someone-else"}, {"iss": "https://evil.example"}, {"exp": int(time.time()) - 10}, {"nonce": "other"},
    {"sub": ""}, {"sub": None}, {"exp": "soon"},
])
def test_an_id_token_that_is_not_for_us_is_refused(app, google, claims):
    client = browser(app)
    _, query = start(client, google)
    google.claims = claims
    response = client.get("/api/session/google/callback", params={"code": "c", "state": query["state"]})
    assert response.headers["location"] == FAILED
    assert client.get("/api/session").json()["signed_in"] is False


def test_a_callback_this_browser_did_not_start_is_refused(app, google):
    """Otherwise a link could sign a person into someone else's account and collect their invoices there."""
    attacker, victim = browser(app), browser(app)
    _, query = start(attacker, google)
    params = {"code": "c", "state": query["state"]}
    assert victim.get("/api/session/google/callback", params=params).headers["location"] == FAILED
    start(victim, google)
    assert victim.get("/api/session/google/callback", params=params).headers["location"] == FAILED
    assert google.asked == []  # refused before anything is sent


def test_a_sign_in_can_be_used_once(app, google):
    client = browser(app)
    _, query = start(client, google)
    params = {"code": "c", "state": query["state"]}
    client.get("/api/session/google/callback", params=params)
    client.delete("/api/session")
    assert client.get("/api/session/google/callback", params=params).headers["location"] == FAILED


def test_cancelling_at_google_says_so(app, google):
    client = browser(app)
    start(client, google)
    response = client.get("/api/session/google/callback", params={"error": "access_denied", "state": "x"})
    assert response.headers["location"] == f"{ORIGIN}/?signin=cancelled#/profile"


@pytest.mark.parametrize("status", [400, 500])
def test_a_google_error_is_a_plain_failure(app, google, status, caplog):
    google.status = status
    assert sign_in(browser(app), google).headers["location"] == FAILED
    assert "secret-value-1" not in caplog.text


@pytest.mark.parametrize("cookie", ["", "abc", "A" * 200, "%00"])
def test_a_made_up_session_cookie_is_ignored(app, cookie):
    client = browser(app)
    response = client.get("/api/session", headers={"Cookie": f"verix_session={cookie}"})
    assert response.status_code == 200 and response.json()["signed_in"] is False


def test_an_old_session_ends(app, google, monkeypatch):
    client = browser(app)
    sign_in(client, google)
    now = time.time()
    monkeypatch.setattr("app.signin.time.time", lambda: now + 31 * 86400)
    assert client.get("/api/session").json()["signed_in"] is False


def test_no_browser_cookie_can_name_an_accounts_workspace():
    assert workspace_of("1234567890") != workspace_key("1234567890")
    assert workspace_of("1") == workspace_key("google:1")  # ':' is not allowed in a browser token


@pytest.mark.parametrize("change", [
    {"VERIX_GOOGLE_CLIENT_ID": ""}, {"VERIX_GOOGLE_CLIENT_SECRET": ""}, {"VERIX_PUBLIC_URL": ""},
    {"VERIX_PUBLIC_URL": "http://verix.example.com"}, {"VERIX_PUBLIC_URL": "https://x.example.com/path"},
    {"VERIX_PUBLIC_URL": "https://user:pw@x.example.com"}, {"VERIX_PUBLIC_URL": "nonsense"},
])
def test_a_missing_or_unsafe_setting_leaves_sign_in_off(change):
    assert config_from_env({**ENV, **change}) is None
    assert config_from_env({**ENV, "VERIX_PUBLIC_URL": "https://verix.example.com/"}).public_url == "https://verix.example.com"


def test_without_settings_the_app_works_as_before(tmp_path):
    client = TestClient(create_app(inline_jobs=True, data_dir=tmp_path / "d", vision=NullVisionProvider()))
    assert client.get("/api/session").json() == {"available": False, "signed_in": False, "email": None, "sign_in_url": None}
    assert client.get("/api/session/google").status_code == 404
    assert client.get("/api/session/google/callback").status_code == 404


def test_an_account_may_hold_more_documents_than_a_browser(app, google):
    client = browser(app)
    app.state.max_docs, app.state.max_docs_signed_in = 1, 2
    store_doc(client, app, [verified("total", "1.00")])
    assert client.post("/api/samples/clean").status_code == 409
    sign_in(client, google)
    assert client.post("/api/samples/clean").status_code == 202
    assert client.post("/api/samples/clean").status_code == 409
