"""Profile registry: the wire `activity` (HealthKit activity type name) → profile (spec 5)."""

from __future__ import annotations

from dataclasses import replace

from coachw.profiles.base import ActivityProfile
from coachw.profiles.fallback import FALLBACK
from coachw.profiles.running import RUNNING

# coach-w coaches running only (COCH-25; walking and hiking went in COCH-24, cycling in COCH-25)
PROFILES: tuple[ActivityProfile, ...] = (RUNNING,)


def _index(profiles: tuple[ActivityProfile, ...]) -> dict[str, ActivityProfile]:
    index: dict[str, ActivityProfile] = {}
    for profile in profiles:
        for activity in profile.activity_types:
            if activity in index:
                raise ValueError(f"activity {activity!r} is claimed by two profiles")
            index[activity] = profile
    return index


_BY_ACTIVITY = _index(PROFILES)


def activity_spoken_in(text: str) -> str | None:
    """The activity named first in what the athlete said, e.g. "开始跑步吧" → running."""
    found = [
        (pos, profile.activity_types[0])
        for profile in PROFILES
        for word in profile.spoken_names
        if (pos := text.find(word)) >= 0
    ]
    return min(found)[1] if found else None


def profile_for(activity: str) -> ActivityProfile:
    """The profile for `activity`; any other name (e.g. a cycling or walking workout started from
    an older app) gets the fallback rather than an error."""
    if profile := _BY_ACTIVITY.get(activity):
        return profile
    # claim the activity so the session does not reload the fallback on every frame
    return replace(FALLBACK, activity_types=(activity,))
