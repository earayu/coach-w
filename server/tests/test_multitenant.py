"""Open sign-up, many runners: everyone's HealthKit runs land in their own records and nothing
of theirs reaches the owner's running_page (COCH-45, the COCH-41 403). Synthetic runs only."""

import uuid

import pytest
from fastapi.testclient import TestClient
from test_auth import FakeApple, apple_token
from test_running_page import Dispatches

from coachw.api.app import create_app
from coachw.api.config import ApiSettings
from coachw.auth.apple import AppleKeys

OWNER_INVITE = "owner-invite-01"
SEED_INVITE = "seed-invite-002"  # a friend from the invite days, not on the allowlist
OWNER = str(uuid.uuid4())
SEED = str(uuid.uuid4())
READ_TOKEN = "read-token-0123456789abcdef"

ENV = {
    "LIVEKIT_API_KEY": "testkey",
    "LIVEKIT_API_SECRET": "testsecret-testsecret-testsecret-0",
    "LIVEKIT_URL": "ws://livekit:7880",
    "COACHW_INVITES": f"{OWNER_INVITE}:n-owner:30,{SEED_INVITE}:n-seed:30",
    "RUNNING_PAGE_ALLOWED_ATHLETE_IDS": OWNER,
    "RUNNING_PAGE_READ_TOKEN": READ_TOKEN,
    "JWT_SECRET": "x" * 48,
    "APPLE_BUNDLE_ID": "com.earayu.coachw",
}


def run(external_id: str, km: float, day: int = 1) -> dict:
    return {
        "id": external_id,
        "name": "Outdoor Run",
        "start": f"2026-12-{day:02d} 06:00:00 +0800",
        "end": f"2026-12-{day:02d} 06:40:00 +0800",
        "duration": 2400,
        "distance": {"qty": km, "units": "km"},
    }


@pytest.fixture
def dispatches() -> Dispatches:
    return Dispatches()


@pytest.fixture
def client(database, dispatches) -> TestClient:
    app = create_app(
        ApiSettings.from_env(ENV),
        running_page_dispatch=dispatches,
        database=database,
        apple_keys=AppleKeys(FakeApple()),
    )
    return TestClient(app)


def sign_in(client, sub: str) -> dict:
    r = client.post("/v1/auth/apple", json={"identity_token": apple_token(sub)})
    assert r.status_code == 200, r.text
    return r.json()


def bearer(session: dict) -> dict:
    return {"Authorization": f"Bearer {session['access_token']}"}


def upload_bearer(client, session, workouts, **extra):
    return client.post(
        "/v1/running-page/workouts", headers=bearer(session), json={"workouts": workouts, **extra}
    )


def upload_invite(client, code, athlete, workouts):
    return client.post(
        "/v1/running-page/workouts",
        json={"invite_code": code, "athlete_id": athlete, "workouts": workouts},
    )


def km_of(dashboard: dict) -> list[float]:
    return sorted(r["distance_m"] / 1000 for r in dashboard["runs"])


def exported(client) -> list[dict]:
    r = client.get("/v1/running-page/workouts", headers={"Authorization": f"Bearer {READ_TOKEN}"})
    assert r.status_code == 200
    return r.json()["data"]["workouts"]


