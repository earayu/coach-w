"""Daily voice usage in PostgreSQL (`voice_usage_daily`, COCH-45).

`MinuteLedger` decides on the event loop and never waits for the database: it reads today's
totals once at start (`load`, which fails the start rather than open the day at zero) and hands
each settlement to `VoiceUsageWriter.add`, which queues an atomic
`used_seconds = used_seconds + x` on one worker thread. Writes keep their order. A failed write
is logged (key prefix and day only) and its seconds stay pending in the writer: the next write,
`flush()` or `close()` retries them, and they leave the buffer only once committed, so nothing
is lost or counted twice. An `account:` settlement arriving after the account was deleted
(DELETE /v1/me during a call) is dropped instead of leaving an orphan row.

One API process owns the ledger (deploy/docker-compose.yml runs one). Two would each restore the
same base and settle only their own sessions: still never below the real usage once restarted.
"""

from __future__ import annotations

import hashlib
import logging
import uuid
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

    def add(self, quota_key: str, day: date, seconds: float) -> bool:
        """Add to the day's total; False when an account's ledger was dropped because the
        account no longer exists (or the key is not a valid account id)."""
        with self.db.connection() as conn, conn.transaction():
            if quota_key.startswith("account:"):
                try:
                    user_id = uuid.UUID(quota_key.removeprefix("account:"))
                except ValueError:
                    return False
                # held until commit: a concurrent DELETE /v1/me waits, or has already won
                found = conn.execute(
                    "SELECT 1 FROM users WHERE id = %s FOR KEY SHARE", (user_id,)
                ).fetchone()
                if found is None:
                    return False
            conn.execute(
                """
                INSERT INTO voice_usage_daily (quota_key, day, used_seconds) VALUES (%s, %s, %s)
                ON CONFLICT (quota_key, day) DO UPDATE
                SET used_seconds = voice_usage_daily.used_seconds + EXCLUDED.used_seconds,
                    updated_at = now()
                """,
                (quota_key, day, seconds),
            )
            return True

    def used(self, quota_key: str, day: date) -> float:
        with self.db.connection() as conn:
            row = conn.execute(
                "SELECT used_seconds FROM voice_usage_daily WHERE quota_key = %s AND day = %s",
                (quota_key, day),
            ).fetchone()
        return float(row["used_seconds"]) if row else 0.0


class VoiceUsageWriter:
    """Settlements to the database, in order, off the event loop.

    `_pending` is touched only on the one worker thread, so it needs no lock.
    """

    def __init__(self, store: VoiceUsageStore) -> None:
        self._store = store
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="voice-usage")
        self._pending: dict[tuple[str, date], float] = {}

    def add(self, quota_key: str, day: date, seconds: float) -> None:
        self._pool.submit(self._add, quota_key, day, seconds)

    def _add(self, quota_key: str, day: date, seconds: float) -> None:
        k = (quota_key, day)
        self._pending[k] = self._pending.get(k, 0.0) + seconds
        self._write_pending()

    def _write_pending(self) -> None:
        for (quota_key, day), seconds in list(self._pending.items()):
            try:
                self._store.add(quota_key, day, seconds)
            except Exception as e:  # the database is down: kept for the next attempt
                logger.warning(
                    "voice usage not saved yet quota=%s day=%s: %s",
                    quota_key.split(":", 1)[0],
                    day,
                    type(e).__name__,
                )
                continue
            del self._pending[(quota_key, day)]

    @property
    def pending(self) -> dict[tuple[str, date], float]:
        """Seconds not yet committed (tests)."""
        return self._pool.submit(lambda: dict(self._pending)).result()

    def flush(self) -> None:
        """Retry what is pending and wait for every queued write (tests, shutdown)."""
        done: Future[None] = self._pool.submit(self._write_pending)
        done.result()

    def close(self) -> None:
        self._pool.submit(self._write_pending)
        self._pool.shutdown(wait=True)
