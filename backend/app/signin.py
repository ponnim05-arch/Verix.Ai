"""Sign in with Google: the OpenID Connect server flow, so no Google script runs on the page.

The browser goes to Google and comes back with a one-time code; this server swaps the code for an ID token directly with
Google over TLS, authenticated by the client secret, which is why the token needs no signature check here (Google's
"OpenID Connect" guide, "Obtain user information from the ID token"). Its issuer, audience, expiry and nonce are checked.
Both cookies are sealed with the server's AES key: a person cannot read or change them.
"""

import base64
import hashlib
import json
import logging
import secrets
import time
from dataclasses import dataclass
from urllib.parse import urlencode, urlsplit

import httpx

from app.crypto import DecryptionError, Vault

log = logging.getLogger("verix.signin")
AUTHORIZE = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN = "https://oauth2.googleapis.com/token"
ISSUERS = ("https://accounts.google.com", "accounts.google.com")
SESSION_COOKIE, FLOW_COOKIE = "verix_session", "verix_signin"
SESSION_SECONDS, FLOW_SECONDS = 30 * 86400, 600
CALLBACK = "/api/session/google/callback"


class SignInFailed(Exception):
    """The sign-in could not be completed. The message names the step, never a value."""


@dataclass(frozen=True)
class GoogleConfig:
    client_id: str
    client_secret: str
    public_url: str  # the address people open VERIX at, no trailing slash

    @property
    def redirect_uri(self) -> str:
        return self.public_url + CALLBACK


def config_from_env(env) -> GoogleConfig | None:
    """None (sign-in is off) unless all three settings are there and the address is a plain https origin (plain http
    only for this machine)."""
    client_id, secret, url = (
        (env.get(name) or "").strip()
        for name in ("VERIX_GOOGLE_CLIENT_ID", "VERIX_GOOGLE_CLIENT_SECRET", "VERIX_PUBLIC_URL")
    )
    try:
        parts = urlsplit(url)
        local = parts.hostname in ("localhost", "127.0.0.1")
        parts.port  # noqa: B018  (raises ValueError on a bad port)
    except ValueError:
        return None
    if not (client_id and secret and parts.hostname) or parts.username or parts.password:
        return None
    if parts.path.strip("/") or parts.query or parts.fragment:
        return None
    if parts.scheme != "https" and not (parts.scheme == "http" and local):
        return None
    return GoogleConfig(client_id, secret, f"{parts.scheme}://{parts.netloc}")


def workspace_of(sub: str) -> str:
    """The account's workspace. A browser's cookie token can never contain ':', so none can hash to an account's."""
    return hashlib.sha256(f"google:{sub}".encode()).hexdigest()


def _seal(vault: Vault, purpose: str, payload: dict, seconds: int) -> str:
    data = json.dumps({**payload, "exp": int(time.time()) + seconds}).encode()
    return base64.urlsafe_b64encode(vault.encrypt(data, f"cookie:{purpose}".encode())).decode()


def _unseal(vault: Vault, purpose: str, text: str) -> dict | None:
    try:
        payload = json.loads(vault.decrypt(base64.urlsafe_b64decode(text.encode()), f"cookie:{purpose}".encode()))
    except (DecryptionError, ValueError):  # made up, damaged, or sealed with an older key
        return None
    return payload if payload["exp"] > time.time() else None


def session_cookie(vault: Vault, sub: str, email: str | None) -> str:
    return _seal(vault, SESSION_COOKIE, {"workspace": workspace_of(sub), "email": email}, SESSION_SECONDS)


def read_session(vault: Vault, cookie: str) -> dict | None:
    """{"workspace", "email"} of a valid session cookie, else None."""
    return _unseal(vault, SESSION_COOKIE, cookie) if cookie else None


def start(config: GoogleConfig, vault: Vault) -> tuple[str, str]:
    """(where to send the browser, the cookie that ties the answer to this browser)."""
    state, nonce, verifier = (secrets.token_urlsafe(32) for _ in range(3))
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    query = urlencode({
        "client_id": config.client_id, "redirect_uri": config.redirect_uri, "response_type": "code",
        "scope": "openid email", "state": state, "nonce": nonce, "code_challenge": challenge,
        "code_challenge_method": "S256", "prompt": "select_account",
    })
    flow = _seal(vault, FLOW_COOKIE, {"state": state, "nonce": nonce, "verifier": verifier}, FLOW_SECONDS)
    return f"{AUTHORIZE}?{query}", flow


def finish(
    config: GoogleConfig, vault: Vault, cookie: str, code: str, state: str, client: httpx.Client | None = None
) -> tuple[str, str | None]:
    """(Google's stable id of the person, their e-mail address) for the code Google sent back. Raises SignInFailed."""
    flow = _unseal(vault, FLOW_COOKIE, cookie) if cookie else None
    if flow is None or not code or not secrets.compare_digest(flow["state"].encode(), state.encode()):
        raise SignInFailed("the answer does not belong to a sign-in started in this browser")
    try:
        response = (client or httpx).post(TOKEN, data={
            "code": code, "client_id": config.client_id, "client_secret": config.client_secret,
            "redirect_uri": config.redirect_uri, "grant_type": "authorization_code", "code_verifier": flow["verifier"],
        }, timeout=15)
        response.raise_for_status()
        body = response.json()["id_token"].split(".")[1]
        claims = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
        fresh = claims["exp"] > time.time()
    except (httpx.HTTPError, ValueError, KeyError, IndexError, TypeError, AttributeError) as exc:
        raise SignInFailed(f"Google's answer could not be used ({type(exc).__name__})") from None
    ours = claims.get("iss") in ISSUERS and claims.get("aud") == config.client_id and claims.get("nonce") == flow["nonce"]
    sub = claims.get("sub")
    if not (fresh and ours and isinstance(sub, str) and sub):
        raise SignInFailed("the ID token is not for this sign-in")
    email = claims.get("email")
    proven = claims.get("email_verified") in (True, "true")  # an organization knows its people by this address
    return sub, email.lower() if isinstance(email, str) and proven else None
