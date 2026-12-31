"""Profiles, the athlete's dashboard and the public page (COCH-25). All runs are synthetic."""

import copy
import json
import uuid

import pytest
from fastapi.testclient import TestClient

from coachw.api.app import create_app
from coachw.api.config import ApiSettings
from coachw.workouts.dashboard import parse_year
from coachw.workouts.privacy import decode_polyline, distance_m
from coachw.workouts.store import handle_problem

ALICE = "alice-invite-01"
BOB = "bob-invite-0002"
OWNER = str(uuid.uuid4())
OTHER = str(uuid.uuid4())

ENV = {
    "LIVEKIT_API_KEY": "testkey",
    "LIVEKIT_API_SECRET": "testsecret-testsecret-testsecret-0",
    "LIVEKIT_URL": "ws://livekit:7880",
    "COACHW_INVITES": f"{ALICE}:invite-name-alice:30,{BOB}:invite-name-bob:30",
    "RUNNING_PAGE_ALLOWED_ATHLETE_IDS": f"{OWNER},{OTHER}",
}

STEP = 0.0005  # ~55.6 m of latitude
# ~2 km straight north from an arbitrary spot; nobody's real route
ROUTE = [{"latitude": 10.0 + i * STEP, "longitude": 20.0} for i in range(37)]
HOME = (10.0, 20.0)
ROUTE_END = (10.0 + 36 * STEP, 20.0)


def hae(n: int, start: str, end: str, km: float, seconds: float, **extra) -> dict:
    return {
        "id": f"run-{n}",
        "name": "Outdoor Run",
        "start": start,
        "end": end,
        "duration": seconds,
        "distance": {"qty": km, "units": "km"},
        **extra,
    }


RUNS = [
    hae(
        1,
        "2025-06-01 06:00:00 +0800",
        "2025-06-01 06:30:00 +0800",
        5.0,
        1800,
        avgHeartRate={"qty": 150, "units": "bpm"},
        route=ROUTE,
    ),
    hae(
        2,
        "2026-03-10 07:00:00 +0800",
        "2026-03-10 08:00:00 +0800",
        10.0,
        3600,
        avgHeartRate={"qty": 160, "units": "bpm"},
        elevationUp={"qty": 30, "units": "m"},
        route=ROUTE,
    ),
    # just after local midnight in UTC-5: its local day is still the 10th
    hae(3, "2026-03-10 23:30:00 -0500", "2026-03-11 00:00:00 -0500", 4.0, 1800),
    hae(
        4,
        "2026-12-30 07:30:00 +0800",
        "2026-12-30 07:55:00 +0800",
        5.0,
        1500,
        name="Indoor Run",
        isIndoor=True,
    ),
]


@pytest.fixture
def client(database) -> TestClient:
    return TestClient(create_app(ApiSettings.from_env(ENV), database=database))


def me(athlete=OWNER, code=ALICE) -> dict:
    return {"X-Invite-Code": code, "X-Athlete-Id": athlete}


def upload(client, workouts, athlete=OWNER, code=ALICE, status=200):
    r = client.post(
        "/v1/running-page/workouts",
        json={"invite_code": code, "athlete_id": athlete, "workouts": copy.deepcopy(workouts)},
    )
    assert r.status_code == status, r.text
    if status != 200:
        return r
    return r.json()


def patch(client, athlete=OWNER, code=ALICE, **body):
    return client.patch("/v1/me/profile", headers=me(athlete, code), json=body)


def publish(client, handle="alice", athlete=OWNER, **more):
    r = patch(client, athlete, handle=handle, is_public=True, **more)
    assert r.status_code == 200, r.text


# --- handles and years ---


@pytest.mark.parametrize("ok", ["ab", "alice", "a1_b-2", "9lives", "a" * 30])
def test_good_handles(ok):
    assert handle_problem(ok) is None


@pytest.mark.parametrize("bad", ["a", "Alice", "_a", "-a", "a b", "a.b", "a" * 31, "跑者", "me"])
def test_bad_handles(bad):
    assert handle_problem(bad)


