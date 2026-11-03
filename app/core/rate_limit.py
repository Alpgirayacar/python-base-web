"""In-memory sliding-window rate limiter (docs/security.md, AuthN).

One process, one memory: good for the sign-in and contact endpoints of a single application
container (one worker). A deployment with several replicas puts a shared limiter (Redis, or the
reverse proxy / Cloudflare) in front instead; the `RateLimiter` interface stays the same.
"""

import threading
import time
from abc import ABC, abstractmethod
from collections import deque
from collections.abc import Callable

MAX_KEYS = 50_000  # a flood of distinct addresses cannot fill the memory


class RateLimiter(ABC):
    @abstractmethod
    def hit(self, key: str) -> bool:
        """Count one request for `key`; False when the limit is already reached."""


class SlidingWindowRateLimiter(RateLimiter):
    def __init__(
        self,
        limit: int,
        window_seconds: float = 60.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._limit = limit
        self._window = window_seconds
        self._clock = clock
        self._hits: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def hit(self, key: str) -> bool:
        now = self._clock()
        with self._lock:
            hits = self._hits.get(key)
            if hits is None:
                if len(self._hits) >= MAX_KEYS:
                    self._prune(now)
                hits = self._hits.setdefault(key, deque())
            while hits and now - hits[0] >= self._window:
                hits.popleft()
            if len(hits) >= self._limit:
                return False
            hits.append(now)
            return True

    def _prune(self, now: float) -> None:
        stale = [k for k, v in self._hits.items() if not v or now - v[-1] >= self._window]
        for key in stale:
            del self._hits[key]
        if len(self._hits) >= MAX_KEYS:
            self._hits.clear()
