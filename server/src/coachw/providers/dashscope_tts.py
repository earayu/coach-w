"""DashScope duplex streaming TTS (`qwen-audio-4-tts`) over a kept-open WebSocket (COCH-28).

One reply is one task on a pooled connection: `run-task`, then `continue-task` per sentence as
the brain writes it (`sentences.py`), `finish-task` when the reply ends; audio arrives as binary
PCM frames until `task-finished`. A connection that finished its task cleanly goes back to the
pool, so the next reply starts on a warm socket.

Barge-in: when the athlete starts talking, LiveKit stops playback, drops the audio it had not
played yet and cancels this stream. The connection is then closed and thrown away, never
reused: binary frames carry no task id, so audio of the cut-off sentence still in flight would
otherwise be played as the start of the next reply.

A server that goes quiet while it owes us something (`task-started`, audio for text we sent,
`task-finished`) fails the task with APITimeoutError after the stream's timeout; waiting for the
brain to write its next sentence is not owed and never times out.

Protocol per the DashScope WebSocket TTS API (`/api-ws/v1/inference/`, duplex streaming);
measured TTFA 334 ms on a warm connection from the Hong Kong host (maintainer, 2026-12-31).
"""

from __future__ import annotations

import asyncio
import json
import logging
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass
from typing import Any

import aiohttp
from livekit.agents import (
    DEFAULT_API_CONNECT_OPTIONS,
    APIConnectionError,
    APIConnectOptions,
    APIStatusError,
    APITimeoutError,
    tts,
    utils,
)

from coachw.providers.sentences import SentenceChunker

logger = logging.getLogger("coachw.agent")

DEFAULT_URL = "wss://dashscope.aliyuncs.com/api-ws/v1/inference/"
DEFAULT_MODEL = "qwen-audio-4-tts"
DEFAULT_VOICE = "longanhuan_v4"
SAMPLE_RATE = 24000
# DashScope ends an idle connection after a while; a fresh one is cheaper than a failed reply.
MAX_SESSION_S = 300.0


@dataclass(frozen=True, slots=True)
class TTSOptions:
    api_key: str
    model: str = DEFAULT_MODEL
    voice: str = DEFAULT_VOICE
    url: str = DEFAULT_URL
    sample_rate: int = SAMPLE_RATE


class TaskFailed(APIStatusError):
    def __init__(self, message: str) -> None:
        super().__init__(f"tts task failed: {message}", retryable=False)


class DuplexTask:
    """One synthesis task on a duplex connection: builds the client's messages and follows the
    server's events. idle -> starting -> started -> finishing -> finished (or failed)."""

    def __init__(self, task_id: str, opts: TTSOptions) -> None:
        self.task_id = task_id
        self.opts = opts
        self.state = "idle"

    def _header(self, action: str) -> dict[str, Any]:
        return {"action": action, "task_id": self.task_id, "streaming": "duplex"}

    def run_task(self) -> str:
        assert self.state == "idle", self.state
        self.state = "starting"
        return json.dumps(
            {
                "header": self._header("run-task"),
                "payload": {
                    "task_group": "audio",
                    "task": "tts",
                    "function": "SpeechSynthesizer",
                    "model": self.opts.model,
                    "parameters": {
                        "text_type": "PlainText",
                        "voice": self.opts.voice,
                        "format": "pcm",
                        "sample_rate": self.opts.sample_rate,
                    },
                    "input": {},
                },
            }
        )

    def continue_task(self, text: str) -> str:
        # the server takes text only once it has started the task
        assert self.state == "started", self.state
        return json.dumps(
            {"header": self._header("continue-task"), "payload": {"input": {"text": text}}},
            ensure_ascii=False,
        )

    def finish_task(self) -> str:
        assert self.state == "started", self.state
        self.state = "finishing"
        return json.dumps({"header": self._header("finish-task"), "payload": {"input": {}}})

    def on_text(self, raw: str) -> str | None:
        """The event a server text message moved this task to, or None when it was not about
        this task. Raises TaskFailed."""
        header = json.loads(raw).get("header") or {}
        if header.get("task_id") != self.task_id:
            return None
        event = header.get("event")
        if event == "task-started":
            self.state = "started"
        elif event == "task-finished":
            self.state = "finished"
        elif event == "task-failed":
            self.state = "failed"
            raise TaskFailed(f"{header.get('error_code')}: {header.get('error_message')}")
        return event


Connect = Callable[[float], Awaitable[Any]]