def test_year_parameter():
    assert parse_year("all") is None and parse_year("2026") == 2026
    for bad in ("", "26", "20266", "abcd", "ALL", "1900"):
        with pytest.raises(ValueError):
            parse_year(bad)


# --- authentication ---


def test_me_needs_invite_and_athlete(client):
    assert client.get("/v1/me/profile").status_code == 401
    assert client.get("/v1/me/profile", headers=me(code="nobody-knows-this")).status_code == 401
    assert client.get("/v1/me/profile", headers=me(athlete="earayu")).status_code == 422
    assert client.get("/v1/me/dashboard", headers={"X-Invite-Code": ALICE}).status_code == 401


def test_bearer_tokens_need_sign_in_configured(client):
    # no JWT_SECRET here: a Bearer token is refused, never silently swapped for the invite
    r = client.get("/v1/me/profile", headers={**me(), "Authorization": "Bearer abc"})
    assert r.status_code == 401 and "not accepted" in r.text


def test_without_a_database_the_routes_do_not_exist():
    c = TestClient(create_app(ApiSettings.from_env(ENV)))
    assert c.get("/v1/me/profile", headers=me()).status_code == 404
    assert c.get("/v1/u/alice/dashboard").status_code == 404


def user_count(database) -> int:
    with database.connection() as conn:
        return conn.execute("SELECT count(*) AS n FROM users").fetchone()["n"]


def test_another_invite_cannot_reach_a_bound_athlete(client, database):
    upload(client, RUNS)  # OWNER is bound to Alice's invite
    publish(client, display_name="Alice")
    mallory = me(code=BOB)  # a valid invite, someone else's athlete id
    answers = [
        client.get("/v1/me/profile", headers=mallory),
        client.get("/v1/me/dashboard", headers=mallory),
        client.patch("/v1/me/profile", headers=mallory, json={"privacy_trim_m": 0}),
        client.patch("/v1/me/profile", headers=mallory, json={"is_public": False}),
        upload(client, [{**RUNS[0], "id": "run-x"}], code=BOB, status=403),
    ]
    assert [r.status_code for r in answers] == [403] * 5
    for r in answers:
        assert "invite-name" not in r.text and "Alice" not in r.text and "run-" not in r.text
    # nothing changed: still public, still trimmed, no extra run
    assert client.get("/v1/me/profile", headers=me()).json()["privacy_trim_m"] == 200
    assert client.get("/v1/u/alice/dashboard").json()["summary"]["run_count"] == 4


def test_rows_without_an_invite_are_not_claimed_by_requests(client, database):
    with database.connection() as conn:  # e.g. written before invites were bound
        conn.execute("INSERT INTO users (athlete_id) VALUES (%s)", (OWNER,))
    assert client.get("/v1/me/profile", headers=me()).status_code == 403
    assert patch(client, is_public=True).status_code == 403
    upload(client, RUNS[:1], status=403)


def test_reads_never_create_a_user(client, database):
    stranger = str(uuid.uuid4())
    profile = client.get("/v1/me/profile", headers=me(stranger, BOB))
    assert profile.json() == {
        "handle": None,
        "display_name": "",
        "is_public": False,
        "privacy_trim_m": 200,
    }
    d = client.get("/v1/me/dashboard", headers=me(stranger, BOB)).json()
    assert d["summary"]["run_count"] == 0 and d["runs"] == [] and d["years"] == []
    assert user_count(database) == 0
    # the first write creates the row, bound to that invite
    assert patch(client, stranger, BOB, display_name="B").status_code == 200
    assert user_count(database) == 1
    assert client.get("/v1/me/profile", headers=me(stranger)).status_code == 403


# --- profile ---


def test_new_profile_is_private_with_200_m_trim(client):
    r = client.get("/v1/me/profile", headers=me())
    assert r.json() == {
        "handle": None,
        "display_name": "",
        "is_public": False,
        "privacy_trim_m": 200,
    }


