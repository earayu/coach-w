"""Long-term memories the coach keeps about an athlete (`coach_memories`, COCH-28).

Only what the athlete said themselves: a goal, an injury, how they like to be coached. The same
thing said again is not stored twice: a memory whose words contain the new one (or are contained
by it) is refreshed, or replaced by the longer, more detailed wording.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Literal

from coachw.db.database import Database

KINDS = ("goal", "injury", "preference", "note")
# how the card lists them: what could hurt the athlete first
CARD_ORDER = ("injury", "goal", "preference", "note")
MAX_CONTENT = 200
# Older memories go inactive beyond this many per athlete: the card has little room anyway.
MAX_ACTIVE = 20

Outcome = Literal["created", "updated", "unchanged"]

_NOT_WORDS = re.compile(r"[\s\W_]+")
_SPACES = re.compile(r"\s+")


@dataclass(frozen=True, slots=True)
class Memory:
    id: int
    kind: str
    content: str


def _key(text: str) -> str:
    return _NOT_WORDS.sub("", text).lower()


def clean(content: str) -> str:
    return _SPACES.sub(" ", content).strip()[:MAX_CONTENT]


def _memory(row: dict[str, Any]) -> Memory:
    return Memory(row["id"], row["kind"], row["content"])


class MemoryStore:
    def __init__(self, db: Database) -> None:
        self.db = db

    def active(self, user_id: str) -> list[Memory]:
        """Active memories, injuries first, then goals, preferences and notes; newest first."""
        with self.db.connection() as conn:
            rows = conn.execute(
                """
                SELECT id, kind, content FROM coach_memories
                WHERE user_id = %s AND active
                ORDER BY array_position(%s::text[], kind), updated_at DESC, id DESC
                """,
                (user_id, list(CARD_ORDER)),
            ).fetchall()
        return [_memory(r) for r in rows]

    def remember(self, user_id: str, kind: str, content: str) -> tuple[Outcome, Memory]:
        """Store what the athlete told the coach. Raises ValueError for an unknown kind or
        empty content."""
        if kind not in KINDS:
            raise ValueError(f"kind must be one of {KINDS}")
        text = clean(content)
        key = _key(text)
        if not key:
            raise ValueError("content is empty")
        with self.db.connection() as conn, conn.transaction():
            # serialize this athlete's writes on their user row: FOR UPDATE below locks nothing
            # while they have no memories yet, so two first writes would both insert
            conn.execute("SELECT id FROM users WHERE id = %s FOR UPDATE", (user_id,))
            rows = conn.execute(
                "SELECT id, kind, content FROM coach_memories"
                " WHERE user_id = %s AND kind = %s AND active ORDER BY id FOR UPDATE",
                (user_id, kind),
            ).fetchall()
            for row in rows:
                old = _key(row["content"])
                if key in old:
                    # said again, or a shorter version of what is already known
                    conn.execute(
                        "UPDATE coach_memories SET updated_at = now() WHERE id = %s", (row["id"],)
                    )
                    return "unchanged", _memory(row)
                if old in key:
                    # the same thing with more detail
                    conn.execute(
                        "UPDATE coach_memories SET content = %s, updated_at = now() WHERE id = %s",
                        (text, row["id"]),
                    )
                    return "updated", Memory(row["id"], kind, text)
            new = conn.execute(
                "INSERT INTO coach_memories (user_id, kind, content) VALUES (%s, %s, %s)"
                " RETURNING id, kind, content",
                (user_id, kind, text),
            ).fetchone()
            conn.execute(
                """
                UPDATE coach_memories SET active = FALSE, updated_at = now()
                WHERE id IN (
                    SELECT id FROM coach_memories WHERE user_id = %s AND active
                    ORDER BY updated_at DESC, id DESC OFFSET %s
                )
                """,
                (user_id, MAX_ACTIVE),
            )
        assert new is not None
        return "created", _memory(new)

    def forget(self, user_id: str, content: str) -> int:
        """Deactivate the athlete's memories that mention `content` (e.g. an injury that has
        healed). Returns how many."""
        key = _key(content)
        if not key:
            return 0
        with self.db.connection() as conn, conn.transaction():
            rows = conn.execute(
                "SELECT id, content FROM coach_memories WHERE user_id = %s AND active FOR UPDATE",
                (user_id,),
            ).fetchall()
            ids = [r["id"] for r in rows if key in _key(r["content"])]
            if ids:
                conn.execute(
                    "UPDATE coach_memories SET active = FALSE, updated_at = now()"
                    " WHERE id = ANY(%s)",
                    (ids,),
                )
        return len(ids)
