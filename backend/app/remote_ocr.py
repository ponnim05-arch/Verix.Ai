"""An optional SECOND OCR engine (PaddleOCR) run as a separate service on a host with enough memory (`ocr_service/`).

Off unless VERIX_OCR_SERVICE_URL and VERIX_OCR_SERVICE_TOKEN are both set. The page image is sent (HTTPS, a bearer secret,
certificate checks on) to that service ONLY when it is configured; any failure gives None and the built-in Tesseract read
stands alone. The service's words go through the same `extract_candidates` as Tesseract's; `merge_candidates` decides what
the two engines' candidates become (see its docstring). Never raises.
"""

import math
import re
import threading
import time
from dataclasses import dataclass
from datetime import date
from urllib.parse import urlsplit

import cv2
import httpx
import numpy as np

from app.confidence import ACCEPT_THRESHOLD
from app.extract import _GSTIN, AMOUNT_FIELDS, Candidate, parse_rate
from app.money import parse_amount
from app.ocr import Word
from app.rules import check_date

ENV_URL, ENV_TOKEN, ENV_TIMEOUT = "VERIX_OCR_SERVICE_URL", "VERIX_OCR_SERVICE_TOKEN", "VERIX_OCR_SERVICE_TIMEOUT"
DEFAULT_TIMEOUT, MAX_TIMEOUT = 30.0, 120.0
MAX_WORDS = 5000
MAX_WORD_CHARS = 200
LOCAL_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})
UNTRUSTED_CONF = ACCEPT_THRESHOLD - 0.01  # a text reading only one engine vouches for stays below the accept level
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")
# A free host puts the service to sleep; while it wakes, the platform answers these. Waited out inside the timeout.
STARTING = frozenset({502, 503, 504})
RETRY_PAUSES = (3.0, 7.0, 15.0, 30.0)
_sleep = time.sleep


@dataclass(frozen=True)
class RemoteConfig:
    url: str  # no trailing slash
    token: str
    timeout: float


def config_from_env(env) -> RemoteConfig | None:
    """The service settings, or None (off) when a value is missing or unsafe: https only (plain http only to this machine
    or to a one-word container-network name such as `ocr` in docker compose, which can never be a public host), no
    credentials in the address, no query or fragment."""
    url, token = (env.get(ENV_URL) or "").strip(), (env.get(ENV_TOKEN) or "").strip()
    if not url or not token:
        return None
    try:
        parts = urlsplit(url)
        host = parts.hostname
        parts.port  # noqa: B018  (raises ValueError on a bad port)
    except ValueError:
        return None
    if not host or parts.username or parts.password or parts.query or parts.fragment:
        return None
    private = host in LOCAL_HOSTS or ("." not in host and ":" not in host)  # this machine, or a container-network name
    if parts.scheme != "https" and not (parts.scheme == "http" and private):
        return None
    try:
        timeout = float(env.get(ENV_TIMEOUT) or DEFAULT_TIMEOUT)
    except ValueError:
        timeout = DEFAULT_TIMEOUT
    if not (1.0 <= timeout <= MAX_TIMEOUT):
        timeout = DEFAULT_TIMEOUT
    return RemoteConfig(url=url.rstrip("/"), token=token, timeout=timeout)


def _word(raw, width: int, height: int) -> Word | None:
    if not isinstance(raw, dict):
        return None
    text, conf, box = raw.get("text"), raw.get("conf"), raw.get("bbox")
    if not isinstance(text, str) or not text.strip() or len(text) > MAX_WORD_CHARS or _CONTROL.search(text):
        return None
    if isinstance(conf, bool) or not isinstance(conf, (int, float)) or not math.isfinite(conf):
        return None
    if not isinstance(box, list) or len(box) != 4 or not all(isinstance(v, (int, float)) and math.isfinite(v) for v in box):
        return None
    x0, x1 = max(0, min(round(box[0]), width)), max(0, min(round(box[2]), width))
    y0, y1 = max(0, min(round(box[1]), height)), max(0, min(round(box[3]), height))
    if x1 <= x0 or y1 <= y0:
        return None
    return Word(text.strip(), max(0.0, min(1.0, float(conf))), (x0, y0, x1, y1))


def wake(config: RemoteConfig) -> threading.Thread:
    """Nudge a sleeping service (its health route needs no secret) without waiting for it. Never raises."""
    def ping() -> None:
        try:
            httpx.get(f"{config.url}/health", timeout=config.timeout)
        except Exception:  # still asleep or unreachable: the real request will say so if it matters
            pass

    thread = threading.Thread(target=ping, daemon=True, name="verix-wake-ocr")
    thread.start()
    return thread


