"""Runs and athletes in PostgreSQL (COCH-25).

A run arrives as one validated Health Auto Export (HAE) v2 workout (`api/running_page.py`). It is
kept twice over, on purpose:

- typed columns for dashboards, with `summary_polyline` already trimmed by the owner's
  `privacy_trim_m` (`privacy.py`): the only route any display reads;
- `source_json` + `raw_route_json`: the upload as it came, private, so the token-protected
  running_page export and its merge rule behave exactly as the JSON files did (COCH-23).

Every query that feeds a display selects named columns and never `raw_route_json`.

An athlete id is bound to the invite that first wrote it (`users.invite_name`): every later read
or write must come with the same invite, so someone else's invite code cannot reach a known
athlete id (`WrongInvite`). Reads never create a row.

A signed-in account (COCH-39) reaches its row by the user id in its access token (`user_id=`):
the row is locked by id, and when it is gone (the account was deleted, perhaps while this request
was in flight) the call raises `AccountGone` and creates nothing. Only invite requests may create
a row on first write, so a write racing `DELETE /v1/me` can never bring the account back.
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
DEFAULT_TRIM_M = 200  # the column default in 0001_users_workouts.sql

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


# an athlete nothing has been written for yet: what the database would create
NEW_PROFILE = Profile(None, "", False, DEFAULT_TRIM_M)


class HandleTaken(Exception):
    pass


class AccountGone(Exception):
    """The signed-in account no longer exists (deleted): nothing may be written for it (401)."""


class WrongInvite(Exception):
    """The athlete id belongs to another invite (or to none, for rows not yet bound)."""


# columns a display may read: no raw_route_json, no source_json
RUN_COLUMNS = (
    "id, start_time, tz_offset, local_date, distance_m, duration_s, avg_heart_rate,"
    " elevation_gain_m, is_indoor, summary_polyline"
)
KEY_COLUMNS = ("user_id", "external_id")
PROFILE_COLUMNS = "id, handle, display_name, is_public, privacy_trim_m"
USER_COLUMNS = f"{PROFILE_COLUMNS}, invite_name"


class WorkoutStore:
    def __init__(self, db: Database) -> None:
        self.db = db

    # --- athletes ---

    @staticmethod
    def _owned(row: Mapping[str, Any] | None, invite_name: str | None) -> Mapping[str, Any] | None:
        if row is not None and row["invite_name"] != invite_name:
            raise WrongInvite
        return row

    @classmethod
    def _find(
        cls, conn: Connection, athlete_id: str, invite_name: str | None
    ) -> Mapping[str, Any] | None:
        """The athlete's row, or None; never writes."""
        row = conn.execute(
            f"SELECT {USER_COLUMNS} FROM users WHERE athlete_id = %s", (athlete_id,)
        ).fetchone()
        return cls._owned(row, invite_name)

    @staticmethod
    def _account_row(
        conn: Connection, user_id: str, athlete_id: str, *, lock: bool
    ) -> Mapping[str, Any]:
        """A signed-in account's row by its user id (locked for a write); never creates one."""
        row = conn.execute(
            f"SELECT {USER_COLUMNS}, athlete_id FROM users WHERE id = %s"
            + (" FOR UPDATE" if lock else ""),
            (user_id,),
        ).fetchone()
        if row is None or row["athlete_id"] != athlete_id:
            raise AccountGone
        return row

    @classmethod
    def _user(
        cls,
        conn: Connection,
        athlete_id: str,
        invite_name: str | None,
        user_id: str | None = None,
    ) -> Mapping[str, Any]:
        """The athlete's row for a write. A signed-in account (`user_id`) must still exist;
        an invite request creates the row (bound to the invite) on first write."""
        if user_id is not None:
            return cls._account_row(conn, user_id, athlete_id, lock=True)
        if invite_name is None:  # a signed-in account: its row exists or it was deleted
            row = cls._find(conn, athlete_id, None)
            if row is None:
                raise WrongInvite
            return row
        row = conn.execute(
            f"""
            INSERT INTO users (athlete_id, invite_name) VALUES (%s, %s)
            ON CONFLICT (athlete_id) DO UPDATE SET athlete_id = EXCLUDED.athlete_id
            RETURNING {USER_COLUMNS}
            """,
            (athlete_id, invite_name),
        ).fetchone()
        row = cls._owned(row, invite_name)
        assert row is not None
        return row

    def ensure_user(self, athlete_id: str, invite_name: str | None) -> str:
        """The athlete's `users.id` for a coach session, created and bound to the invite on
        first use like any write (the coach keeps memories there, COCH-28). Raises
        WrongInvite."""
        with self.db.connection() as conn, conn.transaction():
            return str(self._user(conn, athlete_id, invite_name)["id"])

    def bind(self, athlete_id: str, invite_name: str) -> None:
        """Bind an athlete to an invite, also when its row has no invite yet. Only for the
        operator's import (`migrate_running_page`); a request never claims an unbound row."""
        with self.db.connection() as conn, conn.transaction():
            row = conn.execute(
                f"""
                INSERT INTO users (athlete_id, invite_name) VALUES (%s, %s)
                ON CONFLICT (athlete_id) DO UPDATE
                SET invite_name = COALESCE(users.invite_name, EXCLUDED.invite_name)
                RETURNING {USER_COLUMNS}
                """,
                (athlete_id, invite_name),
            ).fetchone()
            self._owned(row, invite_name)

    @staticmethod
    def _profile(row: Mapping[str, Any]) -> Profile:
        return Profile(row["handle"], row["display_name"], row["is_public"], row["privacy_trim_m"])

    def profile(
        self, athlete_id: str, invite_name: str | None, user_id: str | None = None
    ) -> Profile:
        with self.db.connection() as conn:
            row = (
                self._account_row(conn, user_id, athlete_id, lock=False)
                if user_id is not None
                else self._find(conn, athlete_id, invite_name)
            )
        return self._profile(row) if row else NEW_PROFILE

    def update_profile(
        self,
        athlete_id: str,
        invite_name: str | None,
        changes: Mapping[str, Any],
        user_id: str | None = None,
    ) -> Profile:
        """Apply validated changes. A new privacy_trim_m redoes every summary_polyline of the
        athlete in the same transaction, so no display ever reads a line cut the old way."""
        allowed = {"handle", "display_name", "is_public", "privacy_trim_m"}
        assert set(changes) <= allowed, set(changes) - allowed
        with self.db.connection() as conn, conn.transaction():
            user = self._user(conn, athlete_id, invite_name, user_id)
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

    def own_user(
        self, athlete_id: str, invite_name: str | None, user_id: str | None = None
    ) -> tuple[Any, Profile]:
        """(user id, profile); (None, NEW_PROFILE) for an athlete with nothing stored yet."""
        with self.db.connection() as conn:
            row = (
                self._account_row(conn, user_id, athlete_id, lock=False)
                if user_id is not None
                else self._find(conn, athlete_id, invite_name)
            )
        return (row["id"], self._profile(row)) if row else (None, NEW_PROFILE)

    # --- runs ---

    def merge(
        self,
        athlete_id: str,
        invite_name: str | None,
        workouts: Iterable[Mapping[str, Any]],
        user_id: str | None = None,
    ) -> dict[str, int]:
        """Upsert HAE workouts by (athlete, id), in one transaction. Optional fields missing
        from a later upload keep their stored value (the rule running_page applies)."""
        counts = {"created": 0, "updated": 0, "unchanged": 0}
        with self.db.connection() as conn, conn.transaction():
            user = self._user(conn, athlete_id, invite_name, user_id)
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
        if user_id is None:
            return []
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
