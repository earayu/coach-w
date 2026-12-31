"""Synthetic athletes and runs in the test database (COCH-28). Nobody's real records."""

from __future__ import annotations

import json
import uuid
from datetime import date, datetime, time, timedelta, timezone

from coachw.db.database import Database
from coachw.workouts.store import WorkoutStore

CST = timezone(timedelta(hours=8))


def add_user(db: Database, invite: str = "invite-a") -> str:
    return WorkoutStore(db).ensure_user(str(uuid.uuid4()), invite)


def add_run(
    db: Database,
    user_id: str,
    day: date,
    km: float,
    minutes: float,
    hr: float | None = None,
    hour: int = 7,
) -> None:
    start = datetime.combine(day, time(hour), CST)
    seconds = minutes * 60
    with db.connection() as conn:
        conn.execute(
            """
            INSERT INTO workouts (user_id, external_id, start_time, end_time, tz_offset,
                local_date, distance_m, duration_s, avg_speed_mps, avg_heart_rate, source_json)
            VALUES (%s, %s, %s, %s, '+0800', %s, %s, %s, %s, %s, %s)
            """,
            (
                user_id,
                f"run-{uuid.uuid4().hex[:8]}",
                start,
                start + timedelta(seconds=seconds),
                day,
                km * 1000,
                seconds,
                km * 1000 / seconds if seconds else 0,
                hr,
                json.dumps({}),
            ),
        )
