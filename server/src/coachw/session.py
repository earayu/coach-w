"""Contract between the token API and the coach agent (docs/spec.md 3.1).

The API signs `SessionMeta` into the athlete's LiveKit token as participant metadata; the
agent reads it back from the participant. The athlete cannot change it (no
`can_update_own_metadata` grant).
"""

from __future__ import annotations

import json
import uuid
from dataclasses import asdict, dataclass

AGENT_NAME = "coach-w"
# RPC the phone calls every few seconds to tell a dead link from a quiet one (COCH-15).
HEARTBEAT_METHOD = "coach.ping"
# RPC the coach calls on the athlete's phone to look around them (spec 7.5).
PLACES_METHOD = "coach.places"

# RPC the coach calls on the athlete's phone to start a workout on the watch (spec 7.6), and the
# activities the phone offers (`apple/Shared/WorkoutActivity.swift` wire names).
START_METHOD = "coach.start"
STARTABLE_ACTIVITIES = ("running",)

# RPC the coach calls on the athlete's phone to pause, resume or end the workout (spec 7.6).
CONTROL_METHOD = "coach.control"
CONTROL_ACTIONS = ("pause", "resume", "end")

# RPC the coach calls on the athlete's phone to read local workout history summaries (spec 11).
HISTORY_METHOD = "coach.history"


def parse_athlete_id(raw: str) -> str:
    """Normalize an athlete id (a UUID generated on the phone). Raises ValueError."""
    return str(uuid.UUID(raw))


@dataclass(frozen=True, slots=True)
class SessionMeta:
    athlete_id: str
    max_session_s: int
    voice_provider: str = ""
    """The engine to run (an engine id in `providers.PROVIDER_SPECS`); "" = default. For a coach
    the phone picked this is the coach's engine, so an agent that predates coaches still runs."""
    user_id: str = ""
    """The athlete's `users.id`, resolved by the token API for this invite (COCH-28); "" when
    the server keeps no database or the athlete belongs to another invite: no history, no
    memories."""
    coach_id: str = ""
    """The coach the phone picked (`warm`, `strict`, `buddy`, `pacer`, COCH-42): its persona and
    voice; "" = none picked (an engine id, or the server default)."""

    def to_json(self) -> str:
        return json.dumps(asdict(self), separators=(",", ":"))

    @classmethod
    def from_json(cls, raw: str) -> SessionMeta:
        data = json.loads(raw)
        return cls(
            athlete_id=parse_athlete_id(data["athlete_id"]),
            max_session_s=int(data["max_session_s"]),
            voice_provider=str(data.get("voice_provider") or ""),
            user_id=str(data.get("user_id") or ""),
            coach_id=str(data.get("coach_id") or ""),
        )

    @property
    def requested(self) -> str:
        """What the phone asked for: the coach, else the engine id, else "" (server default)."""
        return self.coach_id or self.voice_provider