def test_patch_changes_only_the_fields_sent(client):
    r = patch(client, handle="  Alice_Runs ", display_name="  Alice ")
    assert r.json() == {
        "handle": "alice_runs",
        "display_name": "Alice",
        "is_public": False,
        "privacy_trim_m": 200,
    }
    assert patch(client, is_public=True).json()["handle"] == "alice_runs"
    assert patch(client, handle=None).json()["handle"] is None


@pytest.mark.parametrize(
    "body",
    [
        {"handle": "x"},
        {"handle": "has space"},
        {"handle": "admin"},
        {"display_name": "n" * 41},
        {"display_name": "line\nbreak"},
        {"is_public": "yes"},
        {"privacy_trim_m": -1},
        {"privacy_trim_m": 1001},
        {"privacy_trim_m": 150.5},
        {"athlete_id": "someone-else"},
        {"apple_sub": "x"},
    ],
)
def test_bad_patches_are_rejected(client, body):
    assert patch(client, **body).status_code == 422
    assert client.get("/v1/me/profile", headers=me()).json()["handle"] is None


def test_handles_are_unique(client):
    publish(client, "alice")
    r = patch(client, OTHER, handle="ALICE")
    assert r.status_code == 409
    assert patch(client, OTHER, handle="alice2").status_code == 200


# --- dashboard ---


def test_dashboard_numbers(client):
    upload(client, RUNS)
    patch(client, display_name="Alice")
    d = client.get("/v1/me/dashboard", headers=me()).json()
    assert d["profile"] == {"handle": None, "display_name": "Alice"}
    assert d["year"] == "all" and d["years"] == [2026, 2025]
    s = d["summary"]
    assert s["run_count"] == 4 and s["active_days"] == 3
    assert s["total_distance_km"] == 24.0 and s["total_duration_s"] == 8700
    assert s["avg_pace_s_per_km"] == round(8700 / 24)
    assert s["avg_heart_rate"] == round((150 * 1800 + 160 * 3600) / 5400, 1)
    assert s["total_elevation_gain_m"] == 30
    longest = s["longest_run"]
    assert longest["distance_m"] == 10000 and longest["local_date"] == "2026-03-10"
    assert s["hottest_month"] == {"month": "2026-03", "distance_km": 14.0, "run_count": 2}
    assert d["heatmap"] == [
        {"date": "2025-06-01", "distance_km": 5.0, "count": 1},
        {"date": "2026-03-10", "distance_km": 14.0, "count": 2},
        {"date": "2026-12-30", "distance_km": 5.0, "count": 1},
    ]
    assert [m["month"] for m in d["monthly"]] == ["2025-06", "2026-03", "2026-12"]
    assert d["monthly"][1] == {
        "month": "2026-03",
        "distance_km": 14.0,
        "count": 2,
        "avg_pace_s_per_km": round(5400 / 14),
    }
    runs = d["runs"]
    assert [r["start_local"] for r in runs] == [
        "2026-12-30T07:30:00",
        "2026-03-10T23:30:00",
        "2026-03-10T07:00:00",
        "2025-06-01T06:00:00",
    ]
    indoor = runs[0]
    assert indoor["is_indoor"] is True and indoor["summary_polyline"] is None
    assert indoor["avg_pace_s_per_km"] == 300 and indoor["avg_heart_rate"] is None
    assert set(indoor) == {
        "id",
        "local_date",
        "start_local",
        "distance_m",
        "duration_s",
        "avg_pace_s_per_km",
        "avg_heart_rate",
        "elevation_gain_m",
        "is_indoor",
        "summary_polyline",
    }


def test_dashboard_by_year(client):
    upload(client, RUNS)
    d = client.get("/v1/me/dashboard", headers=me(), params={"year": "2025"}).json()
    assert d["year"] == 2025 and d["years"] == [2026, 2025]
    assert d["summary"]["run_count"] == 1 and len(d["runs"]) == 1
    empty = client.get("/v1/me/dashboard", headers=me(), params={"year": "2020"}).json()
    assert empty["summary"]["run_count"] == 0 and empty["summary"]["longest_run"] is None
    assert empty["heatmap"] == empty["monthly"] == empty["runs"] == []
    bad = client.get("/v1/me/dashboard", headers=me(), params={"year": "last"})
    assert bad.status_code == 422


