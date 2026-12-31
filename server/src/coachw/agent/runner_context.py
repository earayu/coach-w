"""What the coach knows about the athlete across sessions, from PostgreSQL (COCH-28).

Bound to one athlete for one session: the profile card put into the instructions at the start,
the `get_history` tool and the long-term memories. `user_id` comes signed from the token API
(`SessionMeta.user_id`), which resolved it under the athlete's invite, so a session only ever
sees its own athlete's rows. The database calls are synchronous; the agent runs them in a thread.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from datetime import date, datetime, tzinfo
from typing import Any

from coachw.db.database import Database
from coachw.runner.card import profile_card
from coachw.runner.history import RunnerHistory
from coachw.runner.memories import KINDS, MemoryStore

logger = logging.getLogger("coachw.agent")


class RunnerContext:
    def __init__(
        self,
        db: Database,
        user_id: str,
        tz: tzinfo,
        today: Callable[[tzinfo], date] = lambda tz: datetime.now(tz).date(),
    ) -> None:
        self.db = db
        self.user_id = user_id
        self.history = RunnerHistory(db)
        self.memories = MemoryStore(db)
        self._tz = tz
        self._today = today

    @classmethod
    async def open(cls, url: str, user_id: str, tz: tzinfo) -> RunnerContext:
        # connections are made on first use: a database that is down never holds the session
        db = Database(url, min_size=0, max_size=2)
        await asyncio.to_thread(db.open)
        return cls(db, user_id, tz)

    async def aclose(self) -> None:
        await asyncio.to_thread(self.db.close)

    def today(self) -> date:
        return self._today(self._tz)

    async def card(self) -> str:
        summary = await asyncio.to_thread(self.history.summary, self.user_id, self.today())
        # counts only: the card itself is health data
        logger.info(
            "runner card built runs=%d memories=%d", summary.total_runs, len(summary.memories)
        )
        return profile_card(summary, self.today())

    async def runs(self, days: int, limit: int) -> dict[str, Any]:
        return await asyncio.to_thread(
            self.history.lookup, self.user_id, self.today(), days=days, limit=limit
        )

    async def remember(self, kind: str, content: str) -> dict[str, Any]:
        if kind not in KINDS:
            return {"ok": False, "reason": f"kind must be one of {KINDS}"}
        if not content.strip():
            return {"ok": False, "reason": "empty content"}
        outcome, memory = await asyncio.to_thread(
            self.memories.remember, self.user_id, kind, content
        )
        return {"ok": True, "outcome": outcome, "id": memory.id, "content": memory.content}

    async def forget(self, content: str) -> dict[str, Any]:
        if not content.strip():
            return {"ok": False, "reason": "empty content"}
        forgotten = await asyncio.to_thread(self.memories.forget, self.user_id, content)
        return {"ok": forgotten > 0, "forgotten": forgotten}
