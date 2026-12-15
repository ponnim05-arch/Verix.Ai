"""In-memory abuse limits: a per-workspace sliding window. State is per process and not persisted."""

import math
import threading
import time
from collections import deque
from collections.abc import Callable, Mapping

DEFAULT_UPLOADS_PER_10MIN = 20
MAX_UPLOADS_PER_10MIN = 10_000
WINDOW_SECONDS = 600


def limit_from_env(env: Mapping[str, str]) -> int:
    """VERIX_UPLOADS_PER_10MIN: 0 turns the limit off; anything unusable falls back to the default."""
    raw = (env.get("VERIX_UPLOADS_PER_10MIN") or "").strip()
    if not raw.isdigit():
        return DEFAULT_UPLOADS_PER_10MIN
    value = int(raw)
    return value if value <= MAX_UPLOADS_PER_10MIN else DEFAULT_UPLOADS_PER_10MIN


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
