"""Dashboard numbers from an athlete's runs (COCH-25): summary, heatmap, months, run list.

Pure functions over the rows `WorkoutStore.runs` returns (display columns only, newest first),
so the same structure serves the athlete's own page and the public one. A few hundred to a few
thousand runs per athlete fit comfortably in memory.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping, Sequence
from typing import Any

from coachw.workouts.store import local_start

Row = Mapping[str, Any]


def _km(metres: float) -> float:
    return round(metres / 1000, 2)


def _pace(duration_s: float, distance_m: float) -> int | None:
    """Seconds per kilometre, or None without distance."""
    return round(duration_s / (distance_m / 1000)) if distance_m > 0 else None


def _avg_hr(rows: Sequence[Row]) -> float | None:
    """Duration-weighted average over the runs that have a heart rate."""
    with_hr = [r for r in rows if r["avg_heart_rate"] is not None]
    seconds = sum(r["duration_s"] for r in with_hr)
    if not seconds:
        return None
    return round(sum(r["avg_heart_rate"] * r["duration_s"] for r in with_hr) / seconds, 1)


def parse_year(raw: str) -> int | None:
    """`all` → None, `2026` → 2026; anything else raises ValueError."""
    if raw == "all":
        return None
    if len(raw) == 4 and raw.isdigit() and 1970 <= int(raw) <= 9999:
        return int(raw)
    raise ValueError("year must be 'all' or YYYY")


def run_item(r: Row) -> dict[str, Any]:
    return {
        "id": str(r["id"]),
        "local_date": r["local_date"].isoformat(),
        "start_local": local_start(r["start_time"], r["tz_offset"]).isoformat(),
        "distance_m": round(r["distance_m"], 1),
        "duration_s": round(r["duration_s"], 1),
        "avg_pace_s_per_km": _pace(r["duration_s"], r["distance_m"]),
        "avg_heart_rate": r["avg_heart_rate"],
        "elevation_gain_m": r["elevation_gain_m"],
        "is_indoor": r["is_indoor"],
        "summary_polyline": r["summary_polyline"],
    }


def summary(rows: Sequence[Row]) -> dict[str, Any]:
    distance = sum(r["distance_m"] for r in rows)
    duration = sum(r["duration_s"] for r in rows)
    longest = max(rows, key=lambda r: r["distance_m"], default=None)
    months: dict[str, list[Row]] = defaultdict(list)
    for r in rows:
        months[r["local_date"].strftime("%Y-%m")].append(r)
    hottest = max(
        months.items(), key=lambda kv: (sum(r["distance_m"] for r in kv[1]), kv[0]), default=None
    )
    elevations = [r["elevation_gain_m"] for r in rows if r["elevation_gain_m"] is not None]
    return {
        "run_count": len(rows),
        "active_days": len({r["local_date"] for r in rows}),
        "total_distance_m": round(distance, 1),
        "total_distance_km": _km(distance),
        "total_duration_s": round(duration, 1),
        "avg_pace_s_per_km": _pace(duration, distance),
        "avg_heart_rate": _avg_hr(rows),
        "total_elevation_gain_m": round(sum(elevations), 1) if elevations else None,
        "longest_run": None
        if longest is None
        else {
            "id": str(longest["id"]),
            "local_date": longest["local_date"].isoformat(),
            "distance_m": round(longest["distance_m"], 1),
            "duration_s": round(longest["duration_s"], 1),
        },
        "hottest_month": None
        if hottest is None
        else {
            "month": hottest[0],
            "distance_km": _km(sum(r["distance_m"] for r in hottest[1])),
            "run_count": len(hottest[1]),
        },
    }


def heatmap(rows: Sequence[Row]) -> list[dict[str, Any]]:
    days: dict[str, list[Row]] = defaultdict(list)
    for r in rows:
        days[r["local_date"].isoformat()].append(r)
    return [
        {
            "date": day,
            "distance_km": _km(sum(r["distance_m"] for r in runs)),
            "count": len(runs),
        }
        for day, runs in sorted(days.items())
    ]


def monthly(rows: Sequence[Row]) -> list[dict[str, Any]]:
    months: dict[str, list[Row]] = defaultdict(list)
    for r in rows:
        months[r["local_date"].strftime("%Y-%m")].append(r)
    out = []
    for month, runs in sorted(months.items()):
        distance = sum(r["distance_m"] for r in runs)
        out.append(
            {
                "month": month,
                "distance_km": _km(distance),
                "count": len(runs),
                "avg_pace_s_per_km": _pace(sum(r["duration_s"] for r in runs), distance),
            }
        )
    return out


def dashboard(profile: Mapping[str, Any], rows: Sequence[Row], year: int | None) -> dict[str, Any]:
    """The dashboard of one athlete for `year` (None = all years)."""
    years = sorted({r["local_date"].year for r in rows}, reverse=True)
    chosen = [r for r in rows if year is None or r["local_date"].year == year]
    return {
        "profile": dict(profile),
        "year": "all" if year is None else year,
        "years": years,
        "summary": summary(chosen),
        "heatmap": heatmap(chosen),
        "monthly": monthly(chosen),
        "runs": [run_item(r) for r in chosen],
    }
