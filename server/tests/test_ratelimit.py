"""Per-client rate limits on the public write endpoints (COCH-45). No database needed."""

import uuid

import pytest
from fastapi.testclient import TestClient

from coachw.api.app import create_app
from coachw.api.config import ApiSettings
from coachw.api.ratelimit import DEFAULT_LIMITS, RateLimiter, RateLimitSettings

ALICE = "alice-invite-01"
ENV = {
    "LIVEKIT_API_KEY": "testkey",
    "LIVEKIT_API_SECRET": "testsecret-testsecret-testsecret-0",
    "LIVEKIT_URL": "ws://livekit:7880",
    "COACHW_INVITES": f"{ALICE}:Alice:600",
    "COACHW_SESSION_MAX_MINUTES": "1",
}


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


class Coaches:
    async def __call__(self, room: str) -> bool:
        return True


def make(clock: Clock, **env: str) -> TestClient:
    return TestClient(
        create_app(ApiSettings.from_env({**ENV, **env}), has_coach=Coaches(), rate_clock=clock)
    )


def session(client: TestClient):
    return client.post("/v1/session", json={"invite_code": ALICE, "athlete_id": str(uuid.uuid4())})


def test_settings_defaults_and_overrides():
    assert RateLimitSettings.from_env({}).limits == DEFAULT_LIMITS
    s = RateLimitSettings.from_env(
        {"COACHW_RATE_LIMIT_SESSION": "5", "COACHW_RATE_LIMIT_WORKOUTS": "0"}
    )
    assert s.limits["SESSION"] == 5 and s.limits["WORKOUTS"] == 0
    assert RateLimitSettings.from_env({"COACHW_RATE_LIMIT_ENABLED": "0"}).limits == {}
    for bad in ("-1", "lots"):
        with pytest.raises(ValueError, match="COACHW_RATE_LIMIT_SESSION"):
            RateLimitSettings.from_env({"COACHW_RATE_LIMIT_SESSION": bad})


def test_sliding_window_per_route_and_client():
    clock = Clock()
    limiter = RateLimiter(RateLimitSettings({"SESSION": 3, "AUTH_APPLE": 1}), clock)
    assert [limiter.check("SESSION", "1.1.1.1") for _ in range(3)] == [None, None, None]
    assert limiter.check("SESSION", "1.1.1.1") == 60
    assert limiter.check("SESSION", "2.2.2.2") is None  # another client
    assert limiter.check("AUTH_APPLE", "1.1.1.1") is None  # another route
    clock.now += 59.5
    assert limiter.check("SESSION", "1.1.1.1") == 1  # rounds up, never 0
    clock.now += 0.5
    assert limiter.check("SESSION", "1.1.1.1") is None  # the first request left the window
    assert limiter.check("WORKOUTS", "1.1.1.1") is None  # unlisted: unlimited


def test_only_listed_routes_are_limited():
    limiter = RateLimiter(RateLimitSettings(), Clock())
    assert limiter.route("POST", "/v1/auth/apple") == "AUTH_APPLE"
    assert limiter.route("POST", "/v1/auth/refresh/") == "AUTH_REFRESH"
    assert limiter.route("POST", "/v1/running-page/workouts") == "WORKOUTS"
    assert limiter.route("GET", "/v1/running-page/workouts") is None  # the export
    assert limiter.route("POST", "/livekit/webhook") is None
    assert limiter.route("GET", "/v1/me/dashboard") is None


def test_too_many_requests_get_429_with_retry_after():
    clock = Clock()
    client = make(clock, COACHW_RATE_LIMIT_SESSION="2")
    assert session(client).status_code == 200
    assert session(client).status_code == 200
    r = session(client)
    assert r.status_code == 429 and r.headers["Retry-After"] == "60"
    assert "too many requests" in r.json()["detail"]
    clock.now += 61
    assert session(client).status_code == 200


def test_sign_in_and_refresh_are_limited_before_any_work():
    clock = Clock()
    client = make(clock, COACHW_RATE_LIMIT_AUTH_APPLE="1", COACHW_RATE_LIMIT_AUTH_REFRESH="1")
    # no JWT_SECRET here: 503, but still counted
    assert client.post("/v1/auth/apple", json={"identity_token": "x"}).status_code == 503
    assert client.post("/v1/auth/apple", json={"identity_token": "x"}).status_code == 429
    assert client.post("/v1/auth/refresh", json={"refresh_token": "x"}).status_code == 503
    assert client.post("/v1/auth/refresh", json={"refresh_token": "x"}).status_code == 429


def test_limits_can_be_turned_off():
    clock = Clock()
    client = make(clock, COACHW_RATE_LIMIT_ENABLED="0", COACHW_RATE_LIMIT_SESSION="1")
    assert all(session(client).status_code == 200 for _ in range(5))


def test_default_session_limit_leaves_room_for_reconnects():
    clock = Clock()
    client = make(clock)
    # a phone that drops and reconnects every few seconds through a tunnel for a minute
    assert all(session(client).status_code == 200 for _ in range(DEFAULT_LIMITS["SESSION"]))
    assert session(client).status_code == 429