class TTS(tts.TTS):
    def __init__(self, opts: TTSOptions, *, connect: Connect | None = None) -> None:
        super().__init__(
            capabilities=tts.TTSCapabilities(streaming=True),
            sample_rate=opts.sample_rate,
            num_channels=1,
        )
        self.opts = opts
        self._connect_cb = connect or self._connect_ws
        self.pool = utils.ConnectionPool[Any](
            connect_cb=self._connect_cb,
            close_cb=self._close_ws,
            max_session_duration=MAX_SESSION_S,
            mark_refreshed_on_get=True,
        )

    @property
    def model(self) -> str:
        return self.opts.model

    @property
    def provider(self) -> str:
        return "dashscope"

    async def _connect_ws(self, timeout: float) -> aiohttp.ClientWebSocketResponse:
        return await asyncio.wait_for(
            utils.http_context.http_session().ws_connect(
                self.opts.url, headers={"Authorization": f"bearer {self.opts.api_key}"}
            ),
            timeout,
        )

    @staticmethod
    async def _close_ws(ws: Any) -> None:
        await ws.close()

    def prewarm(self) -> None:
        self.pool.prewarm()

    def synthesize(
        self, text: str, *, conn_options: APIConnectOptions = DEFAULT_API_CONNECT_OPTIONS
    ) -> tts.ChunkedStream:
        # the session only streams; a one-off line goes through the stream adapter
        raise NotImplementedError("use stream()")

    def stream(
        self, *, conn_options: APIConnectOptions = DEFAULT_API_CONNECT_OPTIONS
    ) -> SynthesizeStream:
        return SynthesizeStream(tts=self, conn_options=conn_options)

    async def aclose(self) -> None:
        await self.pool.aclose()


class SynthesizeStream(tts.SynthesizeStream):
    def __init__(self, *, tts: TTS, conn_options: APIConnectOptions) -> None:
        super().__init__(tts=tts, conn_options=conn_options)
        self._tts: TTS = tts

    async def _sentences(self) -> AsyncIterator[str]:
        chunker = SentenceChunker()
        async for token in self._input_ch:
            pieces = (
                chunker.flush() if isinstance(token, self._FlushSentinel) else chunker.push(token)
            )
            for piece in pieces:
                yield piece
        for piece in chunker.flush():
            yield piece

    async def _run(self, emitter: tts.AudioEmitter) -> None:
        opts = self._tts.opts
        request_id = utils.shortuuid()
        emitter.initialize(
            request_id=request_id,
            sample_rate=opts.sample_rate,
            num_channels=1,
            mime_type="audio/pcm",
            stream=True,
        )
        sentences = self._sentences()
        first = await anext(sentences, None)
        if first is None:
            return  # nothing to say: no task, the connection stays untouched

        task = DuplexTask(uuid.uuid4().hex, opts)
        started = asyncio.Event()
        loop = asyncio.get_running_loop()
        stall_s = self._conn_options.timeout
        # since when the server owes us a reply (None: nothing owed, e.g. the brain is thinking)
        owed_since: float | None = None

        async def say(ws: Any, msg: str) -> None:
            nonlocal owed_since
            await ws.send_str(msg)
            if owed_since is None:
                owed_since = loop.time()

        async def send(ws: Any) -> None:
            await started.wait()
            await say(ws, task.continue_task(first))
            async for text in sentences:
                await say(ws, task.continue_task(text))
            await say(ws, task.finish_task())

        async def receive(ws: Any) -> None:
            nonlocal owed_since
            while True:
                msg = await ws.receive()
                # any word from the server pays what is owed, except while it still owes the
                # start or the end of the task
                owed_since = loop.time() if task.state in ("starting", "finishing") else None
                if msg.type == aiohttp.WSMsgType.BINARY:
                    emitter.push(msg.data)
                elif msg.type == aiohttp.WSMsgType.TEXT:
                    event = task.on_text(msg.data)
                    if event == "task-started":
                        started.set()
                    elif event == "task-finished":
                        return
                else:
                    raise APIConnectionError(f"tts connection closed ({msg.type.name})")

        async def watchdog() -> None:
            while True:
                await asyncio.sleep(min(stall_s / 4, 0.5))
                if owed_since is not None and loop.time() - owed_since > stall_s:
                    raise APITimeoutError(f"tts server silent for {stall_s:.1f}s in {task.state}")

        # a failed or cancelled task leaves the connection mid-task: the pool drops it
        async with self._tts.pool.connection(timeout=self._conn_options.timeout) as ws:
            try:
                await ws.send_str(task.run_task())
                owed_since = loop.time()  # task-started
                emitter.start_segment(segment_id=request_id)
                sending = asyncio.create_task(send(ws))
                receiving = asyncio.create_task(receive(ws))
                watching = asyncio.create_task(watchdog())
                running = {sending, receiving, watching}
                try:
                    # done when the server finished the task; the first error ends it early
                    while not receiving.done():
                        done, running = await asyncio.wait(
                            running, return_when=asyncio.FIRST_COMPLETED
                        )
                        for t in done:
                            t.result()
                finally:
                    await utils.aio.gracefully_cancel(sending, receiving, watching)
                emitter.end_segment()
            except BaseException:
                # stop the server synthesizing a reply nobody will hear, and have a warm
                # connection ready for the next one
                logger.info("tts task %s dropped in state %s", task.task_id, task.state)
                self._tts.pool.remove(ws)
                asyncio.ensure_future(ws.close())
                self._tts.prewarm()
                raise
