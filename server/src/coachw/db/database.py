"""PostgreSQL connection pool and idempotent migrations (COCH-25).

One small pool per process; FastAPI handlers run their queries in a worker thread
(`asyncio.to_thread`). Migrations are the numbered `migrations/*.sql` files, applied in order
under an advisory lock and recorded in `schema_migrations`, so the API can run them on every
start and a second process (or a manual `python -m coachw.db.migrate`) waits and then finds
nothing to do. Each file is written with IF NOT EXISTS so it is also safe on its own.
"""

from __future__ import annotations

import logging
from collections.abc import Iterator
from contextlib import contextmanager
from importlib import resources

import psycopg
from psycopg.rows import dict_row, tuple_row
from psycopg_pool import ConnectionPool

logger = logging.getLogger("coachw.db")

# arbitrary constant: every coach-w process takes the same lock while migrating
MIGRATION_LOCK = 0x636F6163_68770001


def migration_files() -> list[tuple[int, str, str]]:
    """(version, name, sql) of every migration, in order."""
    found = []
    for entry in resources.files("coachw.db").joinpath("migrations").iterdir():
        if entry.name.endswith(".sql"):
            version = int(entry.name.split("_", 1)[0])
            found.append((version, entry.name, entry.read_text(encoding="utf-8")))
    found.sort()
    versions = [v for v, _, _ in found]
    if len(set(versions)) != len(versions):
        raise RuntimeError("two migrations share a version number")
    return found


def migrate(conn: psycopg.Connection) -> list[str]:
    """Apply what is missing; returns the names applied now (empty when up to date)."""
    applied_now = []
    with conn.transaction():
        conn.execute("SELECT pg_advisory_xact_lock(%s)", (MIGRATION_LOCK,))
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS schema_migrations (
                version    INTEGER PRIMARY KEY,
                name       TEXT NOT NULL,
                applied_at TIMESTAMPTZ NOT NULL DEFAULT now()
            )
            """
        )
        cur = conn.cursor(row_factory=tuple_row)  # pooled connections default to dict rows
        done = {row[0] for row in cur.execute("SELECT version FROM schema_migrations")}
        for version, name, sql in migration_files():
            if version in done:
                continue
            conn.execute(sql)
            conn.execute(
                "INSERT INTO schema_migrations (version, name) VALUES (%s, %s)", (version, name)
            )
            applied_now.append(name)
    for name in applied_now:
        logger.info("database migration applied: %s", name)
    return applied_now


class Database:
    """A connection pool; rows come back as dicts."""

    def __init__(self, url: str, *, min_size: int = 1, max_size: int = 4) -> None:
        self._pool = ConnectionPool(
            url,
            min_size=min_size,
            max_size=max_size,
            kwargs={"row_factory": dict_row},
            open=False,
            name="coachw",
        )

    def open(self, timeout_s: float = 30.0) -> Database:
        self._pool.open(wait=True, timeout=timeout_s)
        return self

    def close(self) -> None:
        self._pool.close()

    @contextmanager
    def connection(self, timeout: float | None = None) -> Iterator[psycopg.Connection]:
        """A pooled connection; commits when the block ends without an error. `timeout`: how
        long to wait for a free connection (default: the pool's 30 s), then `PoolTimeout`."""
        with self._pool.connection(timeout=timeout) as conn:
            yield conn

    def migrate(self) -> list[str]:
        with self.connection() as conn:
            return migrate(conn)