def test_a_new_apple_runner_syncs_sees_shares_and_never_publishes(client, dispatches):
    # the owner keeps publishing to running_page as before
    assert upload_invite(client, OWNER_INVITE, OWNER, [run("o1", 10.0)]).json()["sync_requested"]
    assert dispatches.count == 1

    # a brand-new runner from the App Store, not on any allowlist
    runner = sign_in(client, "000901.new-runner")
    r = upload_bearer(client, runner, [run("hk-1", 5.0, 2), run("hk-2", 7.5, 3)])
    assert r.status_code == 200, r.text
    assert r.json()["created"] == 2
    assert r.json()["sync_requested"] is False and r.json()["sync_triggered"] is False

    # their dashboard has the runs at once, and only theirs
    dash = client.get("/v1/me/dashboard", headers=bearer(runner)).json()
    assert km_of(dash) == [5.0, 7.5]

    # they open a public page: it shows their runs and nobody else's
    patch = client.patch(
        "/v1/me/profile", headers=bearer(runner), json={"handle": "new-runner", "is_public": True}
    )
    assert patch.status_code == 200, patch.text
    public = client.get("/v1/u/new-runner/dashboard")
    assert public.status_code == 200 and km_of(public.json()) == [5.0, 7.5]
    assert "athlete_id" not in public.text and runner["user"]["athlete_id"] not in public.text

    # nothing of theirs left the host: no workflow run, not in the running_page export
    assert dispatches.count == 1
    assert client.app.state.running_page_sync.pending is False
    assert [w["id"] for w in exported(client)] == ["o1"]


def test_runners_are_isolated_from_each_other(client, dispatches, database):
    a, b = sign_in(client, "000902.a"), sign_in(client, "000903.b")
    # the same HealthKit ids from two people are two different runs
    assert upload_bearer(client, a, [run("same-id", 4.0)]).json()["created"] == 1
    assert upload_bearer(client, b, [run("same-id", 21.1)]).json()["created"] == 1
    # a body athlete id next to a token is ignored: b cannot write into the owner's records
    r = upload_bearer(client, b, [run("sneaky", 42.2)], athlete_id=OWNER, invite_code=OWNER_INVITE)
    assert r.status_code == 200
    assert km_of(client.get("/v1/me/dashboard", headers=bearer(a)).json()) == [4.0]
    assert km_of(client.get("/v1/me/dashboard", headers=bearer(b)).json()) == [21.1, 42.2]
    with database.connection() as conn:
        owner_rows = conn.execute(
            "SELECT count(*) AS n FROM users WHERE athlete_id = %s", (OWNER,)
        ).fetchone()["n"]
    assert owner_rows == 0
    assert exported(client) == [] and dispatches.count == 0

    # a private page stays private even with runs
    assert client.get(f"/v1/u/{a['user']['handle']}/dashboard").status_code == 404


def test_a_seed_invite_runner_outside_the_allowlist_syncs_too(client, dispatches):
    # the COCH-41 report: a friend on an invite got 403 and none of their runs were stored
    r = upload_invite(client, SEED_INVITE, SEED, [run("s1", 3.0), run("s2", 6.0, 2)])
    assert r.status_code == 200, r.text
    assert r.json()["created"] == 2 and r.json()["sync_requested"] is False
    headers = {"X-Invite-Code": SEED_INVITE, "X-Athlete-Id": SEED}
    assert km_of(client.get("/v1/me/dashboard", headers=headers).json()) == [3.0, 6.0]
    # neither invite can write into the other's athlete id
    assert upload_invite(client, OWNER_INVITE, SEED, [run("x", 1.0)]).status_code == 403
    upload_invite(client, OWNER_INVITE, OWNER, [run("o1", 10.0)])
    assert upload_invite(client, SEED_INVITE, OWNER, [run("y", 1.0)]).status_code == 403
    assert [w["id"] for w in exported(client)] == ["o1"]
    # the friend's Apple sign-in later claims exactly these runs
    claimed = client.post(
        "/v1/auth/apple",
        json={
            "identity_token": apple_token("000904.seed"),
            "invite_code": SEED_INVITE,
            "athlete_id": SEED,
        },
    ).json()
    assert claimed["claimed"]
    assert km_of(client.get("/v1/me/dashboard", headers=bearer(claimed)).json()) == [3.0, 6.0]


def test_a_deleted_account_cannot_write_again(client):
    runner = sign_in(client, "000905.leaving")
    assert upload_bearer(client, runner, [run("r1", 5.0)]).status_code == 200
    assert client.delete("/v1/me", headers=bearer(runner)).status_code == 204
    assert upload_bearer(client, runner, [run("r2", 5.0)]).status_code == 401
