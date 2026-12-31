"""Lightweight per-client rate limits for the public write endpoints (COCH-45).

A sliding window in memory: each (route, client address) keeps the times of its recent requests;
one more than the limit inside the window answers 429 with `Retry-After` (whole seconds until the
oldest request leaves the window). Rejected requests are not counted, so a client that waits as
told always gets through. It protects the 2-core host from a runaway loop or a scripted flood,
not from a distributed attack, and the limits are wide enough for a phone importing years of runs
in 50-run batches or reconnecting after a tunnel.

The client address is the one uvicorn resolved: behind Caddy on the same host (127.0.0.1, the
production setup) it is the caller's address from `X-Forwarded-For`.

Configured per route with `COACHW_RATE_LIMIT_<NAME>` = requests per minute; 0 turns a route's
limit off, `COACHW_RATE_LIMIT_ENABLED=0` turns them all off. Logs carry only the route name.
"""

from __future__ import annotations

import logging
import math
import os
from collections import deque
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field

logger = logging.getLogger("coachw.api.ratelimit")

WINDOW_S = 60.0
MAX_TRACKED_CLIENTS = 20_000
"""Above this, idle keys are dropped first; then the oldest, so memory stays bounded."""

# (method, path) -> route name; defaults in requests per minute per client address
ROUTES: dict[tuple[str, str], str] = {
    ("POST", "/v1/auth/apple"): "AUTH_APPLE",
    ("POST", "/v1/auth/refresh"): "AUTH_REFRESH",
    ("POST", "/v1/session"): "SESSION",
    ("POST", "/v1/running-page/workouts"): "WORKOUTS",
}
DEFAULT_LIMITS: dict[str, int] = {
    "AUTH_APPLE": 20,
    "AUTH_REFRESH": 60,
    "SESSION": 30,
    # 120 batches of 50 runs a minute: a 6000-run history imports in about a minute
    "WORKOUTS": 120,
}


@dataclass(frozen=True, slots=True)
class RateLimitSettings:
    limits: Mapping[str, int] = field(default_factory=lambda: dict(DEFAULT_LIMITS))
    """Requests per minute per client address; 0 or missing: unlimited."""

    @classmethod
    def from_env(cls, env: Mapping[str, str] = os.environ) -> RateLimitSettings:
        if env.get("COACHW_RATE_LIMIT_ENABLED", "1").strip().lower() in ("0", "false", "no", "off"):
            return cls(limits={})
        limits = {}
        for name, default in DEFAULT_LIMITS.items():
            var = f"COACHW_RATE_LIMIT_{name}"
            raw = env.get(var, "").strip()
            try:
                value = int(raw) if raw else default
            except ValueError:
                raise ValueError(f"{var} must be requests per minute (0 = no limit)") from None
            if value < 0:
                raise ValueError(f"{var} must not be negative")
            limits[name] = value
        return cls(limits=limits)


class RateLimiter:
    def __init__(
        self,
        settings: RateLimitSettings,
        clock: Callable[[], float],
        window_s: float = WINDOW_S,
    ) -> None:
        self._limits = {k: v for k, v in settings.limits.items() if v > 0}
        self._clock = clock
        self._window_s = window_s
        self._hits: dict[tuple[str, str], deque[float]] = {}

    def route(self, method: str, path: str) -> str | None:
        name = ROUTES.get((method, path.rstrip("/") or "/"))
        return name if name in self._limits else None

    def check(self, route: str, client: str) -> int | None:
        """Count one request; None when allowed, else the seconds to wait."""
        limit = self._limits.get(route)
        if limit is None:
            return None
        now = self._clock()
        key = (route, client)
        hits = self._hits.get(key)
        if hits is None:
            if len(self._hits) >= MAX_TRACKED_CLIENTS:
                self._prune(now)
            hits = self._hits[key] = deque()
        while hits and hits[0] <= now - self._window_s:
            hits.popleft()
        if len(hits) >= limit:
            return max(1, math.ceil(hits[0] + self._window_s - now))
        hits.append(now)
        return None

    def _prune(self, now: float) -> None:
        self._hits = {k: q for k, q in self._hits.items() if q and q[-1] > now - self._window_s}
        while len(self._hits) >= MAX_TRACKED_CLIENTS:
            del self._hits[next(iter(self._hits))]
