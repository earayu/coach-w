"""Route B (COCH-33): full-duplex realtime coaches on DashScope's `/api-ws/v1/realtime`.

- `v2_live_duplex`: `qwen-audio-4-live`, native full duplex (`turn_detection.type = "duplex"`) with
  client delegation: small talk, live numbers and barge-in stay on the realtime model; a question
  that needs history or planning is handed to the server (`AsyncCoachAdvisor`) and its answer is
  sent back for the realtime model to say.
- `v2_live_omni`: `qwen3.8-omni-flash-realtime` on the same plugin path as the old `qwen` coach,
  kept as a lighter comparison.

Protocol rules for 4-live (measured from the Hong Kong host 2026-12-31, per COCH-33): every client
event carries a unique `event_id`; audio formats are `"pcm"`; the server rejects
`conversation.item.create`, so context (live status, strategy memo, tool results, a cue to say)
reaches the model only through `session.update` instructions. The delegation event names below
were not part of that measurement and are still to be verified live (spec 14.2).

`livekit-plugins-aliyun` 1.8.10 only accepts the 3.x model names and prices, so both models are
built from a listed name and then switched to the real one.
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from collections.abc import Awaitable, Callable, Mapping
from typing import Any

from livekit.agents import llm
from livekit.agents.types import NOT_GIVEN, NotGivenOr
from livekit.plugins import aliyun

logger = logging.getLogger("coachw.agent")

LIVE_MODEL = "qwen-audio-4-live"
LIVE_VOICE = "longanhuan_v4"
OMNI_MODEL = "qwen3.8-omni-flash-realtime"
OMNI_VOICE = "Cherry"
OMNI_VAD_SILENCE_MS = 1200
# Delegation (client type): the server asks, the client answers (to be verified live, spec 14.2).
DELEGATION_REQUESTED = "response.delegation.requested"
DELEGATION_RESULT = "delegation.result"
DELEGATE_WHEN = (
    "跑者问到需要结合历史跑步记录、训练计划、配速策略或身体状态深度判断的问题时交给后台；"
    "闲聊、报实时数字、打招呼、被打断时自己直接接。"
)
DELEGATION_FALLBACK = "后台暂时没有结论，先按他现在的感觉给一句稳妥的建议，别编数字。"
MAX_TOOL_NOTES = 3
TOOL_NOTE_CHARS = 300

Delegate = Callable[[str], Awaitable[str]]

# a listed model/voice pair the plugin validates before we switch to the real model
_LISTED_MODEL, _LISTED_VOICE = "qwen-audio-3.1-realtime-flash", "longanqian_v3.1"


def _get(env: Mapping[str, str], name: str, default: str) -> str:
    return env.get(name, "").strip() or default


class _UnlistedSession(aliyun.realtime.RealtimeSession):
    def _record_response_usage_cost(
        self, *, response_id: str, usage: dict[str, Any]
    ) -> tuple[int, int, int, int]:
        # the plugin's price table has no entry for these models: count tokens, skip the price
        i = usage.get("input_tokens_details") or {}
        o = usage.get("output_tokens_details") or {}
        return (
            int(i.get("text_tokens", 0) or 0),
            int(i.get("audio_tokens", 0) or 0),
            int(o.get("text_tokens", 0) or 0),
            int(o.get("audio_tokens", 0) or 0),
        )


class _UnlistedModel(aliyun.realtime.RealtimeModel):
    session_class: type[_UnlistedSession] = _UnlistedSession

    def __init__(self, *, model: str, voice: str, **kwargs: Any) -> None:
        super().__init__(model=_LISTED_MODEL, voice=_LISTED_VOICE, **kwargs)
        self._opts.model = model  # type: ignore[assignment]
        self._opts.voice = voice

    def session(self, *, turn_detection_disabled: bool = False) -> _UnlistedSession:
        session = self.session_class(self, turn_detection_disabled=turn_detection_disabled)
        self._sessions.add(session)
        return session


class LiveDuplexSession(_UnlistedSession):
    """One 4-live conversation. The local chat context is only a mirror: nothing in it is sent
    as a conversation item; what the model must know is folded into the instructions."""

    _realtime_model: LiveDuplexModel

    def __init__(self, realtime_model: LiveDuplexModel, **kwargs: Any) -> None:
        self._cue: str | None = None
        self._tool_notes: list[str] = []
        self._delegations: set[asyncio.Task[None]] = set()
        super().__init__(realtime_model, **kwargs)

    def send_event(self, event: dict[str, Any]) -> None:
        if event.get("type") == "conversation.item.create":
            logger.warning("4-live rejects conversation.item.create; not sent")
            return
        event.setdefault("event_id", uuid.uuid4().hex)
        super().send_event(event)

    def _composed_instructions(self) -> str:
        parts = [self._instructions or ""]
        if self._tool_notes:
            parts.append("【工具结果】\n" + "\n".join(self._tool_notes))
        if self._cue:
            parts.append(f"现在主动对跑者说：{self._cue}")
        return "\n\n".join(p for p in parts if p)

    def _push_instructions(self) -> None:
        self.send_event(
            {"type": "session.update", "session": {"instructions": self._composed_instructions()}}
        )

    def _create_session_update_event(self) -> dict[str, Any]:
        # also sent on every reconnect: delegations asked on the old socket can no longer be
        # answered there
        self._cancel_delegations()
        event = super()._create_session_update_event()
        session = event["session"]
        session["turn_detection"] = {"type": "duplex"}
        session["input_audio_format"] = session["output_audio_format"] = "pcm"
        session["delegation"] = {"type": "client", "instructions": DELEGATE_WHEN}
        if instructions := self._composed_instructions():
            session["instructions"] = instructions
        event["event_id"] = uuid.uuid4().hex
        return event

    def _create_chat_ctx_events(self) -> list[dict[str, Any]]:
        return []  # nothing to replay: the instructions carry the context

    async def update_instructions(self, instructions: str) -> None:
        self._instructions = instructions
        self._push_instructions()

    async def update_chat_ctx(self, chat_ctx: llm.ChatContext) -> None:
        new_ctx = chat_ctx.copy(
            exclude_empty_message=True, exclude_handoff=True, exclude_config_update=True
        )
        fresh = [
            f"{item.name}：{item.output[:TOOL_NOTE_CHARS]}"
            for item in new_ctx.items
            if item.type == "function_call_output" and self._chat_ctx.get_by_id(item.id) is None
        ]
        self._chat_ctx = new_ctx
        if fresh:
            self._tool_notes = (self._tool_notes + fresh)[-MAX_TOOL_NOTES:]
            self._push_instructions()

    def generate_reply(
        self, *, instructions: NotGivenOr[str] = NOT_GIVEN, **kwargs: Any
    ) -> asyncio.Future[llm.GenerationCreatedEvent]:
        if isinstance(instructions, str):
            self._cue = instructions
            self._push_instructions()
        return super().generate_reply(**kwargs)

    def _forget_cue(self) -> None:
        if self._cue is not None:
            self._cue = None
            self._push_instructions()

    def _handle_response_done(self, event: dict[str, Any]) -> None:
        super()._handle_response_done(event)
        self._forget_cue()  # said (or cut off): it must not come back in the next reply

    def _handle_server_event(self, event: dict[str, Any]) -> None:
        kind = event.get("type")
        if kind == DELEGATION_REQUESTED:
            self._start_delegation(event)
            return
        if kind == "input_audio_buffer.speech_started":
            self._forget_cue()  # barge-in: the runner speaks, the cue is dropped
        super()._handle_server_event(event)

    def _start_delegation(self, event: dict[str, Any]) -> None:
        delegation_id = str(event.get("delegation_id") or "")
        question = str(event.get("query") or event.get("question") or "")
        delegate = self._realtime_model.delegate
        if not delegation_id:
            return
        task = asyncio.create_task(self._answer(delegation_id, question, delegate))
        self._delegations.add(task)
        task.add_done_callback(self._delegations.discard)

    async def _answer(self, delegation_id: str, question: str, delegate: Delegate | None) -> None:
        result = DELEGATION_FALLBACK
        if delegate is not None:
            try:
                result = await delegate(question) or DELEGATION_FALLBACK
            except Exception as e:  # the advisor must never take the voice down
                logger.warning("delegation failed: %s", type(e).__name__)
        self.send_event(
            {"type": DELEGATION_RESULT, "delegation_id": delegation_id, "result": result}
        )

    def _cancel_delegations(self) -> None:
        for task in self._delegations:
            task.cancel()
        self._delegations.clear()

    async def aclose(self) -> None:
        self._cancel_delegations()
        await super().aclose()


class LiveDuplexModel(_UnlistedModel):
    session_class = LiveDuplexSession

    def __init__(self, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.delegate: Delegate | None = None
        """Answers the realtime model's delegated questions; set by the agent (the advisor)."""


