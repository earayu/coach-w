import asyncio
import copy
import json
import logging
import uuid
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from coachw.api.app import create_app
from coachw.api.config import ApiSettings
from coachw.api.running_page import RunningPageSettings, SyncTrigger
from coachw.db.database import Database

ALICE = "alice-invite-01"
BOB = "bob-invite-0002"
OWNER = str(uuid.uuid4())
STRANGER = str(uuid.uuid4())
READ_TOKEN = "read-token-0123456789abcdef"

BASE_ENV = {
    "LIVEKIT_API_KEY": "testkey",
    "LIVEKIT_API_SECRET": "testsecret-testsecret-testsecret-0",
    "LIVEKIT_URL": "ws://livekit:7880",
    "COACHW_INVITES": f"{ALICE}:Alice:30,{BOB}:Bob:1",
}

# Synthetic run; the coordinates are an arbitrary spot, not anyone's route.
RUN = {
    "id": "6F1C2B9E-0000-4000-8000-000000000001",
    "name": "Outdoor Run",
    "start": "2026-12-30 07:30:00 +0800",
    "end": "2026-12-30 08:05:12 +0800",
    "duration": 2112.0,
    "distance": {"qty": 6520.5, "units": "m"},
    "isIndoor": False,
    "avgHeartRate": {"qty": 154.0, "units": "bpm"},
    "elevationUp": {"qty": 42.0, "units": "m"},
    "route": [
        {"latitude": 10.0, "longitude": 20.0},
        {"latitude": 10.001, "longitude": 20.001},
    ],
}


def run(**changes) -> dict:
    workout = copy.deepcopy(RUN)
    workout.update(changes)
    return workout


class Dispatches:
    def __init__(self, fail: bool = False) -> None:
        self.count = 0
        self.fail = fail

    async def __call__(self) -> None:
        self.count += 1
        if self.fail:
            raise ConnectionError("GitHub unreachable")


def env(**extra: str) -> dict:
    return {
        **BASE_ENV,
        "RUNNING_PAGE_READ_TOKEN": READ_TOKEN,
        "RUNNING_PAGE_ALLOWED_ATHLETE_IDS": f" {OWNER.upper()} ",
        **extra,
    }


def make_client(
    environ: dict, database: Database | None, dispatch: Dispatches | None = None
) -> TestClient:
    return TestClient(
        create_app(
            ApiSettings.from_env(environ), running_page_dispatch=dispatch, database=database
        ),
    )


@pytest.fixture
def dispatches() -> Dispatches:
    return Dispatches()


@pytest.fixture
def client(database: Database, dispatches: Dispatches) -> TestClient:
    return make_client(env(), database, dispatches)


def upload(client: TestClient, workouts, athlete=OWNER, code=ALICE, trigger_sync=None):
    body = {"invite_code": code, "athlete_id": athlete, "workouts": workouts}
    if trigger_sync is not None:
        body["trigger_sync"] = trigger_sync
    return client.post("/v1/running-page/workouts", json=body)


def export(client: TestClient, token=READ_TOKEN, **params):
    return client.get(
        "/v1/running-page/workouts",
        headers={"Authorization": f"Bearer {token}"} if token is not None else {},
        params=params,
    )


# --- access ---


def test_feature_off_without_a_database():
    c = make_client(BASE_ENV, None)
    assert upload(c, [RUN]).status_code == 404
    assert export(c).status_code == 404


def test_read_side_closed_without_token(database):
    c = make_client(env(RUNNING_PAGE_READ_TOKEN=""), database)
    assert upload(c, [RUN]).status_code == 200
    assert export(c).status_code == 404


def test_unknown_invite_is_rejected(client):
    assert upload(client, [RUN], code="nobody-knows-this").status_code == 401


def test_every_athlete_stores_runs_but_only_allowed_ones_are_exported(client, dispatches):
    # COCH-45: a stranger's runs go into their own records, never to running_page
    r = upload(client, [RUN], athlete=STRANGER, code=BOB)
    assert r.status_code == 200, r.text
    assert r.json()["created"] == 1
    assert r.json()["sync_requested"] is False and r.json()["sync_triggered"] is False
    assert dispatches.count == 0
    assert export(client).json() == {"data": {"workouts": []}}
    dash = client.get("/v1/me/dashboard", headers={"X-Invite-Code": BOB, "X-Athlete-Id": STRANGER})
    assert dash.status_code == 200 and len(dash.json()["runs"]) == 1