def test_dashboards_are_per_athlete(client):
    upload(client, RUNS)
    upload(client, RUNS[:1], athlete=OTHER)
    mine = client.get("/v1/me/dashboard", headers=me()).json()["summary"]["run_count"]
    theirs = client.get("/v1/me/dashboard", headers=me(OTHER)).json()["summary"]["run_count"]
    assert (mine, theirs) == (4, 1)


def shown_points(dashboard: dict) -> list[tuple[float, float]]:
    return [
        p
        for r in dashboard["runs"]
        if r["summary_polyline"]
        for p in decode_polyline(r["summary_polyline"])
    ]


def test_routes_are_trimmed_and_raw_coordinates_never_leave(client):
    upload(client, RUNS)
    publish(client)
    for d in (
        client.get("/v1/me/dashboard", headers=me()).json(),
        client.get("/v1/u/alice/dashboard").json(),
    ):
        text = json.dumps(d)
        assert "latitude" not in text and "raw_route" not in text and "source_json" not in text
        points = shown_points(d)
        assert points
        for p in points:
            assert distance_m(p, HOME) >= 199 and distance_m(p, ROUTE_END) >= 199


def test_changing_the_trim_recomputes_the_lines(client):
    upload(client, RUNS)

    def nearest() -> float:
        d = client.get("/v1/me/dashboard", headers=me()).json()
        return min(distance_m(p, HOME) for p in shown_points(d))

    assert 199 <= nearest() < 260
    assert patch(client, privacy_trim_m=600).status_code == 200
    assert 599 <= nearest() < 660
    assert patch(client, privacy_trim_m=0).status_code == 200
    assert nearest() == 0  # the athlete chose to show the whole route
    # later uploads use the current setting too
    patch(client, privacy_trim_m=1000)
    upload(client, [{**RUNS[0], "id": "run-5"}])
    d = client.get("/v1/me/dashboard", headers=me()).json()
    assert shown_points(d) == []  # 2 km route, 1 km off each end: nothing left


# --- public page ---


def test_public_page_shows_the_same_dashboard(client):
    upload(client, RUNS)
    publish(client, display_name="Alice")
    public = client.get("/v1/u/alice/dashboard").json()
    own = client.get("/v1/me/dashboard", headers=me()).json()
    assert public == own
    assert public["profile"] == {"handle": "alice", "display_name": "Alice"}
    assert client.get("/v1/u/ALICE/dashboard", params={"year": "2026"}).json()["year"] == 2026


def test_private_missing_and_invalid_pages_are_the_same_404(client):
    upload(client, RUNS)
    patch(client, handle="alice")  # has a handle, not public
    answers = [client.get(f"/v1/u/{h}/dashboard") for h in ("alice", "nobody", "x", "admin", "a b")]
    assert {r.status_code for r in answers} == {404}
    assert len({r.text for r in answers}) == 1
    publish(client)
    assert client.get("/v1/u/alice/dashboard").status_code == 200
    patch(client, is_public=False)
    assert client.get("/v1/u/alice/dashboard").status_code == 404


def test_public_page_never_leaks_identity(client):
    upload(client, RUNS)
    publish(client)
    text = client.get("/v1/u/alice/dashboard").text
    for secret in (OWNER, "athlete_id", "apple_sub", "privacy_trim_m", "is_public", "run-1"):
        assert secret not in text
    for secret in ("invite_name", "invite-name"):
        assert secret not in text


def test_logs_carry_no_coordinates_or_invites(client, caplog):
    caplog.set_level("DEBUG")
    upload(client, RUNS)
    publish(client)
    client.get("/v1/me/dashboard", headers=me())
    client.get("/v1/me/dashboard", headers=me(code=BOB))  # rejected: logged without names
    client.get("/v1/u/alice/dashboard")
    assert "another invite" in caplog.text
    for secret in (ALICE, BOB, "invite-name", "10.0005", "10.018"):
        assert secret not in caplog.text
