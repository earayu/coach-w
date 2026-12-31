"""DashScope streaming ASR (`qwen3-asr-flash-realtime`) over its realtime WebSocket (COCH-28).

The microphone is streamed as 16 kHz PCM (`input_audio_buffer.append`); DashScope's own VAD
cuts the athlete's sentences (SILENCE_MS) and sends partial and final transcripts. LiveKit's
local Silero VAD still decides barge-in and the end of the athlete's turn.

Event names per DashScope's realtime ASR API (OpenAI-realtime style); verify against the live
endpoint after any model change (spec 14.2).
"""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

import aiohttp
from livekit import rtc
from livekit.agents import (
    DEFAULT_API_CONNECT_OPTIONS,
    APIConnectionError,
    APIConnectOptions,
    APIStatusError,
    APITimeoutError,
    stt,
    utils,
)
from livekit.agents.types import NOT_GIVEN, NotGivenOr

logger = logging.getLogger("coachw.agent")

DEFAULT_URL = "wss://dashscope.aliyuncs.com/api-ws/v1/realtime"
DEFAULT_MODEL = "qwen3-asr-flash-realtime"
SAMPLE_RATE = 16000
SILENCE_MS = 500
LANGUAGE = "zh"


@dataclass(frozen=True, slots=True)
class ASROptions:
    api_key: str
    model: str = DEFAULT_MODEL
    url: str = DEFAULT_URL
    language: str = LANGUAGE
    silence_ms: int = SILENCE_MS


def session_update(opts: ASROptions) -> str:
    return json.dumps(
        {
            "type": "session.update",
            "event_id": uuid.uuid4().hex,
            "session": {
                "modalities": ["text"],
                "input_audio_format": "pcm",
                "sample_rate": SAMPLE_RATE,
                "input_audio_transcription": {"language": opts.language},
                "turn_detection": {"type": "server_vad", "silence_duration_ms": opts.silence_ms},
            },
        }
    )


def audio_append(pcm: bytes) -> str:
    return json.dumps(
        {
            "type": "input_audio_buffer.append",
            "event_id": uuid.uuid4().hex,
            "audio": base64.b64encode(pcm).decode("ascii"),
        }
    )


class TranscriptEvents:
    """Turns DashScope's server events into LiveKit speech events."""

    def __init__(self, language: str) -> None:
        self.language = language
        self.speaking = False

    def _data(self, text: str) -> list[stt.SpeechData]:
        return [stt.SpeechData(language=self.language, text=text)]

    def _start(self) -> list[stt.SpeechEvent]:
        if self.speaking:
            return []
        self.speaking = True
        return [stt.SpeechEvent(type=stt.SpeechEventType.START_OF_SPEECH)]

    def on_message(self, raw: str) -> list[stt.SpeechEvent]:
        """Raises APIStatusError for a server error."""
        msg = json.loads(raw)
        kind = msg.get("type")
        if kind == "input_audio_buffer.speech_started":
            return self._start()
        if kind == "conversation.item.input_audio_transcription.text":
            # `text` is settled, `stash` may still change
            text = (msg.get("text") or "") + (msg.get("stash") or "")
            if not text:
                return []
            return self._start() + [
                stt.SpeechEvent(
                    type=stt.SpeechEventType.INTERIM_TRANSCRIPT, alternatives=self._data(text)
                )
            ]
        if kind == "conversation.item.input_audio_transcription.completed":
            text = (msg.get("transcript") or "").strip()
            out = self._start() if text else []
            if text:
                out.append(
                    stt.SpeechEvent(
                        type=stt.SpeechEventType.FINAL_TRANSCRIPT, alternatives=self._data(text)
                    )
                )
            if self.speaking:
                self.speaking = False
                out.append(stt.SpeechEvent(type=stt.SpeechEventType.END_OF_SPEECH))
            return out
        if kind == "error":
            error = msg.get("error") or {}
            raise APIStatusError(f"asr error: {error.get('code')}: {error.get('message')}")
        return []


Connect = Callable[[float], Awaitable[Any]]


class STT(stt.STT):
    def __init__(self, opts: ASROptions, *, connect: Connect | None = None) -> None:
        super().__init__(capabilities=stt.STTCapabilities(streaming=True, interim_results=True))
        self.opts = opts
        self._connect = connect or self._connect_ws

    @property
    def model(self) -> str:
        return self.opts.model

    @property
    def provider(self) -> str:
        return "dashscope"

    async def _connect_ws(self, timeout: float) -> aiohttp.ClientWebSocketResponse:
        return await asyncio.wait_for(
            utils.http_context.http_session().ws_connect(
                f"{self.opts.url}?model={self.opts.model}",
                headers={
                    "Authorization": f"Bearer {self.opts.api_key}",
                    "OpenAI-Beta": "realtime=v1",
                },
            ),
            timeout,
        )

    async def _recognize_impl(
        self,
        buffer: utils.AudioBuffer,
        *,
        language: NotGivenOr[str] = NOT_GIVEN,
        conn_options: APIConnectOptions,
    ) -> stt.SpeechEvent:
        raise NotImplementedError("streaming only")

    def stream(
        self,
        *,
        language: NotGivenOr[str] = NOT_GIVEN,
        conn_options: APIConnectOptions = DEFAULT_API_CONNECT_OPTIONS,
    ) -> SpeechStream:
        return SpeechStream(stt=self, conn_options=conn_options)


class SpeechStream(stt.SpeechStream):
    def __init__(self, *, stt: STT, conn_options: APIConnectOptions) -> None:
        super().__init__(stt=stt, conn_options=conn_options, sample_rate=SAMPLE_RATE)
        self._stt: STT = stt

    async def _run(self) -> None:
        opts = self._stt.opts
        events = TranscriptEvents(opts.language)
        # LiveKit retries only its own retryable errors; anything else ends listening for good
        try:
            ws = await self._stt._connect(self._conn_options.timeout)
        except TimeoutError as e:
            raise APITimeoutError("asr connect timed out") from e
        except aiohttp.ClientError as e:
            raise APIConnectionError(f"asr connect failed: {type(e).__name__}") from e

        async def send() -> None:
            await ws.send_str(session_update(opts))
            # 100 ms chunks, as DashScope's examples send them
            chunks = utils.audio.AudioByteStream(
                sample_rate=SAMPLE_RATE, num_channels=1, samples_per_channel=SAMPLE_RATE // 10
            )
            async for data in self._input_ch:
                frames: list[rtc.AudioFrame] = (
                    chunks.flush()
                    if isinstance(data, self._FlushSentinel)
                    else chunks.write(data.data.tobytes())
                )
                for frame in frames:
                    await ws.send_str(audio_append(frame.data.tobytes()))

        async def receive() -> None:
            while True:
                msg = await ws.receive()
                if msg.type != aiohttp.WSMsgType.TEXT:
                    raise APIConnectionError(f"asr connection closed ({msg.type.name})")
                for event in events.on_message(msg.data):
                    self._event_ch.send_nowait(event)

        sending = asyncio.create_task(send())
        receiving = asyncio.create_task(receive())
        try:
            # the input ending ends the stream; the server never ends it on its own
            done, _ = await asyncio.wait((sending, receiving), return_when=asyncio.FIRST_COMPLETED)
            for task in done:
                task.result()
        except aiohttp.ClientError as e:  # the socket broke mid-stream
            raise APIConnectionError(f"asr connection lost: {type(e).__name__}") from e
        finally:
            await utils.aio.gracefully_cancel(sending, receiving)
            await ws.close()
