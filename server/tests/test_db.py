"""PostgreSQL schema and migrations (COCH-25)."""

import uuid

import psycopg
import pytest

from coachw.db import migrate as migrate_cli
from coachw.db.database import Database, migrate, migration_files

ALL_MIGRATIONS = [
    "0001_users_workouts.sql",
    "0002_coach_memories.sql",
    "0003_apple_auth.sql",
    "0004_quota_entitlements.sql",
]


@pytest.fixture
def fresh(databases):
    """An empty database, no migrations applied."""
    return databases.create()


def columns(conn, table: str) -> dict[str, tuple[str, str]]:
    rows = conn.execute(
        "SELECT column_name, data_type, is_nullable FROM information_schema.columns"
        " WHERE table_name = %s",
        (table,),
    ).fetchall()
    return {name: (kind, nullable) for name, kind, nullable in rows}


def test_migrations_are_numbered_and_ordered():
    files = migration_files()
    assert [v for v, _, _ in files] == sorted({v for v, _, _ in files})
    assert files[0][1] == "0001_users_workouts.sql"


def test_migrate_is_idempotent(fresh):
    with psycopg.connect(fresh) as conn:
        assert migrate(conn) == ALL_MIGRATIONS
        assert migrate(conn) == []
        # the SQL itself is also safe to replay, e.g. after a lost schema_migrations row
        conn.execute("DELETE FROM schema_migrations")
        conn.commit()
        assert migrate(conn) == ALL_MIGRATIONS
        assert conn.execute("SELECT count(*) FROM schema_migrations").fetchone()[0] == len(
            ALL_MIGRATIONS
        )


def test_every_api_start_migrates_through_the_pool(fresh):
    # pooled connections return dict rows; the second start must find nothing to do
    for expected in (ALL_MIGRATIONS, []):
        db = Database(fresh).open()
        try:
            assert db.migrate() == expected
        finally:
            db.close()


def test_migrate_cli(fresh, capsys):
    assert migrate_cli.main(["--database-url", fresh]) == 0
    assert "applied: 0001_users_workouts.sql" in capsys.readouterr().out
    assert migrate_cli.main(["--database-url", fresh]) == 0
    assert "up to date" in capsys.readouterr().out


def test_schema_matches_the_spec(fresh):
    db = Database(fresh).open()
    try:
        db.migrate()
        with psycopg.connect(fresh) as conn:
            users = columns(conn, "users")
            workouts = columns(conn, "workouts")
    finally:
        db.close()
    assert users["id"] == ("uuid", "NO")
    assert users["athlete_id"] == ("text", "NO")
    assert users["apple_sub"] == ("text", "YES")
    assert users["invite_name"] == ("text", "YES")
    assert users["handle"] == ("text", "YES")
    assert users["display_name"] == ("text", "NO")
    assert users["is_public"] == ("boolean", "NO")
    assert users["privacy_trim_m"] == ("integer", "NO")
    for name in ("created_at", "updated_at"):
        assert users[name][0] == workouts[name][0] == "timestamp with time zone"
    expected = {
        "id": "uuid",
        "user_id": "uuid",
        "external_id": "text",
        "start_time": "timestamp with time zone",
        "end_time": "timestamp with time zone",
        "tz_offset": "text",
        "local_date": "date",
        "distance_m": "double precision",
        "duration_s": "double precision",
        "avg_speed_mps": "double precision",
        "avg_heart_rate": "double precision",
        "elevation_gain_m": "double precision",
        "is_indoor": "boolean",
        "summary_polyline": "text",
        "raw_route_json": "jsonb",
        "source_json": "jsonb",
    }
    assert {k: workouts[k][0] for k in expected} == expected
    assert workouts["avg_heart_rate"][1] == workouts["summary_polyline"][1] == "YES"


def insert_user(conn, **values):
    values = {"athlete_id": str(uuid.uuid4()), **values}
    names = ", ".join(values)
    marks = ", ".join(["%s"] * len(values))
    return conn.execute(
        f"INSERT INTO users ({names}) VALUES ({marks}) RETURNING *", list(values.values())
    ).fetchone()


def test_user_defaults_are_private(database):
    with database.connection() as conn:
        user = insert_user(conn)
    assert user["is_public"] is False
    assert user["privacy_trim_m"] == 200
    assert user["display_name"] == "" and user["handle"] is None and user["apple_sub"] is None


@pytest.mark.parametrize(
    "values",
    [
        {"handle": "A-upper"},
        {"handle": "-dash-first"},
        {"handle": "x"},
        {"handle": "a" * 31},
        {"handle": "has space"},
        {"privacy_trim_m": -1},
        {"privacy_trim_m": 1001},
        {"display_name": "n" * 41},
    ],
)
def test_constraints_reject_bad_values(database, values):
    with pytest.raises(psycopg.errors.CheckViolation), database.connection() as conn:
        insert_user(conn, **values)


def test_unique_athlete_handle_and_apple_sub(database):
    for column, value in (("handle", "runner_1"), ("apple_sub", "sub-1")):
        with database.connection() as conn:
            insert_user(conn, **{column: value})
        with pytest.raises(psycopg.errors.UniqueViolation), database.connection() as conn:
            insert_user(conn, **{column: value})


def test_workouts_are_unique_per_user_and_go_with_the_user(database):
    row = (
        "INSERT INTO workouts (user_id, external_id, start_time, end_time, tz_offset, local_date,"
        " distance_m, duration_s, avg_speed_mps, source_json)"
        " VALUES (%s, 'w1', now(), now(), '+00:00', current_date, 1, 1, 1, '{}')"
    )
    with database.connection() as conn:
        a, b = insert_user(conn), insert_user(conn)
        conn.execute(row, (a["id"],))
        conn.execute(row, (b["id"],))  # same external id, other athlete: fine
    with pytest.raises(psycopg.errors.UniqueViolation), database.connection() as conn:
        conn.execute(row, (a["id"],))
    with database.connection() as conn:
        conn.execute("DELETE FROM users WHERE id = %s", (a["id"],))
        left = conn.execute("SELECT count(*) AS n FROM workouts").fetchone()["n"]
    assert left == 1


def test_quota_and_entitlement_tables(fresh):
    with psycopg.connect(fresh) as conn:
        migrate(conn)
        assert columns(conn, "voice_usage_daily") == {
            "quota_key": ("text", "NO"),
            "day": ("date", "NO"),
            "used_seconds": ("double precision", "NO"),
            "updated_at": ("timestamp with time zone", "NO"),
        }
        ent = columns(conn, "user_entitlements")
        assert ent["user_id"] == ("uuid", "NO") and ent["plan"] == ("text", "NO")
        assert set(ent) == {
            "user_id",
            "plan",
            "product_id",
            "original_transaction_id",
            "expires_at",
            "updated_at",
        }
        user = conn.execute(
            "INSERT INTO users (athlete_id) VALUES (%s) RETURNING id", (str(uuid.uuid4()),)
        ).fetchone()[0]
        conn.execute("INSERT INTO user_entitlements (user_id) VALUES (%s)", (user,))
        assert conn.execute("SELECT plan FROM user_entitlements").fetchone()[0] == "free"
        # deleting the user (DELETE /v1/me) takes the entitlement with it
        conn.execute("DELETE FROM users WHERE id = %s", (user,))
        assert conn.execute("SELECT count(*) FROM user_entitlements").fetchone()[0] == 0
        with pytest.raises(psycopg.errors.CheckViolation), conn.transaction():
            conn.execute(
                "INSERT INTO voice_usage_daily (quota_key, day, used_seconds)"
                " VALUES ('k', '2027-01-01', -1)"
            )
