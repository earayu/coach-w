"""PostgreSQL for the tests that need one (COCH-25).

`COACHW_TEST_DATABASE_URL` points at a server the tests may create databases on (CI runs a
`postgres:16-alpine` service). Each test session gets its own throwaway database. Without the
variable those tests are skipped locally and fail in CI, so a green CI always means they ran.
"""

from __future__ import annotations

import os
import uuid
from collections.abc import Iterator

import psycopg
import pytest
from psycopg import sql
from psycopg.conninfo import make_conninfo

from coachw.db.database import Database

ADMIN_URL = os.environ.get("COACHW_TEST_DATABASE_URL", "")


def _require_server() -> None:
    if ADMIN_URL:
        return
    if os.environ.get("CI"):
        pytest.fail("COACHW_TEST_DATABASE_URL is not set in CI")
    pytest.skip("COACHW_TEST_DATABASE_URL not set: no PostgreSQL to test against")


class Databases:
    """Creates throwaway databases on the test server and drops them afterwards."""

    def __init__(self) -> None:
        self._made: list[str] = []

    def create(self) -> str:
        name = f"coachw_test_{uuid.uuid4().hex[:12]}"
        with psycopg.connect(ADMIN_URL, autocommit=True) as conn:
            conn.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
        self._made.append(name)
        return make_conninfo(ADMIN_URL, dbname=name)

    def drop_all(self) -> None:
        with psycopg.connect(ADMIN_URL, autocommit=True) as conn:
            for name in self._made:
                conn.execute(
                    sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(name))
                )


@pytest.fixture(scope="session")
def databases() -> Iterator[Databases]:
    _require_server()
    made = Databases()
    yield made
    made.drop_all()


@pytest.fixture(scope="session")
def _migrated(databases: Databases) -> Iterator[Database]:
    db = Database(databases.create()).open()
    db.migrate()
    yield db
    db.close()


@pytest.fixture
def database(_migrated: Database) -> Database:
    """The session's migrated database, emptied before each test."""
    with _migrated.connection() as conn:
        conn.execute(
            "TRUNCATE user_entitlements, voice_usage_daily, refresh_tokens, coach_memories,"
            " workouts, users"
        )
    return _migrated
