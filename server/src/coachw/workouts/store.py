"""Runs and athletes in PostgreSQL (COCH-25).

A run arrives as one validated Health Auto Export (HAE) v2 workout (`api/running_page.py`). It is
kept twice over, on purpose:

- typed columns for dashboards, with `summary_polyline` already trimmed by the owner's
  `privacy_trim_m` (`privacy.py`): the only route any display reads;
- `source_json` + `raw_route_json`: the upload as it came, private, so the token-protected
  running_page export and its merge rule behave exactly as the JSON files did (COCH-23).

Every query that feeds a display selects named columns and never `raw_route_json`.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from psycopg import Connection, errors
from psycopg.types.json import Jsonb

from coachw.db.database import Database
from coachw.workouts.privacy import summary_polyline

HAE_TIME = "%Y-%m-%d %H:%M:%S %z"
METRES = {"m": 1.0, "km": 1000.0, "mi": 1609.344, "ft": 0.3048}
INDOOR_NAMES = ("Indoor Run", "室内 跑步")

HANDLE_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{1,29}$")
# short names that would read as part of the site rather than a person
RESERVED_HANDLES = frozenset(
    {"about", "admin", "api", "app", "assets", "help", "login", "me", "settings", "static", "u"}
    | {"support", "www", "v1", "coach", "coach-w", "coachw", "running", "null", "undefined"}
)
MAX_DISPLAY_NAME = 40
MAX_TRIM_M = 1000

Outcome = Literal["created", "updated", "unchanged"]


def handle_problem(handle: str) -> str | None:
    """Why `handle` cannot be used, or None when it can."""
    if not HANDLE_RE.fullmatch(handle):
        return "handle must be 2-30 of a-z, 0-9, '_' or '-', starting with a letter or digit"
    if handle in RESERVED_HANDLES:
        return "this handle is reserved"
    return None


def _offset(start: datetime) -> str:
    total = int(start.utcoffset().total_seconds() // 60)  # type: ignore[union-attr]
    sign = "-" if total < 0 else "+"
    return f"{sign}{abs(total) // 60:02d}:{abs(total) % 60:02d}"


def _route_points(route: Iterable[Mapping[str, float]] | None) -> list[tuple[float, float]]:
    return [(float(p["latitude"]), float(p["longitude"])) for p in route or ()]


def columns(hae: Mapping[str, Any], trim_m: int) -> dict[str, Any]:
    """Typed columns of one HAE workout; the route only as its trimmed summary."""
    start = datetime.strptime(hae["start"], HAE_TIME)
    end = datetime.strptime(hae["end"], HAE_TIME)
    distance = float(hae["distance"]["qty"]) * METRES[hae["distance"]["units"]]
    duration = float(hae["duration"])
    hr = hae.get("avgHeartRate")
    up = hae.get("elevationUp")
    route = hae.get("route")
    indoor = hae.get("isIndoor")
    return {
        "start_time": start,
        "end_time": end,
        "tz_offset": _offset(start),
        "local_date": start.date(),
        "distance_m": distance,
        "duration_s": duration,
        "avg_speed_mps": distance / duration,
        "avg_heart_rate": float(hr["qty"]) if hr else None,
        "elevation_gain_m": float(up["qty"]) * METRES[up["units"]] if up else None,
        "is_indoor": bool(indoor) if indoor is not None else hae["name"] in INDOOR_NAMES,
        "summary_polyline": summary_polyline(_route_points(route), trim_m),
    }


@dataclass(frozen=True, slots=True)
class Profile:
    handle: str | None
    display_name: str
    is_public: bool
    privacy_trim_m: int

    def private(self) -> dict[str, Any]:
        """What the athlete sees about themselves."""
        return {
            "handle": self.handle,
            "display_name": self.display_name,
            "is_public": self.is_public,
            "privacy_trim_m": self.privacy_trim_m,
        }

    def public(self) -> dict[str, Any]:
        """What anyone may see: never athlete_id, apple_sub or settings."""
        return {"handle": self.handle, "display_name": self.display_name}


class HandleTaken(Exception):
    pass


# columns a display may read: no raw_route_json, no source_json
RUN_COLUMNS = (
    "id, start_time, tz_offset, local_date, distance_m, duration_s, avg_heart_rate,"
    " elevation_gain_m, is_indoor, summary_polyline"
)
KEY_COLUMNS = ("user_id", "external_id")
PROFILE_COLUMNS = "id, handle, display_name, is_public, privacy_trim_m"


class WorkoutStore:
    def __init__(self, db: Database) -> None:
        self.db = db

    # --- athletes ---

    @staticmethod
    def _user(conn: Connection, athlete_id: str) -> dict[str, Any]:
        """The athlete's row, created on first sight."""
        row = conn.execute(
            f"""
            INSERT INTO users (athlete_id) VALUES (%s)
            ON CONFLICT (athlete_id) DO UPDATE SET athlete_id = EXCLUDED.athlete_id
            RETURNING {PROFILE_COLUMNS}
            """,
            (athlete_id,),
        ).fetchone()
        assert row is not None
        return row

    @staticmethod
    def _profile(row: Mapping[str, Any]) -> Profile:
        return Profile(row["handle"], row["display_name"], row["is_public"], row["privacy_trim_m"])

    def profile(self, athlete_id: str) -> Profile:
        with self.db.connection() as conn:
            return self._profile(self._user(conn, athlete_id))

    def update_profile(self, athlete_id: str, changes: Mapping[str, Any]) -> Profile:
        """Apply validated changes. A new privacy_trim_m redoes every summary_polyline of the
        athlete in the same transaction, so no display ever reads a line cut the old way."""
        allowed = {"handle", "display_name", "is_public", "privacy_trim_m"}
        assert set(changes) <= allowed, set(changes) - allowed
        with self.db.connection() as conn, conn.transaction():
            user = self._user(conn, athlete_id)
            if changes:
                sets = ", ".join(f"{name} = %({name})s" for name in changes)
                try:
                    user = conn.execute(
                        f"UPDATE users SET {sets}, updated_at = now() WHERE id = %(id)s"
                        f" RETURNING {PROFILE_COLUMNS}",
                        {**changes, "id": user["id"]},
                    ).fetchone()
                except errors.UniqueViolation:  # the only unique column a profile sets
                    raise HandleTaken from None
                assert user is not None
            if "privacy_trim_m" in changes:
                self._retrim(conn, user["id"], user["privacy_trim_m"])
            return self._profile(user)

    @staticmethod
    def _retrim(conn: Connection, user_id: Any, trim_m: int) -> None:
        rows = conn.execute(
            "SELECT id, raw_route_json FROM workouts"
            " WHERE user_id = %s AND raw_route_json IS NOT NULL",
            (user_id,),
        ).fetchall()
        for row in rows:
            line = summary_polyline(_route_points(row["raw_route_json"]), trim_m)
            conn.execute(
                "UPDATE workouts SET summary_polyline = %s, updated_at = now() WHERE id = %s",
                (line, row["id"]),
            )

    def public_user(self, handle: str) -> tuple[Any, Profile] | None:
        """(user id, profile) of a public page; None when absent or private."""
        with self.db.connection() as conn:
            row = conn.execute(
                f"SELECT {PROFILE_COLUMNS} FROM users WHERE handle = %s AND is_public",
                (handle,),
            ).fetchone()
        return (row["id"], self._profile(row)) if row else None

    def own_user(self, athlete_id: str) -> tuple[Any, Profile]:
        with self.db.connection() as conn:
            row = self._user(conn, athlete_id)
        return row["id"], self._profile(row)

    # --- runs ---

    def merge(self, athlete_id: str, workouts: Iterable[Mapping[str, Any]]) -> dict[str, int]:
        """Upsert HAE workouts by (athlete, id), in one transaction. Optional fields missing
        from a later upload keep their stored value (the rule running_page applies)."""
        counts = {"created": 0, "updated": 0, "unchanged": 0}
        with self.db.connection() as conn, conn.transaction():
            user = self._user(conn, athlete_id)
            for workout in workouts:
                counts[self._merge_one(conn, user, workout)] += 1
        return counts

    @staticmethod
    def _merge_one(
        conn: Connection, user: Mapping[str, Any], incoming: Mapping[str, Any]
    ) -> Outcome:
        existing = conn.execute(
            "SELECT source_json, raw_route_json FROM workouts"
            " WHERE user_id = %s AND external_id = %s FOR UPDATE",
            (user["id"], incoming["id"]),
        ).fetchone()
        stored = None
        if existing is not None:
            stored = dict(existing["source_json"])
            if existing["raw_route_json"] is not None:
                stored["route"] = existing["raw_route_json"]
        merged = dict(incoming) if stored is None else {**stored, **incoming}
        if merged == stored:
            return "unchanged"
        route = merged.get("route")
        source = {k: v for k, v in merged.items() if k != "route"}
        values = {
            **columns(merged, user["privacy_trim_m"]),
            "user_id": user["id"],
            "external_id": merged["id"],
            "raw_route_json": Jsonb(route) if route is not None else None,
            "source_json": Jsonb(source),
        }
        names = list(values)
        updates = ", ".join(f"{n} = EXCLUDED.{n}" for n in names if n not in KEY_COLUMNS)
        conn.execute(
            f"""
            INSERT INTO workouts ({", ".join(names)})
            VALUES ({", ".join(f"%({n})s" for n in names)})
            ON CONFLICT (user_id, external_id) DO UPDATE SET
            {updates}, updated_at = now()
            """,
            values,
        )
        return "created" if existing is None else "updated"

    def export(self, athlete_ids: Iterable[str], since: datetime | None = None) -> list[dict]:
        """The HAE workouts of these athletes, oldest first, raw routes included. Only for the
        token-protected running_page export: running_page trims the routes itself."""
        with self.db.connection() as conn:
            rows = conn.execute(
                """
                SELECT w.source_json, w.raw_route_json FROM workouts w
                JOIN users u ON u.id = w.user_id
                WHERE u.athlete_id = ANY(%s) AND (%s::timestamptz IS NULL OR w.start_time >= %s)
                ORDER BY w.start_time, w.external_id
                """,
                (list(athlete_ids), since, since),
            ).fetchall()
        out = []
        for row in rows:
            workout = dict(row["source_json"])
            if row["raw_route_json"] is not None:
                workout["route"] = row["raw_route_json"]
            out.append(workout)
        return out

    def runs(self, user_id: Any) -> list[dict[str, Any]]:
        """Every run of one athlete for a dashboard, newest first; display columns only."""
        with self.db.connection() as conn:
            return conn.execute(
                f"SELECT {RUN_COLUMNS} FROM workouts WHERE user_id = %s"
                " ORDER BY start_time DESC, id",
                (user_id,),
            ).fetchall()


def local_start(start_time: datetime, tz_offset: str) -> datetime:
    """Wall-clock start in the run's own offset, without tzinfo."""
    sign = -1 if tz_offset.startswith("-") else 1
    hours, minutes = tz_offset[1:].split(":")
    offset = timedelta(hours=int(hours), minutes=int(minutes)) * sign
    return (start_time.astimezone(UTC) + offset).replace(tzinfo=None)