def test_another_invite_cannot_write_to_a_bound_athlete(client, caplog):
    caplog.set_level("DEBUG")
    assert upload(client, [RUN]).status_code == 200  # binds OWNER to Alice's invite
    # Bob's invite is valid and OWNER is on the allowlist, but OWNER is not Bob's
    r = upload(client, [run(id="6F1C2B9E-0000-4000-8000-0000000000B0")], code=BOB)
    assert r.status_code == 403
    assert [w["id"] for w in export(client).json()["data"]["workouts"]] == [RUN["id"]]
    for secret in ("Alice", "Bob", ALICE, BOB):
        assert secret not in caplog.text and secret not in r.text


def test_empty_allowlist_publishes_nobody(database, dispatches):
    c = make_client(env(RUNNING_PAGE_ALLOWED_ATHLETE_IDS=""), database, dispatches)
    r = upload(c, [RUN])
    assert r.status_code == 200 and r.json()["created"] == 1
    assert r.json()["sync_requested"] is False and dispatches.count == 0
    assert export(c).json() == {"data": {"workouts": []}}


def test_bad_allowlist_entry_stops_startup():
    with pytest.raises(ValueError, match="RUNNING_PAGE_ALLOWED_ATHLETE_IDS"):
        ApiSettings.from_env(env(RUNNING_PAGE_ALLOWED_ATHLETE_IDS="earayu"))


def test_athlete_id_must_be_uuid(client):
    assert upload(client, [RUN], athlete="earayu").status_code == 422


@pytest.mark.parametrize("token", [None, "wrong", READ_TOKEN + "x", ""])
def test_export_needs_the_read_token(client, token):
    assert export(client, token=token).status_code == 401


def test_export_rejects_other_schemes(client):
    r = client.get("/v1/running-page/workouts", headers={"Authorization": f"Basic {READ_TOKEN}"})
    assert r.status_code == 401


# --- validation ---


@pytest.mark.parametrize(
    "bad",
    [
        {"id": ""},
        {"id": " padded "},
        {"name": "Outdoor Walk"},
        {"start": "2026-12-30T07:30:00+08:00"},
        {"start": "2026-12-30 07:30:00"},
        {"end": "2026-12-30 07:00:00 +0800"},
        {"duration": 0},
        {"duration": -5},
        {"distance": {"qty": 0.1, "units": "m"}},
        {"distance": {"qty": 5, "units": "yd"}},
        {"avgHeartRate": {"qty": 150, "units": "Hz"}},
        {"route": [{"latitude": 91, "longitude": 0}]},
        {"route": [{"latitude": 0, "longitude": -181}]},
        {"route": [{"latitude": "north", "longitude": 0}]},
    ],
)
def test_invalid_workouts_are_rejected(client, bad):
    r = upload(client, [run(**bad)])
    assert r.status_code == 422
    assert "10.001" not in r.text  # errors never echo the route back
    assert export(client).json()["data"]["workouts"] == []


@pytest.mark.parametrize("field", ["id", "name", "start", "end", "duration", "distance"])
def test_required_fields(client, field):
    workout = run()
    del workout[field]
    assert upload(client, [workout]).status_code == 422


def test_non_finite_numbers_are_rejected(client):
    workout = (
        '{"id": "x", "name": "Indoor Run", "start": "2026-12-30 07:30:00 +0800",'
        ' "end": "2026-12-30 08:00:00 +0800", "duration": NaN,'
        ' "distance": {"qty": 5000, "units": "m"}}'
    )
    body = f'{{"invite_code": "{ALICE}", "athlete_id": "{OWNER}", "workouts": [{workout}]}}'
    r = client.post(
        "/v1/running-page/workouts", content=body, headers={"Content-Type": "application/json"}
    )
    assert r.status_code == 422


def test_batch_size_is_capped(client):
    workouts = [run(id=f"run-{i}") for i in range(51)]
    assert upload(client, workouts).status_code == 422


def test_optional_fields_may_be_missing(client):
    indoor = {k: v for k, v in RUN.items() if k not in {"avgHeartRate", "elevationUp", "route"}}
    indoor.update(id="indoor-1", name="Indoor Run", isIndoor=True)
    assert upload(client, [indoor]).status_code == 200
    assert export(client).json()["data"]["workouts"] == [indoor]