def _post(http: httpx.Client, config: RemoteConfig, png: bytes) -> httpx.Response | None:
    """One answer from the service, asking again while it is still starting and the timeout allows."""
    started, waited = time.monotonic(), 0.0

    def left() -> float:
        return config.timeout - max(waited, time.monotonic() - started)

    for pause in (*RETRY_PAUSES, None):
        try:
            response = http.post(
                f"{config.url}/ocr", content=png,
                headers={"authorization": f"Bearer {config.token}", "content-type": "image/png"},
                timeout=max(1.0, left()),
            )
        except httpx.ConnectError:
            response = None
        if response is not None and response.status_code not in STARTING:
            return response
        if pause is None or pause >= left():
            return response
        _sleep(pause)
        waited += pause
    return None


def remote_words(image: np.ndarray, config: RemoteConfig, client: httpx.Client | None = None) -> list[Word] | None:
    """The service's words for `image` (page coordinates), or None when it could not be reached or answered badly."""
    try:
        ok, png = cv2.imencode(".png", image)
        if not ok:
            return None
        own = client is None
        http = client or httpx.Client(timeout=config.timeout)
        try:
            response = _post(http, config, png.tobytes())
        finally:
            if own:
                http.close()
        if response is None or response.status_code != 200:
            return None
        body = response.json()
        raw = body.get("words") if isinstance(body, dict) else None
        if not isinstance(raw, list) or len(raw) > MAX_WORDS:
            return None
        height, width = image.shape[:2]
        return [w for w in (_word(r, width, height) for r in raw) if w is not None]
    except Exception:  # the secret may be in the exception text: say nothing, fall back to the built-in OCR
        return None


# --- what two engines' candidates become -------------------------------------------------------------------------------------

RULE_PREFERRED = AMOUNT_FIELDS | {"date", "tax_rate", "gstin"}  # fields a rule judges: the engine that reads them cleanly wins


def _plausible(field: str, text: str, today: date) -> bool:
    if field in AMOUNT_FIELDS:
        return parse_amount(text) is not None
    if field == "date":
        return check_date(text, today).passed
    if field == "tax_rate":
        return parse_rate(text) is not None
    return bool(_GSTIN.match(text.strip()))  # gstin


def _key(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", text.lower())


def same_text(one: str, other: str) -> bool:
    """Two readings of a text field are the same letters and digits (case, spaces and punctuation aside)."""
    return bool(_key(one)) and _key(one) == _key(other)


def merge_candidates(
    local: dict[str, Candidate], remote: dict[str, Candidate], today: date
) -> tuple[dict[str, Candidate], set[str]]:
    """Combine the built-in (Tesseract) and the remote (PaddleOCR) candidates field by field. Returns the candidates and
    the text fields on which the two engines AGREE.

    - A field a rule judges (amounts, date, tax rate, GSTIN): the remote reading is used when it is usable (a number, a real
      date, a rate, a GSTIN layout), else the local one; the rule still decides whether it is stored. Measured: PaddleOCR
      kept the decimal points and digits that Tesseract lost on blurred pages (24 of 30 against 17 right).
    - A text field no rule checks (names, invoice number, address): PaddleOCR reports near-1.0 scores for almost
      everything, so it is never trusted alone. Equal text from both engines is agreement (the pipeline then verifies it, as
      two independent readings); texts that differ (neither containing the other) cap the local confidence below the accept
      level; one containing the other (a logo word read into the name) changes nothing; a field only the remote engine found
      is kept below the accept level.
    """
    merged = dict(local)
    agreed: set[str] = set()
    for field, theirs in remote.items():
        ours = local.get(field)
        if field in RULE_PREFERRED:
            if _plausible(field, theirs.text, today):
                merged[field] = theirs
            continue
        if ours is None:
            merged[field] = Candidate(field, theirs.text, min(theirs.conf, UNTRUSTED_CONF), theirs.bbox)
            continue
        a, b = _key(ours.text), _key(theirs.text)
        if not a or not b:
            continue
        if a == b:
            agreed.add(field)
            merged[field] = Candidate(field, ours.text, max(ours.conf, ACCEPT_THRESHOLD), ours.bbox)
        elif a not in b and b not in a:
            merged[field] = Candidate(field, ours.text, min(ours.conf, UNTRUSTED_CONF), ours.bbox)
    return merged, agreed
