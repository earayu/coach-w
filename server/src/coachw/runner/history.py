"""An athlete's past runs, straight from PostgreSQL (COCH-28).

`RunnerHistory.summary` gathers everything the profile card needs in one read-only query when a
session starts; `RunnerHistory.lookup` answers the coach's get_history tool (the last N runs or
the last N days, with the window before for comparison). Display columns only, never routes.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any

from coachw.coach.format import format_pace_seconds
from coachw.db.database import Database
from coachw.runner.memories import Memory

MAX_LIMIT = 20
MAX_DAYS = 365
# The card's numbers cover this much: volume (7 / 30 days) and heart-rate habits (90 days).
RECENT_DAYS = 90


@dataclass(frozen=True, slots=True)
class Run:
    local_date: date
    distance_m: float
    duration_s: float
    avg_heart_rate: float | None = None

    @property
    def pace_s(self) -> float:
        """Seconds per kilometre."""
        return self.duration_s / self.distance_m * 1000

    def as_tool(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "date": self.local_date.isoformat(),
            "distance_km": round(self.distance_m / 1000, 2),
            "duration_s": round(self.duration_s),
            "pace_per_km": format_pace_seconds(self.pace_s),
        }
        if self.avg_heart_rate is not None:
            out["avg_hr"] = round(self.avg_heart_rate)
        return out


@dataclass(frozen=True, slots=True)
class RunnerSummary:
    """What the profile card is written from."""

    recent: list[Run] = field(default_factory=list)
    """Runs of the last RECENT_DAYS days, newest first."""
    last: list[Run] = field(default_factory=list)
    """The last five runs, however old, newest first."""
    total_runs: int = 0
    longest_m: float | None = None
    best_5k_pace_s: float | None = None
    """Best average pace of any run of 5 km or more."""
    best_10k_pace_s: float | None = None
    memories: list[Memory] = field(default_factory=list)


def _run(row: dict[str, Any]) -> Run:
    day = row["local_date"]
    return Run(
        local_date=day if isinstance(day, date) else date.fromisoformat(day),
        distance_m=float(row["distance_m"]),
        duration_s=float(row["duration_s"]),
        avg_heart_rate=None if row["avg_heart_rate"] is None else float(row["avg_heart_rate"]),
    )


def _runs(raw: Any) -> list[Run]:
    rows = json.loads(raw) if isinstance(raw, str) else raw
    return [_run(r) for r in rows or ()]


def _totals(runs: list[Run]) -> dict[str, Any]:
    distance = sum(r.distance_m for r in runs)
    duration = sum(r.duration_s for r in runs)
    out: dict[str, Any] = {"runs": len(runs), "distance_km": round(distance / 1000, 2)}
    if distance > 0:
        out["avg_pace_per_km"] = format_pace_seconds(duration / distance * 1000)
    hrs = [r.avg_heart_rate for r in runs if r.avg_heart_rate is not None]
    if hrs:
        out["avg_hr"] = round(sum(hrs) / len(hrs))
    return out


# runs that cannot be read as a pace (no distance, no time) are left out everywhere
_RUNS = "SELECT local_date, distance_m, duration_s, avg_heart_rate, start_time FROM workouts"
_VALID = "user_id = %(user)s AND distance_m > 0 AND duration_s > 0"

SUMMARY_SQL = f"""
WITH r AS ({_RUNS} WHERE {_VALID})
SELECT
    (SELECT count(*) FROM r) AS total_runs,
    (SELECT max(distance_m) FROM r) AS longest_m,
    (SELECT min(duration_s / distance_m * 1000) FROM r WHERE distance_m >= 5000) AS best_5k,
    (SELECT min(duration_s / distance_m * 1000) FROM r WHERE distance_m >= 10000) AS best_10k,
    (SELECT coalesce(json_agg(x ORDER BY x.start_time DESC), '[]')
       FROM (SELECT * FROM r WHERE local_date >= %(since)s) x) AS recent,
    (SELECT coalesce(json_agg(x ORDER BY x.start_time DESC), '[]')
       FROM (SELECT * FROM r ORDER BY start_time DESC LIMIT 5) x) AS last,
    (SELECT coalesce(json_agg(m ORDER BY m.rank, m.updated_at DESC, m.id DESC), '[]')
       FROM (SELECT id, kind, content, updated_at,
                    array_position(ARRAY['injury', 'goal', 'preference', 'note'], kind) AS rank
               FROM coach_memories WHERE user_id = %(user)s AND active) m) AS memories
"""


class RunnerHistory:
    def __init__(self, db: Database) -> None:
        self.db = db

    def summary(self, user_id: str, today: date) -> RunnerSummary:
        with self.db.connection() as conn:
            row = conn.execute(
                SUMMARY_SQL, {"user": user_id, "since": today - timedelta(days=RECENT_DAYS)}
            ).fetchone()
        assert row is not None
        memories = row["memories"]
        memories = json.loads(memories) if isinstance(memories, str) else memories
        return RunnerSummary(
            recent=_runs(row["recent"]),
            last=_runs(row["last"]),
            total_runs=row["total_runs"],
            longest_m=row["longest_m"],
            best_5k_pace_s=row["best_5k"],
            best_10k_pace_s=row["best_10k"],
            memories=[Memory(m["id"], m["kind"], m["content"]) for m in memories],
        )

    def lookup(self, user_id: str, today: date, *, days: int = 0, limit: int = 5) -> dict:
        """The get_history tool: with `days`, every run of the last `days` days (listing the
        newest `limit`) against the `days` before; else the last `limit` runs against the
        `limit` before them."""
        limit = max(1, min(int(limit), MAX_LIMIT))
        days = max(0, min(int(days), MAX_DAYS))
        with self.db.connection() as conn:
            if days:
                since = today - timedelta(days=days - 1)
                rows = conn.execute(
                    f"{_RUNS} WHERE {_VALID} AND local_date >= %(before)s ORDER BY start_time DESC",
                    {"user": user_id, "before": since - timedelta(days=days)},
                ).fetchall()
                runs = [_run(r) for r in rows]
                current = [r for r in runs if r.local_date >= since]
                previous = [r for r in runs if r.local_date < since]
                window: dict[str, Any] = {"days": days, "since": since.isoformat()}
            else:
                rows = conn.execute(
                    f"{_RUNS} WHERE {_VALID} ORDER BY start_time DESC LIMIT %(n)s",
                    {"user": user_id, "n": limit * 2},
                ).fetchall()
                runs = [_run(r) for r in rows]
                current, previous = runs[:limit], runs[limit:]
                window = {"last_runs": limit}
        if not current and not previous:
            return {"available": True, "source": "server", "runs": [], "note": "no runs yet"}
        out: dict[str, Any] = {
            "available": True,
            "source": "server",
            "window": window,
            "runs": [r.as_tool() for r in current[:limit]],
            "totals": _totals(current),
        }
        if previous:
            out["previous_totals"] = _totals(previous)
        return out
