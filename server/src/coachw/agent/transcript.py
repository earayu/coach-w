"""Full conversation transcript of each coach session, kept on the server (spec 11).

The maintainer wants every conversation kept so feedback given by voice is never lost (COCH-13).
Off unless `COACHW_TRANSCRIPT_DIR` is set. One JSON Lines file per session:
`<dir>/<YYYY-MM-DD>/<room>.jsonl`, a header line, then one line per conversation item:
`user` (what the athlete said), `coach` (what the coach said), `cue` (a proactive prompt the coach
system gave the model) and `status` (a background summary). Text is kept as said, which may
include spoken numbers such as heart rate; nothing else from the metrics stream is written.
"""

from __future__ import annotations

import json
import logging
import os
import re
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

logger = logging.getLogger("coachw.agent")

CUE_PREFIX = "【教练提示】"
PLACEHOLDER = re.compile(r"^\s*\[(?:ERROR|工具调用)")
_NOT_WORDS = re.compile(r"[\s\W_]+")
# the status summary opens with "【运动状态，仅供参考，不要回复】"
STATUS_PREFIX = "【运动状态"


def transcript_dir(env: dict[str, str] | os._Environ[str] = os.environ) -> Path | None:
    value = env.get("COACHW_TRANSCRIPT_DIR", "").strip()
    return Path(value) if value else None


def is_empty_turn(text: str) -> bool:
    """A transcript without a single word: noise the VAD took for speech."""
    return not _NOT_WORDS.sub("", text)


def classify(role: str | None, text: str) -> str | None:
    """Transcript kind of a conversation item; None for items that are not conversation."""
    if role == "assistant":
        # "[ERROR: ...]", "[工具调用]": the model's placeholder, not something the coach said
        return "glitch" if PLACEHOLDER.match(text) else "coach"
    if role == "user":
        if text.startswith(CUE_PREFIX):
            return "cue"
        if text.startswith(STATUS_PREFIX):
            return "status"
        return "user"
    return None


class Transcript:
    """Appends one session's conversation to its file. Write errors are logged, never raised."""

    def __init__(
        self,
        directory: Path,
        *,
        room: str,
        athlete_id: str,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._clock = clock
        started = clock()
        self.path = directory / started.strftime("%Y-%m-%d") / f"{room}.jsonl"
        self.lines = 0
        self.erased = False
        self._write(
            {
                "type": "session",
                "ts": started.isoformat(),
                "room": room,
                "athlete_id": athlete_id,
            },
            create=True,
        )

    def add(self, kind: str, text: str, **extra: Any) -> None:
        text = text.strip()
        if not text:
            return
        self._write({"ts": self._clock().isoformat(), "type": kind, "text": text, **extra})

    def on_item_added(self, ev: Any) -> None:
        item = ev.item
        text = getattr(item, "text_content", None) or ""
        kind = classify(getattr(item, "role", None), text)
        if kind is None:
            return
        extra = {"interrupted": True} if getattr(item, "interrupted", False) else {}
        self.add(kind, text, **extra)

    def attach(self, session: Any) -> None:
        session.on("conversation_item_added", self.on_item_added)

    def _write(self, record: dict[str, Any], *, create: bool = False) -> None:
        # Only the header creates the file. If it is gone later, the athlete deleted their
        # account (api/erase.py) mid-session: recreating it would leave a file without the
        # header that names them, which no later deletion could find (COCH-42).
        data = (json.dumps(record, ensure_ascii=False) + "\n").encode("utf-8")
        flags = os.O_WRONLY | os.O_APPEND | (os.O_CREAT if create else 0)
        try:
            if create:
                self.path.parent.mkdir(parents=True, exist_ok=True)
            fd = os.open(self.path, flags, 0o644)
        except FileNotFoundError:
            # gone after the header: erased with the account; without a header: never written
            self.erased = not create and self.lines > 0
            if create:
                logger.warning("transcript write failed: FileNotFoundError")
            return
        except OSError as e:
            logger.warning("transcript write failed: %s", type(e).__name__)
            return
        try:
            os.write(fd, data)
            self.lines += 1
        except OSError as e:
            logger.warning("transcript write failed: %s", type(e).__name__)
        finally:
            os.close(fd)


def recent_conversation(
    directory: Path,
    athlete_id: str,
    now: datetime,
    *,
    max_age_s: float,
    limit: int,
) -> list[tuple[str, str]]:
    """What this athlete and the coach said in the last `max_age_s`, oldest first, at most `limit`
    lines of `("user" | "coach", text)`.

    A coach that starts after the link dropped for good (a new room) continues the conversation
    from here instead of greeting a stranger (COCH-15).
    """
    if limit <= 0:
        return []
    since = now - timedelta(seconds=max_age_s)
    day_count = (now.date() - since.date()).days + 1
    days = [
        (since.date() + timedelta(days=i)).strftime("%Y-%m-%d") for i in range(max(1, day_count))
    ]
    lines: list[tuple[datetime, str, str]] = []
    for day in days:
        for path in sorted((directory / day).glob("*.jsonl")):
            try:
                raw_lines = path.read_text(encoding="utf-8").splitlines()
            except OSError:
                continue
            mine = False
            for raw in raw_lines:
                if not raw.strip():
                    continue
                try:
                    record = json.loads(raw)
                except ValueError:
                    continue
                if not isinstance(record, dict):
                    continue
                if record.get("type") == "session":
                    mine = record.get("athlete_id") == athlete_id
                    continue
                if not mine or record.get("type") not in ("user", "coach"):
                    continue
                try:
                    ts = datetime.fromisoformat(record["ts"])
                except (KeyError, TypeError, ValueError):
                    continue
                if since <= ts <= now:
                    lines.append((ts, record["type"], str(record.get("text", ""))))
    lines.sort(key=lambda line: line[0])
    return [(kind, text) for _, kind, text in lines[-limit:]]
