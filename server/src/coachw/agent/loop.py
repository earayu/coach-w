"""The once-a-second coach loop: asks the brain what to say and makes it happen (spec 4.2).

Timing is decided by `CoachBrain`; this loop only turns a delivery into speech, an interruption
for emergencies, and a `coach.cue` for the watch.

The v2 core (COCH-28) speaks a cue as `generate_reply(instructions=...)` and gets the live status
per athlete turn (`CoachAgent.on_user_turn_completed`). The legacy Qwen 3.1 path ignores
mid-conversation system items, so there a cue is a user-role turn and this loop keeps a status
summary in the conversation (spec 4.7, 14.1).
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from collections.abc import Awaitable, Callable
from typing import Protocol

from coachw.coach.brain import CoachBrain, Delivery
from coachw.protocol import CoachCue

logger = logging.getLogger("coachw.agent")

TICK_S = 1.0
SUMMARY_EVERY_S = 45.0
# Fragments of one sentence each start a turn; one refresh per couple of seconds is enough.
SPEAKING_REFRESH_S = 2.0
# A model that takes no conversation items gets the live status in its instructions this often.
STATUS_NOTE_EVERY_S = 15.0

BUSY_AGENT_STATES = ("speaking", "thinking")


class Session(Protocol):
    @property
    def user_state(self) -> str: ...

    @property
    def agent_state(self) -> str: ...

    def generate_reply(self, **kwargs: str) -> object: ...

    def interrupt(self) -> object: ...


class Agent(Protocol):
    async def apply_profile(self) -> None: ...

    async def inject_status(self, text: str) -> None: ...

    async def set_note(self, key: str, text: str) -> None: ...


class CoachLoop:
    def __init__(
        self,
        brain: CoachBrain,
        agent: Agent,
        session: Session,
        publish_cue: Callable[[CoachCue], Awaitable[None]],
        clock: Callable[[], float] = time.monotonic,
        *,
        legacy: bool = False,
        status_note: bool = False,
    ) -> None:
        self.legacy = legacy
        self.status_note = status_note
        """4-live (COCH-33): the status goes into the instructions, not the conversation."""
        self.brain = brain
        self.agent = agent
        self.session = session
        self.publish_cue = publish_cue
        self.clock = clock
        self._profile_version = 0
        self._summary_at = clock()
        self._summary_injected_at: float | None = None

    async def run(self) -> None:
        while True:
            try:
                await self.step()
            except Exception as e:
                # never let one bad tick end coaching; never log metric values
                logger.exception("coach loop step failed: %s", type(e).__name__)
            await asyncio.sleep(TICK_S)

    async def step(self) -> None:
        if self.brain.profile_version != self._profile_version:
            version = self.brain.profile_version
            await self.agent.apply_profile()
            self._profile_version = version

        user_speaking = self.session.user_state == "speaking"
        agent_busy = self.session.agent_state in BUSY_AGENT_STATES
        delivery = self.brain.tick(user_speaking=user_speaking, agent_speaking=agent_busy)
        if delivery:
            await self.deliver(delivery)
            return

        if user_speaking or agent_busy:
            return
        if self.legacy and self.clock() - self._summary_at >= SUMMARY_EVERY_S:
            await self.refresh_status()
        elif self.status_note and self.clock() - self._summary_at >= STATUS_NOTE_EVERY_S:
            self._summary_at = self.clock()
            await self.agent.set_note("status", self.brain.status_summary() or "")

    async def athlete_started_speaking(self) -> None:
        """Legacy only. Put the watch's readings of this moment in front of the model before the
        athlete's turn ends: Qwen answers on its own at the end of the turn, often without calling
        get_metrics, and then had only old numbers or none (COCH-18)."""
        if (
            self._summary_injected_at is not None
            and self.clock() - self._summary_injected_at < SPEAKING_REFRESH_S
        ):
            return
        try:
            await self.refresh_status()
            # the age only, never the readings: they are health data
            age, latest = self.brain.state.age_s(), self.brain.state.latest
            logger.info(
                "status refreshed as the athlete spoke, frame age %s seq %s",
                "none" if age is None else f"{age:.1f}s",
                latest.seq if latest else None,
            )
        except Exception as e:
            logger.warning("status refresh failed: %s", type(e).__name__)

    async def refresh_status(self) -> None:
        if not (text := self.brain.status_summary()):
            return
        now = self.clock()
        prev_at, prev_injected = self._summary_at, self._summary_injected_at
        self._summary_at = now
        self._summary_injected_at = now
        try:
            await self.agent.inject_status(text)
        except Exception:
            self._summary_at, self._summary_injected_at = prev_at, prev_injected
            raise

    async def deliver(self, delivery: Delivery) -> None:
        cue = delivery.cue
        if delivery.interrupt:
            # the speech playing may refuse interruption; the emergency then waits behind it
            with contextlib.suppress(RuntimeError):
                self.session.interrupt()
        if self.legacy:
            # Qwen ignores mid-conversation system items and answers the last user turn instead
            # (measured, spec 14.1)
            self.session.generate_reply(user_input=delivery.instructions)
        else:
            self.session.generate_reply(instructions=delivery.instructions)
        logger.info(
            "cue released id=%s kind=%s priority=%s interrupt=%s watch=%s",
            cue.id,
            cue.event.kind,
            cue.priority,
            delivery.interrupt,
            delivery.watch is not None,
        )
        if delivery.watch:
            try:
                await self.publish_cue(delivery.watch)
            except Exception as e:
                logger.warning("publish coach.cue failed: %s", type(e).__name__)
