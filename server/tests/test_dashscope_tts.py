"""DashScope duplex TTS: the task state machine and the stream on a fake server (COCH-28)."""

import asyncio
import json

import aiohttp
import pytest
from livekit.agents import APIConnectOptions, APITimeoutError

from coachw.providers.dashscope_tts import TTS, DuplexTask, TaskFailed, TTSOptions

OPTS = TTSOptions(api_key="k")
FRAME = b"\x01\x00" * 2400  # 100 ms of 24 kHz mono PCM
NO_RETRY = APIConnectOptions(max_retry=0, timeout=2)


def server(event: str, task_id: str, **header) -> str:
    return json.dumps({"header": {"event": event, "task_id": task_id, **header}, "payload": {}})


# -- the task -------------------------------------------------------------------------------------


def test_a_task_goes_idle_started_finishing_finished():
    task = DuplexTask("t1", OPTS)
    run = json.loads(task.run_task())
    assert run["header"] == {"action": "run-task", "task_id": "t1", "streaming": "duplex"}
    assert run["payload"]["model"] == "qwen-audio-4-tts"
    assert run["payload"]["parameters"]["voice"] == "longanhuan_v4"
    assert run["payload"]["parameters"]["format"] == "pcm"
    assert task.state == "starting"
    with pytest.raises(AssertionError):
        task.continue_task("太早了")  # the server takes text only after task-started
    assert task.on_text(server("task-started", "t1")) == "task-started"
    said = json.loads(task.continue_task("保持住"))
    assert (
        said["header"]["action"] == "continue-task" and said["payload"]["input"]["text"] == "保持住"
    )
    assert json.loads(task.finish_task())["header"]["action"] == "finish-task"
    assert task.state == "finishing"
    assert task.on_text(server("result-generated", "t1")) == "result-generated"
    assert task.on_text(server("task-finished", "t1")) == "task-finished"
    assert task.state == "finished"


def test_a_task_ignores_other_tasks_and_raises_on_failure():
    task = DuplexTask("t1", OPTS)
    task.run_task()
    assert task.on_text(server("task-started", "old-task")) is None
    assert task.state == "starting"
    with pytest.raises(TaskFailed, match="InvalidParameter: bad voice"):
        task.on_text(
            server("task-failed", "t1", error_code="InvalidParameter", error_message="bad voice")
        )
    assert task.state == "failed"


# -- the stream on a fake server ------------------------------------------------------------------


class FakeWS:
    """A DashScope duplex endpoint: one audio frame per sentence, finished on finish-task.
    The server's `hold` keeps the audio back, as a slow server would; actions in its `mute` are
    never answered, as a stuck server would."""

    def __init__(self, server: "Server") -> None:
        self.server = server
        self.sent: list[dict] = []
        self.closed = False
        self.inbox: asyncio.Queue[aiohttp.WSMessage] = asyncio.Queue()

    def _text(self, data: str) -> None:
        self.inbox.put_nowait(aiohttp.WSMessage(aiohttp.WSMsgType.TEXT, data, None))

    async def send_str(self, raw: str) -> None:
        msg = json.loads(raw)
        self.sent.append(msg)
        task_id, action = msg["header"]["task_id"], msg["header"]["action"]
        if action == "run-task":
            if action in self.server.mute:
                pass
            elif self.server.fail:
                self._text(server("task-failed", task_id, error_code="E", error_message="no"))
            else:
                self._text(server("task-started", task_id))
        elif action in self.server.mute:
            pass
        elif action == "continue-task" and not self.server.hold:
            self.inbox.put_nowait(aiohttp.WSMessage(aiohttp.WSMsgType.BINARY, FRAME, None))
        elif action == "finish-task" and not self.server.hold:
            self._text(server("task-finished", task_id))

    async def receive(self) -> aiohttp.WSMessage:
        return await self.inbox.get()

    async def close(self) -> None:
        self.closed = True

    def texts(self) -> list[str]:
        return [m["payload"]["input"]["text"] for m in self.sent if "text" in m["payload"]["input"]]


class Server:
    def __init__(self, *, fail: bool = False, hold: bool = False, mute: frozenset = frozenset()):
        self.fail = fail
        self.hold = hold
        self.mute = mute
        self.sockets: list[FakeWS] = []

    async def connect(self, timeout: float) -> FakeWS:
        ws = FakeWS(self)
        self.sockets.append(ws)
        return ws


async def say(tts: TTS, *tokens: str) -> list[bytes]:
    stream = tts.stream(conn_options=NO_RETRY)
    for token in tokens:
        stream.push_text(token)
    stream.end_input()
    frames = [ev.frame.data.tobytes() async for ev in stream]
    await stream.aclose()
    return frames


