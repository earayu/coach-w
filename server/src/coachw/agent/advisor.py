"""AsyncCoachAdvisor (COCH-33): a strong text brain behind the Route B realtime coach.

It never sits on the voice path. Four triggers, nothing timed: a finished split, a correction
the rules raised (debounced), a question the realtime model delegates, and the end of the
session. Three outputs only: a one- or two-sentence strategy memo in the coach's instructions,
at most one restrained line through the cue queue (`SILENT` when there is nothing worth saying),
and long-term memories written through the runner's idempotent store.

Results arrive late by nature: a memo older than the last one applied is dropped and a memo
expires; a delegated answer is always returned, whatever else finished first.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from collections import deque
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from coachw.agent.transcript import classify
from coachw.coach.events import CoachEvent
from coachw.protocol import CuePriority
from coachw.runner.memories import KINDS

logger = logging.getLogger("coachw.agent")

Think = Callable[..., Awaitable[str | None]]

SILENT = "SILENT"
DRIFT_COOLDOWN_S = 240.0
MEMO_TTL_S = 360.0
DELEGATION_TIMEOUT_S = 8.0
# The whole wrap-up, inside LiveKit's 10 s shutdown budget; each model gets a share of it.
WRAP_UP_TIMEOUT_S = 8.0
WRAP_UP_MODEL_TIMEOUT_S = 3.5
CONVERSATION_LINES = 40
MEMO_CHARS = 120
SAY_CHARS = 80

SYSTEM = """\
你是跑步教练团队的后台分析师，不直接对跑者说话。你看到跑者画像、手表实时状态、刚发生的事件和最近对话。
只输出一个 JSON 对象：{"memo": "...", "say": "..."}
- memo：给前台教练的一两句当下策略备忘（不超过 60 字），没有新判断就给空字符串。
- say：只有确有高价值的生理洞察（或要回答跑者的问题）时，给前台一句可以直接转述的话（不超过 40 字）；否则必须是 "SILENT"。
- 只用给你的数字，禁止估计；不要寒暄，不要复述数据。"""

WRAP_UP = """\
你是跑步教练团队的后台分析师。跑步刚结束，下面是跑者画像、最后的状态和对话。
只提炼跑者亲口说过、以后长期有用的事（目标、伤病、偏好、备注），不要推测，不要记一次性的数字。
只输出 JSON：{"memories": [{"kind": "goal|injury|preference|note", "content": "..."}]}，没有就给空数组。"""


@dataclass(frozen=True, slots=True)
class Advice:
    memo: str = ""
    say: str = ""
    memories: list[tuple[str, str]] = field(default_factory=list)


def _json_object(text: str) -> dict[str, Any] | None:
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        value = json.loads(text[start : end + 1])
    except json.JSONDecodeError:
        return None
    return value if isinstance(value, dict) else None


def parse_advice(text: str | None) -> Advice:
    """What the model said, reduced to the three allowed outputs. Anything else is silence."""
    data = _json_object(text or "")
    if data is None:
        return Advice()
    say = str(data.get("say") or "").strip()
    if SILENT in say.upper():
        say = ""
    memories = [
        (str(m.get("kind")), str(m.get("content") or "").strip())
        for m in data.get("memories") or []
        if isinstance(m, dict) and m.get("kind") in KINDS and str(m.get("content") or "").strip()
    ]
    return Advice(str(data.get("memo") or "").strip()[:MEMO_CHARS], say[:SAY_CHARS], memories)


class AsyncCoachAdvisor:
    def __init__(
        self,
        think: Think,
        *,
        status: Callable[[], str | None],
        set_memo: Callable[[str], Awaitable[None]],
        speak: Callable[[str], None],
        remember: Callable[[str, str], Awaitable[dict[str, Any]]] | None = None,
        card: str = "",
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.think = think
        self.status = status
        self.set_memo = set_memo
        self.speak = speak
        self.remember = remember
        self.card = card
        self.clock = clock
        self.conversation: deque[str] = deque(maxlen=CONVERSATION_LINES)
        self._tasks: set[asyncio.Task[None]] = set()
        self._busy = False
        self._seen_splits: set[str] = set()
        self._pending_split: str | None = None
        self._closed = False
        self._drift_at: float | None = None
        self._asked = 0
        self._memo_version = 0
        self._memo_expiry: asyncio.Task[None] | None = None

    # -- triggers ------------------------------------------------------------------------------

    def on_event(self, event: CoachEvent) -> None:
        """Told every rule event, every second they hold: picks the two it cares about."""
        if event.kind.startswith("split:"):
            if event.kind not in self._seen_splits:
                self._seen_splits.add(event.kind)
                what = f"刚完成一个分段：{event.facts}"
                if self._busy:
                    self._pending_split = what  # the latest split, asked once the work is done
                else:
                    self._spawn(what)
        elif event.priority is CuePriority.CORRECTION:
            now = self.clock()
            if self._drift_at is None or now - self._drift_at >= DRIFT_COOLDOWN_S:
                self._drift_at = now
                self._spawn(f"规则发现明显偏离：{event.facts}")

    def on_item(self, ev: Any) -> None:
        """`conversation_item_added`: keeps the last lines for questions and the wrap-up. Cues
        and status summaries sent as user turns (the omni path) are not the runner's words."""
        item = ev.item
        text = getattr(item, "text_content", None)
        kind = classify(getattr(item, "role", None), text or "")
        if text and kind in ("user", "coach"):
            self.conversation.append(f"{'跑者' if kind == 'user' else '教练'}：{text}")

    async def answer(self, question: str) -> str:
        """A delegated question: the answer for the realtime coach to say, or "" when none."""
        advice = await self._ask(
            f"跑者问：{question}\n请在 say 里给出回答（不要 SILENT）。", DELEGATION_TIMEOUT_S
        )
        return advice.say if advice else ""

    async def wrap_up(self) -> int:
        """After the run: store what is worth keeping. Returns how many memories were written."""
        if self.remember is None or not self.conversation:
            return 0
        text = await self.think(WRAP_UP, self._context(), timeout_s=WRAP_UP_MODEL_TIMEOUT_S)
        written = 0
        for kind, content in parse_advice(text).memories:
            try:
                if (await self.remember(kind, content)).get("ok"):
                    written += 1
            except Exception as e:
                logger.warning("advisor memory write failed: %s", type(e).__name__)
        logger.info("advisor wrap-up stored %d memories", written)
        return written

    async def finish(self) -> None:
        """Session end: the wrap-up within its budget, then nothing left running, even when the
        wrap-up fails, times out or is cancelled."""
        try:
            await asyncio.wait_for(self.wrap_up(), WRAP_UP_TIMEOUT_S)
        except Exception as e:
            logger.warning("advisor wrap-up skipped: %s", type(e).__name__)
        finally:
            await self.aclose()

    async def aclose(self) -> None:
        self._closed = True
        tasks = [*self._tasks, *([self._memo_expiry] if self._memo_expiry else [])]
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    # -- work ----------------------------------------------------------------------------------

    def _spawn(self, what: str) -> None:
        if self._busy or self._closed:
            return  # one background thought at a time; the next trigger brings fresh data
        self._busy = True
        task = asyncio.create_task(self._advise(what))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def _advise(self, what: str) -> None:
        try:
            advice = await self._ask(what)
            if advice and advice.say:
                self.speak(advice.say)
        except Exception as e:  # never let the advisor touch the voice
            logger.warning("advisor failed: %s", type(e).__name__)
        finally:
            self._busy = False
            if (pending := self._pending_split) is not None:
                self._pending_split = None
                self._spawn(pending)

    def _context(self) -> str:
        parts = [self.card or "（新跑者，没有画像）", self.status() or "（没有实时状态）"]
        if self.conversation:
            parts.append("最近对话：\n" + "\n".join(self.conversation))
        return "\n\n".join(parts)

    async def _ask(self, what: str, timeout_s: float | None = None) -> Advice | None:
        self._asked += 1
        mine = self._asked
        text = await self.think(SYSTEM, f"{self._context()}\n\n{what}", timeout_s=timeout_s)
        if text is None:
            return None  # Magpie down or slow: the realtime coach carries on alone
        advice = parse_advice(text)
        # only the shared memo is versioned: an older thought never replaces a newer memo
        if advice.memo and mine > self._memo_version:
            self._memo_version = mine
            await self.set_memo(f"【后台策略备忘】{advice.memo}")
            self._expire_memo_later()
        return advice

    def _expire_memo_later(self) -> None:
        if self._memo_expiry is not None:
            self._memo_expiry.cancel()

        async def expire() -> None:
            await asyncio.sleep(MEMO_TTL_S)
            await self.set_memo("")

        self._memo_expiry = asyncio.create_task(expire())
