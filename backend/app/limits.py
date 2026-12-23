"""In-memory abuse limits: a per-workspace sliding window. State is per process and not persisted."""

import ipaddress
import math
import threading
import time
from collections import deque
from collections.abc import Callable, Mapping

DEFAULT_UPLOADS_PER_10MIN = 20
DEFAULT_UPLOADS_PER_IP_10MIN = 60
MAX_UPLOADS_PER_10MIN = 10_000
DEFAULT_MAX_DOCS_PER_WORKSPACE = 200
DEFAULT_MAX_DOCS_SIGNED_IN = 1000  # a year of a small shop; Turso's free 5 GB are shared by everyone
DEFAULT_MAX_OCR_JOBS = 2
MAX_OCR_JOBS = 16
DEFAULT_HISTORY_MAX_DOCS = 100
WINDOW_SECONDS = 600


def _int_setting(env: Mapping[str, str], name: str, default: int, maximum: int, minimum: int = 0) -> int:
    """A whole number between minimum and maximum; anything else (text, negative, non-ASCII digits) is the default."""
    raw = (env.get(name) or "").strip()
    if not (raw.isascii() and raw.isdigit()):
        return default
    value = int(raw)
    return value if minimum <= value <= maximum else default


def limit_from_env(env: Mapping[str, str]) -> int:
    """VERIX_UPLOADS_PER_10MIN: 0 turns the limit off; anything unusable falls back to the default."""
    return _int_setting(env, "VERIX_UPLOADS_PER_10MIN", DEFAULT_UPLOADS_PER_10MIN, MAX_UPLOADS_PER_10MIN)


def ip_limit_from_env(env: Mapping[str, str]) -> int:
    """VERIX_UPLOADS_PER_IP_10MIN: per client address, 0 = off."""
    return _int_setting(env, "VERIX_UPLOADS_PER_IP_10MIN", DEFAULT_UPLOADS_PER_IP_10MIN, MAX_UPLOADS_PER_10MIN)


def max_docs_from_env(env: Mapping[str, str]) -> int:
    """VERIX_MAX_DOCS_PER_WORKSPACE: stored documents per workspace, 0 = off."""
    return _int_setting(env, "VERIX_MAX_DOCS_PER_WORKSPACE", DEFAULT_MAX_DOCS_PER_WORKSPACE, 1_000_000)


def max_docs_signed_in_from_env(env: Mapping[str, str]) -> int:
    """VERIX_MAX_DOCS_SIGNED_IN: stored documents per signed-in account, 0 = off."""
    return _int_setting(env, "VERIX_MAX_DOCS_SIGNED_IN", DEFAULT_MAX_DOCS_SIGNED_IN, 1_000_000)


def max_ocr_jobs_from_env(env: Mapping[str, str]) -> int:
    """VERIX_MAX_OCR_JOBS: parallel OCR jobs, at least 1."""
    return _int_setting(env, "VERIX_MAX_OCR_JOBS", DEFAULT_MAX_OCR_JOBS, MAX_OCR_JOBS, minimum=1)


def history_max_from_env(env: Mapping[str, str]) -> int:
    """VERIX_HISTORY_MAX_DOCS: how many earlier documents of a workspace the history lookup reads, 0 = none."""
    return _int_setting(env, "VERIX_HISTORY_MAX_DOCS", DEFAULT_HISTORY_MAX_DOCS, 10_000)


def trust_proxy_from_env(env: Mapping[str, str]) -> bool:
    return (env.get("VERIX_TRUST_PROXY") or "").strip() == "1"


def client_ip(peer: str | None, forwarded_for: str | None, trust_proxy: bool) -> str:
    """The address a request counts against.

    The socket peer, unless the deployment says a trusted proxy sits in front (VERIX_TRUST_PROXY=1). Then
    the LAST X-Forwarded-For entry is used: it is the one the proxy appended, while anything before it
    can be written by the client. A header that is missing or not an address falls back to the peer.
    """
    if trust_proxy and forwarded_for:
        last = forwarded_for.split(",")[-1].strip()
        try:
            return str(ipaddress.ip_address(last))
        except ValueError:
            pass
    return peer or "unknown"


class SlidingWindowLimiter:
    def __init__(
        self,
        limit: int,
        window: float = WINDOW_SECONDS,
        clock: Callable[[], float] = time.monotonic,
        max_keys: int = 10_000,
    ):
        self.limit = limit
        self.window = window
        self._clock = clock
        self._max_keys = max_keys
        self._hits: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def hit(self, key: str) -> int | None:
        """Record one use. None = allowed; otherwise the whole seconds to wait (rejected hits are not recorded)."""
        if self.limit <= 0:
            return None
        now = self._clock()
        with self._lock:
            if key not in self._hits and len(self._hits) >= self._max_keys:
                self._forget_idle(now)
            queue = self._hits.setdefault(key, deque())
            while queue and queue[0] <= now - self.window:
                queue.popleft()
            if len(queue) >= self.limit:
                return max(1, math.ceil(queue[0] + self.window - now))
            queue.append(now)
            return None

    def _forget_idle(self, now: float) -> None:
        for key in [k for k, q in self._hits.items() if not q or q[-1] <= now - self.window]:
            del self._hits[key]

    def tracked_keys(self) -> int:
        with self._lock:
            return len(self._hits)
