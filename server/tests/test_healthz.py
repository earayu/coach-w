"""The internal /healthz (COCH-53): counts and versions for the ops check, never anything that can
name a person, and never reachable from the internet."""

import re
import time
from pathlib import Path

import psycopg
import pytest
from fastapi.testclient import TestClient
from test_api import ALICE, ATHLETE, ENV, Clock, Coaches, start, webhook

from coachw.api import app as app_module
from coachw.api.app import create_app
from coachw.api.config import ApiSettings
from coachw.db.database import Database, migration_files
from coachw.workouts.store import WorkoutStore

KEYS = {
    "ok",
    "db_ok",
    "schema_version",
    "users_count",
    "workouts_count",
    "active_sessions",
    "uptime_s",
}
CADDYFILE = Path(__file__).resolve().parents[2] / "deploy" / "Caddyfile"


def assert_no_personal_data(body: dict) -> None:
    """Exactly the agreed keys, each a bool, an int or null: no ids, names, codes or coordinates."""
    assert set(body) == KEYS
    for key, value in body.items():
        assert value is None or isinstance(value, (bool, int)), key
    text = repr(body)
    for secret in (ALICE, ATHLETE, ENV["LIVEKIT_API_SECRET"], ENV["LIVEKIT_API_KEY"], "Alice"):
        assert secret not in text


def test_without_a_database_it_reports_ok_and_db_ok_null():
    client = TestClient(create_app(ApiSettings.from_env(ENV), clock=Clock(), has_coach=Coaches()))
    r = client.get("/healthz")
    assert r.status_code == 200
    body = r.json()
    assert_no_personal_data(body)
    assert body["ok"] is True and body["db_ok"] is None
    assert body["schema_version"] is None and body["users_count"] is None
    assert body["active_sessions"] == 0 and body["uptime_s"] >= 0


def test_active_sessions_counts_rooms_with_the_athlete_in_them():
    clock = Clock()
    client = TestClient(create_app(ApiSettings.from_env(ENV), clock=clock, has_coach=Coaches()))
    room = start(client).json()["room"]
    assert client.get("/healthz").json()["active_sessions"] == 0  # a token alone is not a session
    webhook(client, "participant_joined", room, ATHLETE)
    assert client.get("/healthz").json()["active_sessions"] == 1
    clock.now += 60
    webhook(client, "participant_left", room, ATHLETE)
    assert client.get("/healthz").json()["active_sessions"] == 0


def test_with_a_database_it_reports_the_schema_and_counts(database):
    WorkoutStore(database).ensure_user(ATHLETE, "Alice")
    client = TestClient(
        create_app(ApiSettings.from_env(ENV), clock=Clock(), has_coach=Coaches(), database=database)
    )
    r = client.get("/healthz")
    assert r.status_code == 200
    body = r.json()
    assert_no_personal_data(body)
    assert body["ok"] is True and body["db_ok"] is True
    assert body["schema_version"] == migration_files()[-1][0]
    assert body["users_count"] == 1 and body["workouts_count"] == 0


@pytest.mark.parametrize("failure", ["broken", "slow"])
def test_a_failing_database_answers_503(failure, database, monkeypatch):
    monkeypatch.setattr(app_module, "HEALTH_DB_TIMEOUT_S", 0.05)

    def database_health(_db):
        if failure == "slow":
            time.sleep(0.5)
            return {}
        raise psycopg.OperationalError("connection refused to postgres://user:secret@db")

    monkeypatch.setattr(app_module, "database_health", database_health)
    client = TestClient(
        create_app(ApiSettings.from_env(ENV), clock=Clock(), has_coach=Coaches(), database=database)
    )
    r = client.get("/healthz")
    assert r.status_code == 503
    body = r.json()
    assert_no_personal_data(body)
    assert body["ok"] is False and body["db_ok"] is False
    assert "secret" not in r.text  # the driver's message never reaches the body


@pytest.fixture
def tiny(databases):
    """A migrated database behind a one-connection pool: any connection /healthz keeps is one the
    rest of the API cannot get."""
    url = databases.create()
    db = Database(url, min_size=1, max_size=1).open()
    db.migrate()
    yield url, db
    db.close()


def test_a_locked_table_gives_the_connection_back_to_the_pool(tiny, monkeypatch):
    url, db = tiny
    monkeypatch.setattr(app_module, "HEALTH_DB_TIMEOUT_S", 0.1)
    monkeypatch.setattr(app_module, "HEALTH_STATEMENT_TIMEOUT_MS", 300)
    client = TestClient(
        create_app(ApiSettings.from_env(ENV), clock=Clock(), has_coach=Coaches(), database=db)
    )
    with psycopg.connect(url) as locker:
        # a migration or a manual VACUUM FULL: count(*) on users waits for this lock
        locker.execute("LOCK TABLE users IN ACCESS EXCLUSIVE MODE")
        r = client.get("/healthz")
        assert r.status_code == 503 and r.json()["db_ok"] is False
        # the lock is still held, yet PostgreSQL cancelled the probe: the only pooled connection
        # is free again well before the pool's own 30 s wait
        t0 = time.monotonic()
        with db.connection(timeout=2.0) as conn:
            assert conn.execute("SELECT 1 AS one").fetchone()["one"] == 1
            # SET LOCAL ended with the probe's transaction: business queries keep no timeout
            assert conn.execute("SHOW statement_timeout").fetchone()["statement_timeout"] == "0"
            assert conn.execute("SHOW lock_timeout").fetchone()["lock_timeout"] == "0"
        assert time.monotonic() - t0 < 1.5
        locker.rollback()
    r = client.get("/healthz")
    assert r.status_code == 200 and r.json()["db_ok"] is True


def test_a_busy_pool_answers_503_quickly(tiny, monkeypatch):
    _, db = tiny
    monkeypatch.setattr(app_module, "HEALTH_POOL_WAIT_S", 0.1)
    client = TestClient(
        create_app(ApiSettings.from_env(ENV), clock=Clock(), has_coach=Coaches(), database=db)
    )
    with db.connection():  # every connection is lent out
        t0 = time.monotonic()
        r = client.get("/healthz")
        assert r.status_code == 503
        assert time.monotonic() - t0 < 1.0
    assert client.get("/healthz").status_code == 200


def test_caddy_never_proxies_healthz_to_the_token_api():
    """Only /v1/* goes to 127.0.0.1:8000; /healthz and /livekit/webhook stay on the host."""
    text = CADDYFILE.read_text(encoding="utf-8")
    lines = [ln.split("#", 1)[0].strip() for ln in text.splitlines()]
    code = "\n".join(ln for ln in lines if ln)
    assert "healthz" not in code
    # every block that proxies to the token API is entered by `handle /v1/*`
    blocks = re.findall(r"handle\s+(\S+)\s*\{\s*reverse_proxy\s+127\.0\.0\.1:8000", code)
    assert blocks == ["/v1/*"]
    assert code.count("127.0.0.1:8000") == 1