def test_a_reply_is_streamed_sentence_by_sentence_and_the_socket_reused():
    async def main():
        srv = Server()
        tts = TTS(OPTS, connect=srv.connect)
        audio = await say(tts, "你现在的配速是五分半，", "心率一百五。", "保持住。")
        assert len(srv.sockets) == 1
        ws = srv.sockets[0]
        assert [m["header"]["action"] for m in ws.sent] == [
            "run-task",
            "continue-task",
            "continue-task",
            "continue-task",
            "finish-task",
        ]
        assert ws.texts() == ["你现在的配速是五分半，", "心率一百五。", "保持住。"]
        assert b"".join(audio) == FRAME * 3
        # the next reply starts on the same warm socket with a new task
        await say(tts, "好的，我们继续慢慢跑吧。")
        assert len(srv.sockets) == 1 and not ws.closed
        ids = {m["header"]["task_id"] for m in ws.sent}
        assert len(ids) == 2
        # 32-character UUIDs, as DashScope's docs ask
        assert all(len(i) == 32 and int(i, 16) >= 0 for i in ids)
        await tts.aclose()

    asyncio.run(main())


def test_nothing_to_say_starts_no_task():
    async def main():
        srv = Server()
        tts = TTS(OPTS, connect=srv.connect)
        assert await say(tts, "  ") == []
        assert srv.sockets == []
        await tts.aclose()

    asyncio.run(main())


def test_barge_in_drops_the_socket_so_old_audio_never_plays():
    async def main():
        srv = Server(hold=True)
        tts = TTS(OPTS, connect=srv.connect)
        stream = tts.stream(conn_options=NO_RETRY)
        stream.push_text("这一公里你跑得很稳，接下来我们")
        for _ in range(50):
            await asyncio.sleep(0.01)
            if srv.sockets and srv.sockets[0].texts():
                break
        cut = srv.sockets[0]
        assert cut.texts() == ["这一公里你跑得很稳，"]
        # the athlete starts talking: LiveKit closes the stream mid-reply
        await stream.aclose()
        await asyncio.sleep(0.05)
        assert cut.closed
        assert cut not in tts.pool._connections
        # its late audio would arrive on that socket; the next reply gets a fresh one
        srv.hold = False
        audio = await say(tts, "好的，你说。")
        assert b"".join(audio) == FRAME
        assert all(ws is not cut for ws in tts.pool._connections)
        assert cut.texts() == ["这一公里你跑得很稳，"]
        await tts.aclose()

    asyncio.run(main())


def test_a_failed_task_is_an_error_and_its_socket_is_dropped():
    async def main():
        srv = Server(fail=True)
        tts = TTS(OPTS, connect=srv.connect)
        errors = []
        tts.on("error", errors.append)
        stream = tts.stream(conn_options=NO_RETRY)
        stream.push_text("今天的目标是轻松跑五公里。")
        stream.end_input()
        with pytest.raises(TaskFailed):
            async for _ in stream:
                pass
        await stream.aclose()
        assert srv.sockets[0].closed and srv.sockets[0] not in tts.pool._connections
        assert errors and errors[0].recoverable is False
        await tts.aclose()

    asyncio.run(main())


QUICK = APIConnectOptions(max_retry=0, timeout=0.2)


@pytest.mark.parametrize(
    "silent",
    [{"run-task"}, {"continue-task", "finish-task"}, {"finish-task"}],
    ids=["no-task-started", "no-audio", "no-task-finished"],
)
def test_a_server_that_goes_quiet_times_out_and_loses_its_socket(silent):
    async def main():
        srv = Server(mute=frozenset(silent))
        tts = TTS(OPTS, connect=srv.connect)
        stream = tts.stream(conn_options=QUICK)
        stream.push_text("今天的目标是轻松跑五公里。")
        stream.end_input()
        loop = asyncio.get_running_loop()
        began = loop.time()
        with pytest.raises(APITimeoutError):
            async for _ in stream:
                pass
        assert loop.time() - began < 2
        await stream.aclose()
        stuck = srv.sockets[0]
        assert stuck.closed and stuck not in tts.pool._connections
        await tts.aclose()

    asyncio.run(main())


def test_waiting_for_the_brains_next_sentence_is_not_a_timeout():
    async def main():
        srv = Server()
        tts = TTS(OPTS, connect=srv.connect)
        stream = tts.stream(conn_options=QUICK)
        stream.push_text("这一公里你跑得很稳，")
        frames = []

        async def listen():
            async for ev in stream:
                frames.append(ev.frame.data.tobytes())

        listening = asyncio.create_task(listen())
        # the brain thinks for longer than the stream's timeout before its next sentence
        await asyncio.sleep(0.6)
        stream.push_text("保持住。")
        stream.end_input()
        await listening
        await stream.aclose()
        assert b"".join(frames) == FRAME * 2
        assert srv.sockets[0] in tts.pool._connections
        await tts.aclose()

    asyncio.run(main())
