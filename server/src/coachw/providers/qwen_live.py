"""Route B (COCH-33): full-duplex realtime coaches on DashScope's `/api-ws/v1/realtime`.

- `v2_live_duplex`: `qwen-audio-4-live`. It speaks the v4 `session.*` protocol, which shares
  nothing with the 3.x frames of `livekit-plugins-aliyun`, so it is a thin `llm.DuplexModel` of its
  own, run by LiveKit's `DuplexRealtimeAdapter` (continuous output split into generations,
  `supports_overlapping_speech`: the runner and the coach may talk at once, the model yields).
- `v2_live_omni`: `qwen3.8-omni-flash-realtime` on the plugin path of the old `qwen` coach (with
  its workarounds), kept as a lighter comparison.

The 4-live protocol, as measured on the Hong Kong host (2026-12-31/2027-01-01, COCH-33 review):
- every client event carries a fresh UUID `event_id`;
- `session.update` always sends the whole session (a partial one loses `delegation`, `voice` or
  `tools`) and never `max_history_turns` (rejected);
- audio up: `session.input_audio.append` (16 kHz mono PCM16); down: `session.output_audio.delta`
  (24 kHz mono PCM16, continuous, no `response.*` events); transcripts:
  `session.input_transcript.delta` (the runner) and `session.output_transcript.delta` (the coach);
- speaking on request: `session.commentary.append` (no `response.create`, no
  `conversation.item.create`); the server answers `session.commentary.appended` and speaks;
- client delegation: `session.delegation.created` (question in `summary`, else `arguments.request`)
  answered with `session.commentary.append` carrying the `delegation_id`;
- tool calls: `response.output_item.done` with a `function_call` item, top level or wrapped in a
  `session.event`; the result goes back as `session.item.create` with a `function_call_output`;
- the session is usable once `session.updated` arrives: a socket that drops before it counts as a
  failed connection (a voice the model rejects closes with 1011 right after the first update).
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import json
import logging
import time
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping
from typing import Any

import aiohttp
from livekit import rtc
from livekit.agents import llm, utils
from livekit.agents.types import NOT_GIVEN, NotGivenOr
from livekit.plugins import aliyun

from coachw.providers.qwen import _RealtimeSession as _QwenSession

logger = logging.getLogger("coachw.agent")

DEFAULT_URL = "wss://dashscope.aliyuncs.com/api-ws/v1/realtime"
LIVE_MODEL = "qwen-audio-4-live"
LIVE_VOICE = "yunshu"  # the 4-live default; longanhuan_v4 closed the session with 1011
OMNI_MODEL = "qwen3.8-omni-flash-realtime"
OMNI_VOICE = "Tina"
OMNI_VAD_SILENCE_MS = 1200
IN_RATE, OUT_RATE = 16000, 24000
DELEGATE_WHEN = (
    "跑者问到需要结合历史跑步记录、训练计划、配速策略或身体状态深度判断的问题时交给后台；"
    "闲聊、报实时数字、打招呼、被打断时自己直接接。"
)
DELEGATION_FALLBACK = "后台暂时没有结论，先按他现在的感觉给一句稳妥的建议，别编数字。"
# the runner's words count as said once no new piece arrives for this long
INPUT_FINAL_AFTER_S = 1.0
RECONNECT_ATTEMPTS = 5
RECONNECT_BACKOFF_S = 2.0
CONNECT_TIMEOUT_S = 10.0

Delegate = Callable[[str], Awaitable[str]]


def _get(env: Mapping[str, str], name: str, default: str) -> str:
    return env.get(name, "").strip() or default


def function_call_item(event: Mapping[str, Any]) -> dict[str, Any] | None:
    """The `function_call` item of a `response.output_item.done`, at the top level or wrapped in
    a `session.event`; None for anything else."""
    if event.get("type") == "session.event":
        inner = next(
            (
                v
                for v in event.values()
                if isinstance(v, dict) and v.get("type") == "response.output_item.done"
            ),
            None,
        )
        return function_call_item(inner) if inner is not None else None
    if event.get("type") != "response.output_item.done":
        return None
    item = event.get("item")
    if isinstance(item, dict) and item.get("type") == "function_call" and item.get("call_id"):
        return item
    return None


def delegation_question(event: Mapping[str, Any]) -> str:
    if summary := str(event.get("summary") or "").strip():
        return summary
    try:
        args = json.loads(event.get("arguments") or "{}")
    except (TypeError, json.JSONDecodeError):
        return ""
    return str(args.get("request") or "").strip() if isinstance(args, dict) else ""


class LiveDuplexModel(llm.DuplexModel):
    def __init__(self, *, api_key: str, model: str, voice: str, url: str = DEFAULT_URL) -> None:
        super().__init__(
            capabilities=llm.DuplexCapabilities(
                user_transcription=True,
                auto_tool_reply_generation=True,
                mutable_instructions=True,
                mutable_tools=True,
            )
        )
        self.api_key, self._model, self.voice, self.url = api_key, model, voice, url
        self.delegate: Delegate | None = None
        """Answers the model's delegated questions; set by the agent (the advisor)."""

    @property
    def model(self) -> str:
        return self._model

    @property
    def provider(self) -> str:
        return "dashscope"

    def session(self) -> LiveDuplexSession:
        return LiveDuplexSession(self)

    async def aclose(self) -> None:
        return None