def test_unknown_fields_are_not_stored(client):
    extra = run(secret="nope", route=[{"latitude": 1, "longitude": 2, "altitude": 3}])
    assert upload(client, [extra]).status_code == 200
    stored = export(client).json()["data"]["workouts"][0]
    assert "secret" not in stored
    assert stored["route"] == [{"latitude": 1.0, "longitude": 2.0}]


# --- storage ---


def test_upload_is_idempotent_by_id(client):
    first = upload(client, [RUN]).json()
    assert first["created"] == 1
    again = upload(client, [RUN]).json()
    assert again == {
        "created": 0,
        "updated": 0,
        "unchanged": 1,
        "sync_requested": False,
        "sync_triggered": False,
    }
    assert export(client).json() == {"data": {"workouts": [RUN]}}


def test_changed_run_replaces_the_stored_one(client):
    upload(client, [RUN])
    longer = run(distance={"qty": 7000.0, "units": "m"})
    assert upload(client, [longer]).json()["updated"] == 1
    assert export(client).json()["data"]["workouts"] == [longer]


def test_later_upload_without_optional_fields_keeps_them(client):
    upload(client, [RUN])
    bare = {k: v for k, v in RUN.items() if k not in {"route", "avgHeartRate"}}
    assert upload(client, [bare]).json()["unchanged"] == 1
    assert export(client).json()["data"]["workouts"] == [RUN]


def test_runs_survive_a_restart(database, dispatches):
    upload(make_client(env(), database, dispatches), [RUN])
    restarted = make_client(env(), database, dispatches)
    assert export(restarted).json()["data"]["workouts"] == [RUN]
    assert upload(restarted, [RUN]).json()["unchanged"] == 1


def test_runs_are_kept_per_athlete_and_export_only_the_owners(database):
    # two athletes both write; only the allowed one is published to running_page
    second = str(uuid.uuid4())
    c = make_client(env(RUNNING_PAGE_ALLOWED_ATHLETE_IDS=f"{OWNER},{second}"), database)
    assert upload(c, [RUN]).json()["created"] == 1
    other = run(distance={"qty": 9000.0, "units": "m"})  # same HealthKit id, other athlete
    assert upload(c, [other], athlete=second).json()["created"] == 1
    with database.connection() as conn:
        count = conn.execute("SELECT count(*) AS n FROM workouts").fetchone()["n"]
    assert count == 2
    owner_only = make_client(env(), database)
    assert export(owner_only).json()["data"]["workouts"] == [RUN]


def test_upload_fills_the_typed_columns(client, database):
    upload(client, [RUN])
    with database.connection() as conn:
        row = conn.execute(
            "SELECT w.*, u.athlete_id FROM workouts w JOIN users u ON u.id = w.user_id"
        ).fetchone()
    assert row["athlete_id"] == OWNER and row["external_id"] == RUN["id"]
    assert row["tz_offset"] == "+08:00" and row["local_date"].isoformat() == "2026-12-30"
    assert row["distance_m"] == 6520.5 and row["duration_s"] == 2112.0
    assert row["avg_speed_mps"] == 6520.5 / 2112.0
    assert row["avg_heart_rate"] == 154.0 and row["elevation_gain_m"] == 42.0
    assert row["is_indoor"] is False
    # the synthetic route is ~140 m long: nothing survives the default 200 m trim
    assert row["summary_polyline"] is None
    assert row["raw_route_json"] == RUN["route"]


def test_export_sorted_and_since(client):
    late = run(id="b", start="2026-12-31 07:00:00 +0800", end="2026-12-31 07:30:00 +0800")
    early = run(id="a", start="2026-12-29 07:00:00 +0800", end="2026-12-29 07:30:00 +0800")
    upload(client, [late, RUN, early])
    ids = [w["id"] for w in export(client).json()["data"]["workouts"]]
    assert ids == ["a", RUN["id"], "b"]
    # 2026-12-30 00:00 UTC is 08:00 in +0800: RUN (07:30 +0800) is before it
    recent = export(client, since="2026-12-30T00:00:00Z").json()["data"]["workouts"]
    assert [w["id"] for w in recent] == ["b"]
    assert export(client, since="2026-12-30T00:00:00").status_code == 422


