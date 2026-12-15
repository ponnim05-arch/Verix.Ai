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
DEFAULT_MAX_OCR_JOBS = 2
MAX_OCR_JOBS = 16
DEFAULT_RECOVERY_ATTEMPTS = 3
DEFAULT_MANUAL_RECOVERY_ATTEMPTS = 5
MAX_RECOVERY_ATTEMPTS = 10
DEFAULT_MAX_RECOVERY_RUNS = 3
MAX_RECOVERY_RUNS = 100
DEFAULT_MANUAL_RECOVERY_SECONDS = 45
MAX_MANUAL_RECOVERY_SECONDS = 600
DEFAULT_RECOVERIES_PER_10MIN = 30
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


def max_ocr_jobs_from_env(env: Mapping[str, str]) -> int:
    """VERIX_MAX_OCR_JOBS: parallel OCR jobs, at least 1."""
    return _int_setting(env, "VERIX_MAX_OCR_JOBS", DEFAULT_MAX_OCR_JOBS, MAX_OCR_JOBS, minimum=1)


def recovery_attempts_from_env(env: Mapping[str, str]) -> int:
    """VERIX_RECOVERY_ATTEMPTS: re-read attempts per failing field in the initial pipeline (1 to 10, default 3)."""
    return _int_setting(env, "VERIX_RECOVERY_ATTEMPTS", DEFAULT_RECOVERY_ATTEMPTS, MAX_RECOVERY_ATTEMPTS, minimum=1)


def manual_recovery_attempts_from_env(env: Mapping[str, str]) -> int:
    """VERIX_MANUAL_RECOVERY_ATTEMPTS: attempts per field in a manual recovery run (1 to 10, default 5)."""
    return _int_setting(
        env, "VERIX_MANUAL_RECOVERY_ATTEMPTS", DEFAULT_MANUAL_RECOVERY_ATTEMPTS, MAX_RECOVERY_ATTEMPTS, minimum=1
    )


def manual_recovery_seconds_from_env(env: Mapping[str, str]) -> int:
    """VERIX_MANUAL_RECOVERY_SECONDS: time limit of one manual recovery run (1 to 600, default 45); checked between fields."""
    return _int_setting(
        env, "VERIX_MANUAL_RECOVERY_SECONDS", DEFAULT_MANUAL_RECOVERY_SECONDS, MAX_MANUAL_RECOVERY_SECONDS, minimum=1
    )


def max_recovery_runs_from_env(env: Mapping[str, str]) -> int:
    """VERIX_MAX_RECOVERY_RUNS: manual recovery runs allowed per document (1 to 100, default 3)."""
    return _int_setting(env, "VERIX_MAX_RECOVERY_RUNS", DEFAULT_MAX_RECOVERY_RUNS, MAX_RECOVERY_RUNS, minimum=1)


def recoveries_limit_from_env(env: Mapping[str, str]) -> int:
    """VERIX_RECOVERIES_PER_10MIN: manual recovery runs per workspace per 10 minutes, 0 = off (default 30)."""
    return _int_setting(env, "VERIX_RECOVERIES_PER_10MIN", DEFAULT_RECOVERIES_PER_10MIN, MAX_UPLOADS_PER_10MIN)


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