class LiveDuplexSession(llm.DuplexSession):
    _duplex_model: LiveDuplexModel

    def __init__(self, model: LiveDuplexModel) -> None:
        super().__init__(model)
        self._instructions = ""
        self._tools = llm.ToolContext.empty()
        self._audio_ch: utils.aio.Chan[llm.DuplexAudioFrame] = utils.aio.Chan()
        self._resampler: rtc.AudioResampler | None = None
        self._bytes = utils.audio.AudioByteStream(IN_RATE, 1, samples_per_channel=IN_RATE // 10)
        self._ws: aiohttp.ClientWebSocketResponse | None = None
        self._out: asyncio.Queue[str] = asyncio.Queue()
        self._heard = ""
        self._heard_id = ""
        self._heard_timer: asyncio.TimerHandle | None = None
        self._delegations: set[asyncio.Task[None]] = set()
        self._calls: set[str] = set()  # call ids already handed to LiveKit on this socket
        # the session is usable once the server confirms it; a cue asked before then waits here
        self._ready = False
        self._pending_commentary: str | None = None
        self._failures = 0
        self._main = asyncio.create_task(self._run(), name="LiveDuplexSession.run")

    # -- outbound ------------------------------------------------------------------------------

    def send(self, event: dict[str, Any]) -> None:
        event["event_id"] = uuid.uuid4().hex
        if self._ws is None or self._ws.closed:
            return  # nothing to send it on: audio and asks of a dead socket are worthless
        self._out.put_nowait(json.dumps(event, ensure_ascii=False))

    def session_update(self) -> dict[str, Any]:
        tools = self._tools.parse_function_tools("openai") if self._tools.flatten() else []
        return {
            "type": "session.update",
            "session": {
                "modalities": ["text", "audio"],
                "voice": self._duplex_model.voice,
                "input_audio_format": "pcm",
                "output_audio_format": "pcm",
                "turn_detection": {"type": "duplex"},
                "delegation": {"type": "client", "instructions": DELEGATE_WHEN},
                "instructions": self._instructions,
                "tools": tools,
            },
        }

    def push_audio(self, frame: rtc.AudioFrame) -> None:
        if frame.sample_rate != IN_RATE or frame.num_channels != 1:
            if self._resampler is None:
                self._resampler = rtc.AudioResampler(frame.sample_rate, IN_RATE, num_channels=1)
            frames = self._resampler.push(_mono(frame))
        else:
            frames = [frame]
        for f in frames:
            for chunk in self._bytes.write(f.data.tobytes()):
                self.send(
                    {
                        "type": "session.input_audio.append",
                        "audio": base64.b64encode(chunk.data.tobytes()).decode(),
                    }
                )

    def commentary(self, content: str, delegation_id: str | None = None) -> None:
        if not self._ready and not delegation_id:
            # a greeting asked before the handshake: the latest one is said once it is done
            self._pending_commentary = content
            return
        event: dict[str, Any] = {"type": "session.commentary.append", "content": content}
        if delegation_id:
            event["delegation_id"] = delegation_id
        self.send(event)

    async def _update_instructions(self, instructions: str) -> None:
        self._instructions = instructions
        self.send(self.session_update())

    async def _update_tools(self, tools: list[llm.Tool]) -> None:
        self._tools = llm.ToolContext(tools)
        self.send(self.session_update())

    async def _append_items(self, items: list[llm.ChatItem]) -> None:
        # only tool results go back; anything else the model must know rides in the instructions
        for item in items:
            if item.type == "function_call_output":
                self.send(
                    {
                        "type": "session.item.create",
                        "item": {
                            "type": "function_call_output",
                            "call_id": item.call_id,
                            "output": item.output,
                        },
                    }
                )

    def _update_options(self, *, tool_choice: NotGivenOr[llm.ToolChoice | None] = NOT_GIVEN):
        return None

    def _generate_reply(self, *, instructions: NotGivenOr[str] = NOT_GIVEN, **_: Any) -> None:
        if isinstance(instructions, str) and instructions:
            self.commentary(instructions)

    @property
    def audio_stream(self) -> AsyncIterator[llm.DuplexAudioFrame]:
        return self._audio_ch.__aiter__()

    @property
    def tools(self) -> llm.ToolContext:
        return self._tools

    # -- inbound -------------------------------------------------------------------------------

    def on_server_event(self, event: dict[str, Any]) -> None:
        kind = event.get("type")
        if kind == "session.output_audio.delta":
            pcm = base64.b64decode(event.get("delta") or "")
            if pcm:
                frame = rtc.AudioFrame(pcm, OUT_RATE, 1, len(pcm) // 2)
                self._audio_ch.send_nowait(llm.DuplexAudioFrame(frame, event.get("start_ms")))
        elif kind == "session.output_transcript.delta":
            self._finish_heard()  # the coach answers: the runner's turn is over
            if text := event.get("delta") or event.get("text"):
                self.emit(
                    "transcript_delta",
                    llm.DuplexOutputTranscriptDelta(
                        text, event.get("start_ms"), event.get("end_ms")
                    ),
                )
        elif kind == "session.input_transcript.delta":
            self._on_heard(str(event.get("delta") or event.get("text") or ""))
        elif kind == "session.delegation.created":
            self._delegate(event)
        elif kind == "session.updated":
            self._on_updated()
        elif (call := function_call_item(event)) is not None:
            self._on_function_call(call)
        elif kind == "error":
            error = event.get("error") or {}
            logger.warning("4-live error: %s", error.get("code") or error.get("type"))
        elif kind not in ("session.created", "session.commentary.appended"):
            logger.debug("4-live event not handled: %s", kind)

    def _on_updated(self) -> None:
        self._ready = True
        self._failures = 0  # only a confirmed session counts as a good connection
        if (pending := self._pending_commentary) is not None:
            self._pending_commentary = None
            self.commentary(pending)

    def _on_function_call(self, item: dict[str, Any]) -> None:
        call_id = str(item["call_id"])
        if call_id in self._calls:
            return  # the same call reported twice runs once
        self._calls.add(call_id)
        self.emit(
            "function_call",
            llm.FunctionCall(
                call_id=call_id,
                name=str(item.get("name") or ""),
                arguments=str(item.get("arguments") or "{}"),
            ),
        )

    def _on_heard(self, text: str) -> None:
        if not text:
            return
        if not self._heard:
            self._heard_id = utils.shortuuid("item_")
            self.emit("input_speech_started", llm.InputSpeechStartedEvent())
        self._heard += text
        self.emit(
            "input_audio_transcription_completed",
            llm.InputTranscriptionCompleted(self._heard_id, self._heard, is_final=False),
        )
        if self._heard_timer is not None:
            self._heard_timer.cancel()
        self._heard_timer = asyncio.get_running_loop().call_later(
            INPUT_FINAL_AFTER_S, self._finish_heard
        )

    def _finish_heard(self) -> None:
        if self._heard_timer is not None:
            self._heard_timer.cancel()
            self._heard_timer = None
        if not self._heard:
            return
        heard, self._heard = self._heard, ""
        self.emit("input_speech_stopped", llm.InputSpeechStoppedEvent(True))
        self.emit(
            "input_audio_transcription_completed",
            llm.InputTranscriptionCompleted(self._heard_id, heard, is_final=True),
        )

    def _delegate(self, event: dict[str, Any]) -> None:
        delegation_id = str(event.get("delegation_id") or "")
        if not delegation_id:
            return
        task = asyncio.create_task(self._answer(delegation_id, delegation_question(event)))
        self._delegations.add(task)
        task.add_done_callback(self._delegations.discard)

    async def _answer(self, delegation_id: str, question: str) -> None:
        result = DELEGATION_FALLBACK
        if (delegate := self._duplex_model.delegate) is not None:
            try:
                result = await delegate(question) or DELEGATION_FALLBACK
            except Exception as e:  # the advisor must never take the voice down
                logger.warning("delegation failed: %s", type(e).__name__)
        self.commentary(result, delegation_id)

    def _cancel_delegations(self) -> None:
        for task in self._delegations:
            task.cancel()
        self._delegations.clear()

    # -- connection ----------------------------------------------------------------------------

    async def _connect(self, http: aiohttp.ClientSession) -> aiohttp.ClientWebSocketResponse:
        m = self._duplex_model
        headers = {"Authorization": f"Bearer {m.api_key}", "x-dashscope-dataInspection": "disable"}
        return await asyncio.wait_for(
            http.ws_connect(f"{m.url}?model={m.model}", headers=headers), CONNECT_TIMEOUT_S
        )

    async def _failed(self, error: Exception) -> bool:
        """Counts a failed connection and waits out the backoff; True when it is time to give up."""
        self._failures += 1
        logger.warning("4-live connection failed (%d): %s", self._failures, type(error).__name__)
        if self._failures >= RECONNECT_ATTEMPTS:
            self.emit(
                "error",
                llm.RealtimeModelError(
                    timestamp=time.time(),
                    label=self._duplex_model.label,
                    error=error,
                    recoverable=False,
                ),
            )
            return True
        await asyncio.sleep(min(RECONNECT_BACKOFF_S * 2 ** (self._failures - 1), 10))
        return False

    async def _run(self) -> None:
        await self._configured.wait()  # the whole configuration goes in the first update
        async with aiohttp.ClientSession() as http:
            while not self._closing:
                try:
                    ws = await self._connect(http)
                except (TimeoutError, aiohttp.ClientError) as e:
                    if await self._failed(e):
                        return
                    continue
                if self._ws is not None:
                    self._cancel_delegations()  # asked on the old socket, unanswerable here
                    self.emit("session_reconnected", llm.RealtimeSessionReconnectedEvent())
                self._ws = ws
                self._out = asyncio.Queue()
                self._ready = False
                self._calls.clear()
                self.send(self.session_update())
                writer = asyncio.create_task(self._write(ws))
                try:
                    await self._read(ws)
                finally:
                    await utils.aio.cancel_and_wait(writer)
                if not self._ready and not self._closing:
                    # dropped before the session was confirmed (e.g. 1011 on the first update)
                    error = ConnectionError(f"closed before session.updated: {ws.close_code}")
                    if await self._failed(error):
                        return

    async def _write(self, ws: aiohttp.ClientWebSocketResponse) -> None:
        while True:
            data = await self._out.get()
            try:
                await ws.send_str(data)
            except (ConnectionResetError, aiohttp.ClientError):
                return

    async def _read(self, ws: aiohttp.ClientWebSocketResponse) -> None:
        async for msg in ws:
            if msg.type is aiohttp.WSMsgType.TEXT:
                try:
                    self.on_server_event(json.loads(msg.data))
                except Exception as e:  # one bad event must not end the session
                    logger.warning("4-live event failed: %s", type(e).__name__)
        logger.info("4-live socket closed: %s", ws.close_code)

    async def aclose(self) -> None:
        await super().aclose()
        self._cancel_delegations()
        self._calls.clear()
        self._pending_commentary = None
        self._finish_heard()
        if self._ws is not None:
            with contextlib.suppress(Exception):
                await self._ws.close()
        await utils.aio.cancel_and_wait(self._main)
        self._audio_ch.close()


def _mono(frame: rtc.AudioFrame) -> rtc.AudioFrame:
    if frame.num_channels == 1:
        return frame
    data = frame.data  # interleaved int16
    first = data[:: frame.num_channels]
    return rtc.AudioFrame(first.tobytes(), frame.sample_rate, 1, frame.samples_per_channel)


def create_live_duplex(env: Mapping[str, str], *, voice: str = "") -> llm.DuplexRealtimeAdapter:
    """`voice`: the coach's own voice (COCH-42); "" keeps `QWEN_LIVE_VOICE` / the default."""
    key = _get(env, "DASHSCOPE_API_KEY", "")
    if not key:
        raise ValueError("DASHSCOPE_API_KEY is required")
    return llm.DuplexRealtimeAdapter(
        LiveDuplexModel(
            api_key=key,
            model=_get(env, "QWEN_LIVE_MODEL", LIVE_MODEL),
            voice=voice or _get(env, "QWEN_LIVE_VOICE", LIVE_VOICE),
            url=_get(env, "QWEN_LIVE_BASE_URL", DEFAULT_URL),
        )
    )


# -- omni: the 3.x plugin with an unlisted model ---------------------------------------------------

# a listed model/voice pair the plugin validates before we switch to the real model
_LISTED_MODEL, _LISTED_VOICE = "qwen-audio-3.1-realtime-flash", "longanqian_v3.1"


class _UnlistedSession(_QwenSession):
    """The `qwen` session (keeps untranscribed audio turns on tool syncs, ignores benign errors)
    with token usage counted without a price: the plugin has none for this model."""

    def _record_response_usage_cost(
        self, *, response_id: str, usage: dict[str, Any]
    ) -> tuple[int, int, int, int]:
        i = usage.get("input_tokens_details") or {}
        o = usage.get("output_tokens_details") or {}
        return (
            int(i.get("text_tokens", 0) or 0),
            int(i.get("audio_tokens", 0) or 0),
            int(o.get("text_tokens", 0) or 0),
            int(o.get("audio_tokens", 0) or 0),
        )


class _UnlistedModel(aliyun.realtime.RealtimeModel):
    def __init__(self, *, model: str, voice: str, **kwargs: Any) -> None:
        super().__init__(model=_LISTED_MODEL, voice=_LISTED_VOICE, **kwargs)
        self._opts.model = model  # type: ignore[assignment]
        self._opts.voice = voice

    def session(self, *, turn_detection_disabled: bool = False) -> _UnlistedSession:
        session = _UnlistedSession(self, turn_detection_disabled=turn_detection_disabled)
        self._sessions.add(session)
        return session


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