def create_live_duplex(env: Mapping[str, str]) -> LiveDuplexModel:
    key = _get(env, "DASHSCOPE_API_KEY", "")
    if not key:
        raise ValueError("DASHSCOPE_API_KEY is required")
    kwargs: dict[str, Any] = {}
    if base_url := env.get("QWEN_LIVE_BASE_URL", "").strip():
        kwargs["base_url"] = base_url
    return LiveDuplexModel(
        model=_get(env, "QWEN_LIVE_MODEL", LIVE_MODEL),
        voice=_get(env, "QWEN_LIVE_VOICE", LIVE_VOICE),
        turn_detection={"type": "server_vad"},  # replaced by duplex in session.update
        api_key=key,
        **kwargs,
    )


def create_omni_realtime(env: Mapping[str, str]) -> llm.RealtimeModel:
    key = _get(env, "DASHSCOPE_API_KEY", "")
    if not key:
        raise ValueError("DASHSCOPE_API_KEY is required")
    silence = int(_get(env, "QWEN_OMNI_VAD_SILENCE_MS", str(OMNI_VAD_SILENCE_MS)))
    kwargs: dict[str, Any] = {}
    if base_url := env.get("QWEN_OMNI_BASE_URL", "").strip():
        kwargs["base_url"] = base_url
    return _UnlistedModel(
        model=_get(env, "QWEN_OMNI_MODEL", OMNI_MODEL),
        voice=_get(env, "QWEN_OMNI_VOICE", OMNI_VOICE),
        turn_detection={"type": "server_vad", "silence_duration_ms": silence},
        api_key=key,
        **kwargs,
    )