def test_logs_carry_no_coordinates_or_secrets(client, caplog):
    caplog.set_level(logging.DEBUG)
    upload(client, [RUN])
    upload(client, [RUN], athlete=STRANGER, code=BOB)
    export(client)
    text = caplog.text
    for secret in ("10.001", "20.001", ALICE, BOB, READ_TOKEN):
        assert secret not in text


# --- running_page workflow trigger ---


def test_new_runs_trigger_the_workflow(client, dispatches):
    body = upload(client, [RUN]).json()
    assert body["sync_requested"] is True and body["sync_triggered"] is True
    assert dispatches.count == 1


def test_a_strangers_runs_never_trigger_or_carry_a_pending_sync(client, dispatches):
    # history batches of someone else must not leave a change the owner's next upload sends
    upload(client, [run(id="s1")], athlete=STRANGER, code=BOB, trigger_sync=False)
    assert (
        upload(client, [run(id="s2")], athlete=STRANGER, code=BOB).json()["sync_requested"] is False
    )
    assert dispatches.count == 0
    assert client.app.state.running_page_sync.pending is False
    # the owner's own upload still triggers as before
    assert upload(client, [RUN]).json()["sync_requested"] is True
    assert dispatches.count == 1


def test_unchanged_upload_does_not_trigger(client, dispatches):
    upload(client, [RUN])
    upload(client, [RUN])
    assert dispatches.count == 1


def test_history_batches_trigger_once_at_the_end(client, dispatches):
    r1 = upload(client, [run(id="h1")], trigger_sync=False).json()
    r2 = upload(client, [run(id="h2")], trigger_sync=False).json()
    assert not r1["sync_requested"] and not r2["sync_requested"]
    assert dispatches.count == 0
    # the last batch has nothing new but the earlier ones did
    last = upload(client, [run(id="h2")], trigger_sync=True).json()
    assert last["sync_requested"] is True
    assert dispatches.count == 1


def test_github_failure_does_not_fail_the_upload(database):
    failing = Dispatches(fail=True)
    c = make_client(env(), database, failing)
    assert upload(c, [RUN]).status_code == 200
    assert export(c).json()["data"]["workouts"] == [RUN]


def test_no_github_settings_means_no_dispatch(database):
    c = make_client(env(), database)
    assert upload(c, [RUN]).json()["sync_requested"] is False


def test_github_settings_from_env():
    s = RunningPageSettings.from_env(
        env(RUNNING_PAGE_GITHUB_TOKEN="ghp_x", RUNNING_PAGE_GITHUB_REPO="o/r")
    )
    assert s.dispatch_enabled
    assert (s.github_workflow, s.github_ref) == ("run_data_sync.yml", "master")
    assert s.allowed_athlete_ids == {OWNER}


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def test_trigger_debounces_bursts():
    asyncio.run(_debounces())


async def _debounces():
    clock, dispatches = Clock(), Dispatches()
    trigger = SyncTrigger(dispatches, interval_s=0.05, clock=clock)
    trigger.changed()
    assert trigger.request()
    await trigger.wait()
    assert dispatches.count == 1
    # inside the interval: folded into one trailing run
    trigger.changed()
    assert trigger.request()
    trigger.changed()
    assert trigger.request()
    assert dispatches.count == 1
    await trigger.wait()
    assert dispatches.count == 2
    # nothing new: nothing sent
    assert not trigger.request()


def test_trigger_retries_after_failure():
    asyncio.run(_retries())


async def _retries():
    dispatches = Dispatches(fail=True)
    trigger = SyncTrigger(dispatches, interval_s=0, clock=Clock())
    trigger.changed()
    trigger.request()
    await trigger.wait()
    assert trigger.pending
    dispatches.fail = False
    assert trigger.request()
    await trigger.wait()
    assert dispatches.count == 2 and not trigger.pending


def test_trigger_without_dispatch_does_nothing():
    trigger = SyncTrigger(None, interval_s=60)
    trigger.changed()
    assert not asyncio.run(_request(trigger))


async def _request(trigger: SyncTrigger) -> bool:
    return trigger.request()


def test_accepts_the_shared_phone_fixture(client):
    sample = Path(__file__).resolve().parents[2] / "protocol" / "running_page"
    document = json.loads((sample / "workouts_hae_v2.json").read_text())
    workouts = document["data"]["workouts"]
    assert upload(client, workouts).json()["created"] == 2
    assert export(client).json() == document
