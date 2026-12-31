"""Daily voice usage in PostgreSQL (`voice_usage_daily`, COCH-45).

`MinuteLedger` decides on the event loop and never waits for the database: it reads today's
totals once at start (`load`) and hands each settlement to `VoiceUsageWriter.add`, which queues
an atomic `used_seconds = used_seconds + x` on one worker thread. Writes keep their order; a
failed write is logged (key and day only) and the seconds stay counted in memory for the rest of
the process' life.

One API process owns the ledger (deploy/docker-compose.yml runs one). Two would each restore the
same base and settle only their own sessions: still never below the real usage once restarted.
"""

from __future__ import annotations

import hashlib
import logging
from concurrent.futures import Future, ThreadPoolExecutor
from datetime import date

from coachw.db.database import Database

logger = logging.getLogger("coachw.api.voice_usage")


def invite_quota_key(code: str) -> str:
    """The ledger key of an invite: its code is a secret, so only a digest is kept."""
    return "invite:" + hashlib.sha256(code.encode()).hexdigest()[:32]


def account_quota_key(user_id: str) -> str:
    return f"account:{user_id}"


class VoiceUsageStore:
    def __init__(self, db: Database) -> None:
        self.db = db

    def load(self, day: date) -> dict[tuple[str, date], float]:
        """Every quota's settled seconds on `day`."""
        with self.db.connection() as conn:
            rows = conn.execute(
                "SELECT quota_key, used_seconds FROM voice_usage_daily WHERE day = %s", (day,)
            ).fetchall()
        return {(row["quota_key"], day): float(row["used_seconds"]) for row in rows}

    def add(self, quota_key: str, day: date, seconds: float) -> None:
        with self.db.connection() as conn:
            conn.execute(
                """
                INSERT INTO voice_usage_daily (quota_key, day, used_seconds) VALUES (%s, %s, %s)
                ON CONFLICT (quota_key, day) DO UPDATE
                SET used_seconds = voice_usage_daily.used_seconds + EXCLUDED.used_seconds,
                    updated_at = now()
                """,
                (quota_key, day, seconds),
            )

    def used(self, quota_key: str, day: date) -> float:
        with self.db.connection() as conn:
            row = conn.execute(
                "SELECT used_seconds FROM voice_usage_daily WHERE quota_key = %s AND day = %s",
                (quota_key, day),
            ).fetchone()
        return float(row["used_seconds"]) if row else 0.0


class VoiceUsageWriter:
    """Settlements to the database, in order, off the event loop."""

    def __init__(self, store: VoiceUsageStore) -> None:
        self._store = store
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="voice-usage")

    def add(self, quota_key: str, day: date, seconds: float) -> None:
        self._pool.submit(self._write, quota_key, day, seconds)

    def _write(self, quota_key: str, day: date, seconds: float) -> None:
        try:
            self._store.add(quota_key, day, seconds)
        except Exception as e:  # the database is down: the process still counts it in memory
            logger.warning(
                "voice usage not saved quota=%s day=%s: %s",
                quota_key.split(":", 1)[0],
                day,
                type(e).__name__,
            )

    def flush(self) -> None:
        """Wait for every queued write (tests, shutdown)."""
        done: Future[None] = self._pool.submit(lambda: None)
        done.result()

    def close(self) -> None:
        self._pool.shutdown(wait=True)
