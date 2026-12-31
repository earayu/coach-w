"""Route B (COCH-33): the 4-live protocol frames, the omni comparison, the async advisor and
the runner-facing catalog. No network: 4-live talks to a local fake DashScope socket."""

import asyncio
import base64
import json
import uuid
from datetime import UTC, date

import numpy as np
import pytest
import synth
from aiohttp import web
from livekit import rtc
from livekit.agents import AgentSession, llm
from livekit.plugins import aliyun
from runners import add_user

from coachw.agent.advisor import DRIFT_COOLDOWN_S, AsyncCoachAdvisor, parse_advice
from coachw.agent.coach import CoachAgent
from coachw.agent.loop import STATUS_NOTE_EVERY_S, CoachLoop
from coachw.agent.runner_context import RunnerContext
from coachw.agent.worker import SessionResources
from coachw.coach.brain import CoachBrain
from coachw.coach.events import CoachEvent
from coachw.profiles.base import Athlete
from coachw.protocol import CuePriority
from coachw.providers import (
    FAST,
    LIVE_DUPLEX,
    LIVE_OMNI,
    SOL,
    create_agent_session,
    default_provider,
    get_realtime_model,
    provider_catalog,
    qwen_live,
    route_a_default,
    set_delegate,
    status_in_instructions,
    uses_advisor,
    uses_v2_core,
)
from coachw.providers.magpie import AdvisorBrain, AdvisorSettings, advisor_brain
from coachw.providers.qwen import _RealtimeSession as _QwenSession
from coachw.providers.qwen_live import (
    DELEGATION_FALLBACK,
    LIVE_MODEL,
    OMNI_MODEL,
    OMNI_VOICE,
    LiveDuplexModel,
    _UnlistedSession,
    delegation_question,
)
from coachw.runner.memories import MemoryStore

DASH = {"DASHSCOPE_API_KEY": "dk"}
BOTH = DASH | {"MAGPIE_API_KEY": "mk"}


# -- 4-live protocol (frames as measured on the Hong Kong host) ------------------------------------

FORBIDDEN = {"input_audio_buffer.append", "response.create", "conversation.item.create"}


class FakeDashScope:
    """A local stand-in for `wss://.../api-ws/v1/realtime?model=qwen-audio-4-live`: records what
    the client sends and plays the server frames it is given."""

    def __init__(self):
        self.received: list[dict] = []
        self.got = asyncio.Condition()
        self.sockets: list[web.WebSocketResponse] = []
        self.model = None
        self.reject_updates = False
        self.connections = 0

    async def handler(self, request):
        self.model = request.query.get("model")
        self.connections += 1
        ws = web.WebSocketResponse()
        await ws.prepare(request)
        self.sockets.append(ws)
        await ws.send_json({"type": "session.created", "session": {"voice": "yunshu"}})
        async for msg in ws:
            event = json.loads(msg.data)
            async with self.got:
                self.received.append(event)
                self.got.notify_all()
            if event["type"] == "session.update":
                if self.reject_updates:  # a voice the model refuses: 1011 right after the update
                    await ws.close(code=1011)
                    break
                await ws.send_json({"type": "session.updated", "session": event["session"]})
        return ws

    async def play(self, *events):
        for event in events:
            await self.sockets[-1].send_json(event)

    async def wait_for(self, kind, count=1):
        async with self.got:
            await asyncio.wait_for(
                self.got.wait_for(
                    lambda: len([e for e in self.received if e["type"] == kind]) >= count
                ),
                5,
            )
        return [e for e in self.received if e["type"] == kind]


async def start_fake():
    fake = FakeDashScope()
    app = web.Application()
    app.router.add_get("/api-ws/v1/realtime", fake.handler)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = site._server.sockets[0].getsockname()[1]
    env = DASH | {"QWEN_LIVE_BASE_URL": f"ws://127.0.0.1:{port}/api-ws/v1/realtime"}
    return fake, runner, env


def pcm(samples, value=8000):
    return base64.b64encode(np.full(samples, value, dtype=np.int16).tobytes()).decode()


def test_live_duplex_end_to_end_on_the_measured_frames():
    async def main():
        fake, server, env = await start_fake()
        adapter = get_realtime_model(LIVE_DUPLEX, env)
        assert isinstance(adapter, llm.DuplexRealtimeAdapter)
        caps = adapter.capabilities
        assert caps.supports_overlapping_speech and caps.turn_detection
        assert caps.user_transcription and caps.audio_output
        assert caps.mutable_instructions and caps.mutable_tools
        rt = adapter.session()
        heard, generations = [], []
        rt.on("input_audio_transcription_completed", heard.append)
        rt.on("generation_created", generations.append)
        asked = []

        async def advisor(question):
            asked.append(question)
            return "这个月跑了八次，今天放松跑"

        adapter.duplex_model.delegate = advisor
        await rt._update_session(instructions="你是教练", tools=[])
        (update,) = await fake.wait_for("session.update")
        assert fake.model == LIVE_MODEL
        s = update["session"]
        assert s["modalities"] == ["text", "audio"] and s["voice"] == "yunshu"
        assert s["input_audio_format"] == s["output_audio_format"] == "pcm"
        assert s["turn_detection"] == {"type": "duplex"} and s["delegation"]["type"] == "client"
        assert s["instructions"] == "你是教练" and s["tools"] == []
        assert "max_history_turns" not in s

        # up: 48 kHz stereo from the room is sent as 16 kHz mono session.input_audio.append
        stereo = np.zeros(4800 * 2, dtype=np.int16)
        for _ in range(3):
            rt.push_audio(rtc.AudioFrame(stereo.tobytes(), 48000, 2, 4800))
        (chunk, *_) = await fake.wait_for("session.input_audio.append")
        assert len(base64.b64decode(chunk["audio"])) == 1600 * 2  # 100 ms at 16 kHz mono

        # the runner speaks, the coach answers with audio and its transcript
        await fake.play(
            {"type": "session.input_transcript.delta", "delta": "我最近"},
            {"type": "session.input_transcript.delta", "delta": "跑得怎么样"},
            {"type": "session.output_transcript.delta", "delta": "我帮你看看。", "start_ms": 0},
            # the model's own silence first (the gate learns its floor), then speech
            *[
                {
                    "type": "session.output_audio.delta",
                    "delta": pcm(2400, 30 if i < 8 else 8000),
                    "start_ms": i * 100,
                }
                for i in range(18)
            ],
        )
        for _ in range(50):
            if generations and any(h.is_final for h in heard):
                break
            await asyncio.sleep(0.05)
        final = [h for h in heard if h.is_final]
        assert [h.transcript for h in final] == ["我最近跑得怎么样"]
        assert generations, "the coach's audio became a generation for LiveKit to play"

        # delegation: summary first, answered with session.commentary.append + delegation_id
        await fake.play(
            {
                "type": "session.delegation.created",
                "delegation_id": "call_1",
                "summary": "查询用户最近一个月的跑步记录。",
                "arguments": json.dumps({"request": "最近一个月跑步记录"}),
            }
        )
        (answer,) = await fake.wait_for("session.commentary.append")
        assert asked == ["查询用户最近一个月的跑步记录。"]
        assert answer["delegation_id"] == "call_1"
        assert answer["content"] == "这个月跑了八次，今天放松跑"

        # a cue or greeting is a commentary, never response.create
        rt.generate_reply(instructions="【教练提示】完成第 1 公里")
        commentaries = await fake.wait_for("session.commentary.append", 2)
        assert commentaries[-1]["content"] == "【教练提示】完成第 1 公里"
        assert "delegation_id" not in commentaries[-1]

        # instructions change: the whole session again, delegation and voice included
        await rt.update_instructions("你是教练\n【后台策略备忘】压住前三公里")
        updates = await fake.wait_for("session.update", 2)
        assert updates[-1]["session"]["delegation"]["type"] == "client"
        assert updates[-1]["session"]["voice"] == "yunshu"
        assert "max_history_turns" not in updates[-1]["session"]

        ids = [e["event_id"] for e in fake.received]
        assert len(ids) == len(set(ids))
        assert all(len(uuid.UUID(i).hex) == 32 for i in ids)
        assert not {e["type"] for e in fake.received} & FORBIDDEN
        await rt.aclose()
        await server.cleanup()

    asyncio.run(main())


def test_delegation_question_falls_back_to_the_arguments_request():
    assert delegation_question({"arguments": json.dumps({"request": "配速怎么排"})}) == "配速怎么排"
    assert delegation_question({"summary": "", "arguments": "not json"}) == ""


def live_session():
    adapter = get_realtime_model(LIVE_DUPLEX, DASH)
    model = adapter.duplex_model
    assert isinstance(model, LiveDuplexModel)
    session = model.session()
    sent: list[dict] = []
    session.send = lambda event: sent.append(event)  # no socket: record what would go out
    return model, session, sent


def test_a_failing_or_missing_advisor_still_answers_the_delegation():
    async def main():
        model, session, sent = live_session()

        async def broken(question):
            raise RuntimeError("magpie down")

        for delegate in (None, broken):
            model.delegate = delegate
            session.on_server_event(
                {"type": "session.delegation.created", "delegation_id": "d", "summary": "q"}
            )
            await asyncio.gather(*session._delegations)
        assert [e["content"] for e in sent] == [DELEGATION_FALLBACK, DELEGATION_FALLBACK]
        assert all(e["type"] == "session.commentary.append" for e in sent)
        await session.aclose()

    asyncio.run(main())


def test_close_cancels_pending_delegations():
    async def main():
        model, session, sent = live_session()
        model.delegate = lambda q: asyncio.sleep(60, result="late")
        session.on_server_event(
            {"type": "session.delegation.created", "delegation_id": "d1", "summary": "q"}
        )
        (task,) = session._delegations
        await session.aclose()
        assert task.cancelled() and sent == []

    asyncio.run(main())


def test_a_reconnect_cancels_pending_delegations():
    async def main():
        fake, server, env = await start_fake()
        adapter = get_realtime_model(LIVE_DUPLEX, env)
        rt = adapter.session()
        reconnected = []
        rt.on("session_reconnected", reconnected.append)
        adapter.duplex_model.delegate = lambda q: asyncio.sleep(60, result="late")
        await rt._update_session(instructions="你是教练", tools=[])
        await fake.wait_for("session.update")
        await fake.play(
            {"type": "session.delegation.created", "delegation_id": "d1", "summary": "q"}
        )
        duplex = rt.duplex_session
        for _ in range(50):
            if duplex._delegations:
                break
            await asyncio.sleep(0.02)
        (task,) = duplex._delegations
        await fake.sockets[-1].close()  # the server drops the socket
        await fake.wait_for("session.update", 2)  # a new socket, configured again in full
        assert task.cancelled() and reconnected
        assert not [e for e in fake.received if e["type"] == "session.commentary.append"]
        await rt.aclose()
        await server.cleanup()

    asyncio.run(main())


def test_tool_calls_run_once_and_their_results_go_back_as_session_item_create():
    async def main():
        _, session, sent = live_session()
        calls: list[llm.FunctionCall] = []
        session.on("function_call", calls.append)
        item = {
            "type": "function_call",
            "call_id": "call_9",
            "name": "set_quiet",
            "arguments": '{"quiet": true}',
        }
        wrapped = {
            "type": "session.event",
            "event": {"type": "response.output_item.done", "item": item},
        }
        session.on_server_event(wrapped)
        session.on_server_event({"type": "response.output_item.done", "item": item})  # again
        other = {"type": "function_call", "call_id": "call_10", "name": "control_workout"}
        session.on_server_event({"type": "response.output_item.done", "item": other})
        session.on_server_event(
            {"type": "response.output_item.done", "item": {"type": "message", "id": "m"}}
        )
        assert [(c.call_id, c.name, c.arguments) for c in calls] == [
            ("call_9", "set_quiet", '{"quiet": true}'),
            ("call_10", "control_workout", "{}"),
        ]
        await session._append_items(
            [
                llm.FunctionCallOutput(
                    call_id="call_9", name="set_quiet", output='{"ok": true}', is_error=False
                ),
                llm.ChatMessage(role="user", content=["不发"]),
            ]
        )
        assert [(e["type"], e["item"]) for e in sent] == [
            (
                "session.item.create",
                {"type": "function_call_output", "call_id": "call_9", "output": '{"ok": true}'},
            )
        ]
        assert not {e["type"] for e in sent} & FORBIDDEN
        await session.aclose()

    asyncio.run(main())


def test_a_tool_call_reaches_livekit_through_the_adapter():
    async def main():
        fake, server, env = await start_fake()
        adapter = get_realtime_model(LIVE_DUPLEX, env)
        rt = adapter.session()
        generations = []
        rt.on("generation_created", generations.append)
        await rt._update_session(instructions="你是教练", tools=[])
        await fake.wait_for("session.update")
        item = {"type": "function_call", "call_id": "c1", "name": "set_quiet", "arguments": "{}"}
        await fake.play(
            {"type": "session.event", "event": {"type": "response.output_item.done", "item": item}}
        )
        for _ in range(50):
            if generations:
                break
            await asyncio.sleep(0.02)
        (generation,) = generations
        calls = [c async for c in generation.function_stream]
        assert [c.call_id for c in calls] == ["c1"]
        await rt.aclose()
        await server.cleanup()

    asyncio.run(main())


def test_a_greeting_before_the_handshake_is_said_once_the_session_is_confirmed():
    async def main():
        _, session, sent = live_session()
        session._generate_reply(instructions="欢迎回来，接着跑")  # inbox.resumed: before the socket
        session._generate_reply(instructions="欢迎回来，我们接着跑")  # only the latest is kept
        assert sent == []
        session.on_server_event({"type": "session.updated"})
        assert [(e["type"], e["content"]) for e in sent] == [
            ("session.commentary.append", "欢迎回来，我们接着跑")
        ]
        session.on_server_event({"type": "session.updated"})  # said once
        assert len(sent) == 1
        await session.aclose()

    asyncio.run(main())


def test_a_greeting_asked_before_the_socket_reaches_the_server():
    async def main():
        fake, server, env = await start_fake()
        rt = get_realtime_model(LIVE_DUPLEX, env).session()
        asked = rt.generate_reply(instructions="欢迎回来")  # the resumed greeting
        await rt._update_session(instructions="你是教练", tools=[])
        (said,) = await fake.wait_for("session.commentary.append")
        assert said["content"] == "欢迎回来"
        first = [e["type"] for e in fake.received]
        assert first.index("session.update") < first.index("session.commentary.append")
        await rt.aclose()
        assert asked.done()  # failed by the close, not left to LiveKit's 10 s timeout
        await server.cleanup()

    asyncio.run(main())


def test_closing_before_session_updated_counts_against_the_retry_limit(monkeypatch):
    monkeypatch.setattr(qwen_live, "RECONNECT_BACKOFF_S", 0.001)

    async def main():
        fake, server, env = await start_fake()
        fake.reject_updates = True  # every socket: 1011 right after the first update
        rt = get_realtime_model(LIVE_DUPLEX, env).session()
        errors = []
        rt.on("error", errors.append)
        await rt._update_session(instructions="你是教练", tools=[])
        for _ in range(200):
            if errors:
                break
            await asyncio.sleep(0.02)
        assert len(errors) == 1 and not errors[0].recoverable
        assert fake.connections == qwen_live.RECONNECT_ATTEMPTS
        assert rt.duplex_session._main.done()
        await rt.aclose()
        await server.cleanup()

    asyncio.run(main())


def test_a_confirmed_session_resets_the_failure_count():
    async def main():
        _, session, _ = live_session()
        session._failures = 4
        session.on_server_event({"type": "session.updated"})
        assert session._failures == 0
        await session.aclose()

    asyncio.run(main())


def test_set_delegate_reaches_only_the_duplex_model():
    async def main():
        async def advisor(question):
            return ""

        live = create_agent_session(LIVE_DUPLEX, DASH)
        set_delegate(live, advisor)
        assert live.llm.duplex_model.delegate is advisor
        set_delegate(create_agent_session(LIVE_OMNI, DASH), advisor)  # no-op, no error

    asyncio.run(main())


# -- omni comparison ------------------------------------------------------------------------------


def test_omni_runs_on_the_aliyun_plugin_with_server_vad():
    async def main():
        model = get_realtime_model(LIVE_OMNI, DASH | {"QWEN_OMNI_VAD_SILENCE_MS": "900"})
        assert model.model == OMNI_MODEL and model._opts.voice == OMNI_VOICE == "Tina"
        assert model._opts.turn_detection == {"type": "server_vad", "silence_duration_ms": 900}
        assert isinstance(create_agent_session(LIVE_OMNI, DASH), AgentSession)

    asyncio.run(main())


def test_omni_keeps_untranscribed_audio_turns_like_qwen(monkeypatch):
    # the omni session is the qwen one: a tool-reply sync does not delete the runner's audio turn
    # whose transcript has not arrived yet, even when the plugin's update fails
    assert issubclass(_UnlistedSession, _QwenSession)
    session = object.__new__(_UnlistedSession)
    said = llm.ChatMessage(id="a1", role="assistant", content=["hi"])
    pending = llm.ChatMessage(id="u1", role="user", content=[])
    session._chat_ctx = llm.ChatContext([said, pending])
    synced: list = []

    async def update(self, chat_ctx):
        synced.append([i.id for i in self._chat_ctx.items])  # what the plugin diffs against
        raise RuntimeError("ws closed")

    monkeypatch.setattr(aliyun.realtime.RealtimeSession, "update_chat_ctx", update)
    with pytest.raises(RuntimeError, match="ws closed"):
        asyncio.run(session.update_chat_ctx(llm.ChatContext([said])))
    assert synced == [["a1"]]  # hidden from the diff: the plugin has nothing to delete
    assert session._chat_ctx.get_by_id("u1") is not None


def test_route_b_needs_the_dashscope_key():
    for name in (LIVE_DUPLEX, LIVE_OMNI):
        with pytest.raises(ValueError, match="DASHSCOPE_API_KEY"):
            get_realtime_model(name, {})


# -- catalog --------------------------------------------------------------------------------------


def test_route_b_shows_runner_facing_names_only():
    shown = {p.id: p for p in provider_catalog(BOTH)}
    assert shown[LIVE_DUPLEX].label == "实时全双工教练"
    assert shown[LIVE_OMNI].label == "轻快实时教练"
    for status in (shown[LIVE_DUPLEX], shown[LIVE_OMNI]):
        text = f"{status.label}{status.detail}".lower()
        for word in ("qwen", "audio", "live", "omni", "opus", "claude", "magpie", "4", "3.8"):
            assert word not in text, (status.id, word)
        assert status.configured and status.missing_env == ""
    assert not provider_catalog({})[0].configured


def test_route_a_stays_the_default_engine():
    assert route_a_default(BOTH) == SOL and route_a_default(DASH) == FAST
    assert default_provider(BOTH) == "warm"


def test_route_b_cores():
    assert uses_v2_core(LIVE_DUPLEX) and not uses_v2_core(LIVE_OMNI)
    assert status_in_instructions(LIVE_DUPLEX) and not status_in_instructions(SOL)
    assert uses_advisor(LIVE_DUPLEX) and uses_advisor(LIVE_OMNI) and not uses_advisor(SOL)


# -- advisor --------------------------------------------------------------------------------------


class FakeThink:
    def __init__(self, *replies, delay: float = 0.0):
        self.replies = list(replies)
        self.prompts: list[tuple[str, str]] = []
        self.delay = delay

    async def __call__(self, system, prompt, *, timeout_s=None):
        self.prompts.append((system, prompt))
        if self.delay:
            await asyncio.sleep(self.delay)
        reply = self.replies.pop(0) if self.replies else None
        if isinstance(reply, Exception):
            raise reply
        return reply


class Clock:
    def __init__(self) -> None:
        self.t = 0.0

    def __call__(self) -> float:
        return self.t


def make_advisor(think, **kw):
    memos: list[str] = []
    said: list[str] = []

    async def set_memo(text):
        memos.append(text)

    advisor = AsyncCoachAdvisor(
        think,
        status=lambda: "【运动状态】心率 150",
        set_memo=set_memo,
        speak=said.append,
        card="跑者画像：每周 30 公里",
        **kw,
    )
    return advisor, memos, said


def event(kind, priority=CuePriority.MILESTONE, facts="完成第 1 公里"):
    return CoachEvent(kind, priority, facts, kind, 0.0, 30.0)


async def settle(advisor):
    while advisor._tasks:
        await asyncio.gather(*advisor._tasks)


def test_parse_advice_keeps_only_the_three_outputs():
    a = parse_advice('好的 {"memo": "前三公里压住", "say": "SILENT", "extra": 1}')
    assert a.memo == "前三公里压住" and a.say == ""
    assert parse_advice('{"say": "心率漂了，放慢一点"}').say == "心率漂了，放慢一点"
    assert parse_advice("not json") == parse_advice(None) == parse_advice("[1]")
    m = parse_advice('{"memories": [{"kind": "injury", "content": "左膝"}, {"kind": "mood"}]}')
    assert m.memories == [("injury", "左膝")]


def test_a_split_refreshes_the_memo_and_a_silent_advisor_says_nothing():
    async def main():
        think = FakeThink('{"memo": "第二公里保持", "say": "SILENT"}')
        advisor, memos, said = make_advisor(think)
        advisor.on_event(event("split:1"))
        advisor.on_event(event("split:1"))  # the same split every tick: asked once
        await settle(advisor)
        assert memos == ["【后台策略备忘】第二公里保持"] and said == []
        assert len(think.prompts) == 1
        assert "跑者画像" in think.prompts[0][1] and "心率 150" in think.prompts[0][1]
        await advisor.aclose()

    asyncio.run(main())


def test_a_real_insight_is_offered_once():
    async def main():
        advisor, _, said = make_advisor(FakeThink('{"memo": "", "say": "平路心率漂了，收一点"}'))
        advisor.on_event(event("hr_drift", CuePriority.CORRECTION, "心率持续偏高"))
        await settle(advisor)
        assert said == ["平路心率漂了，收一点"]

    asyncio.run(main())


def test_corrections_are_debounced_and_other_events_ignored():
    async def main():
        clock = Clock()
        think = FakeThink('{"say": "SILENT"}', '{"say": "SILENT"}')
        advisor, _, _ = make_advisor(think, clock=clock)
        advisor.on_event(event("pace_fast", CuePriority.CORRECTION))
        await settle(advisor)
        clock.t = DRIFT_COOLDOWN_S - 1
        advisor.on_event(event("uphill", CuePriority.CORRECTION))
        advisor.on_event(event("start", CuePriority.COMPANION))
        await settle(advisor)
        assert len(think.prompts) == 1
        clock.t = DRIFT_COOLDOWN_S + 1
        advisor.on_event(event("uphill", CuePriority.CORRECTION))
        await settle(advisor)
        assert len(think.prompts) == 2

    asyncio.run(main())


def test_the_advisor_never_blocks_the_caller():
    async def main():
        advisor, _, said = make_advisor(FakeThink('{"say": "慢点"}', delay=0.2))
        loop = asyncio.get_running_loop()
        started = loop.time()
        advisor.on_event(event("split:1"))
        advisor.on_event(event("split:2"))  # busy: kept, asked right after
        assert loop.time() - started < 0.05 and said == []
        await settle(advisor)
        assert said == ["慢点"]
        assert [("分段" in p and "完成第 1 公里" in p) for _, p in advisor.think.prompts] == [
            True,
            True,
        ]

    asyncio.run(main())


def test_magpie_down_or_raising_stays_quiet():
    async def main():
        advisor, memos, said = make_advisor(FakeThink(None, RuntimeError("boom")))
        advisor.on_event(event("split:1"))
        await settle(advisor)
        advisor.on_event(event("split:2"))
        await settle(advisor)
        assert memos == [] and said == [] and not advisor._busy
        assert await advisor.answer("今天怎么跑") == ""

    asyncio.run(main())


def test_splits_while_busy_are_not_dropped_only_the_latest_is_kept():
    async def main():
        gate = asyncio.Event()
        prompts: list[str] = []

        async def think(system, prompt, *, timeout_s=None):
            prompts.append(prompt)
            if len(prompts) == 1:
                await gate.wait()
            return '{"say": "SILENT"}'

        advisor, _, _ = make_advisor(think)
        advisor.on_event(event("split:1", facts="第 1 公里"))
        await asyncio.sleep(0)
        advisor.on_event(event("split:2", facts="第 2 公里"))
        advisor.on_event(event("split:3", facts="第 3 公里"))
        gate.set()
        await settle(advisor)
        assert len(prompts) == 2 and "第 3 公里" in prompts[1] and not advisor._busy

    asyncio.run(main())


def test_a_delegated_answer_is_never_swallowed_by_a_split_that_finished_first():
    async def main():
        question = asyncio.Event()

        async def think(system, prompt, *, timeout_s=None):
            if "跑者问" in prompt:
                await question.wait()
                return '{"memo": "", "say": "今天放松跑"}'
            return '{"memo": "保持", "say": "SILENT"}'

        advisor, memos, _ = make_advisor(think)
        asking = asyncio.create_task(advisor.answer("今天怎么跑"))
        await asyncio.sleep(0)
        advisor.on_event(event("split:1"))  # asked after, answered first
        await settle(advisor)
        question.set()
        assert await asking == "今天放松跑"
        assert memos == ["【后台策略备忘】保持"]

    asyncio.run(main())


def test_a_late_result_does_not_override_a_newer_one():
    async def main():
        slow = asyncio.Event()

        async def think(system, prompt, *, timeout_s=None):
            if "分段" in prompt:
                await slow.wait()
                return '{"memo": "旧判断"}'
            return '{"memo": "新判断", "say": "放松跑"}'

        advisor, memos, said = make_advisor(think)
        advisor.on_event(event("split:1"))
        await asyncio.sleep(0)
        assert await advisor.answer("今天怎么跑") == "放松跑"
        slow.set()
        await settle(advisor)
        assert memos == ["【后台策略备忘】新判断"] and said == []

    asyncio.run(main())


def test_wrap_up_writes_memories_to_postgres(database):
    user = add_user(database)
    runner = RunnerContext(database, user, UTC, lambda tz: date(2026, 12, 31))
    reply = (
        '{"memories": [{"kind": "goal", "content": "三月跑完半马"},'
        ' {"kind": "injury", "content": "左膝有旧伤"}]}'
    )

    async def main():
        advisor, _, _ = make_advisor(FakeThink(reply, reply), remember=runner.remember)
        advisor.conversation.append("跑者：我三月想跑完半马，左膝有旧伤")
        assert await advisor.wrap_up() == 2
        assert await advisor.wrap_up() == 2  # said again: stored once (dedupe)

    asyncio.run(main())
    stored = sorted(m.content for m in MemoryStore(database).active(user))
    assert stored == ["三月跑完半马", "左膝有旧伤"]


def test_session_end_writes_memories_before_the_pool_closes(database):
    user = add_user(database)
    runner = RunnerContext(database, user, UTC, lambda tz: date(2026, 12, 31))
    order: list[str] = []
    closed = {"pool": False}

    async def remember(kind, content):
        assert not closed["pool"], "the pool closed before the wrap-up wrote"
        order.append("remember")
        return await runner.remember(kind, content)

    class Thinker:
        async def aclose(self):
            order.append("thinker")

    async def close_runner():
        order.append("runner")
        closed["pool"] = True  # the shared test pool stays open for the fixture to drop

    reply = '{"memories": [{"kind": "goal", "content": "三月跑完半马"}]}'

    async def main():
        resources = SessionResources(runner)
        resources.runner = type("R", (), {"aclose": staticmethod(close_runner)})()
        resources.advisor, _, _ = make_advisor(FakeThink(reply), remember=remember)
        resources.advisor.conversation.append("跑者：我三月想跑完半马")
        resources.thinker = Thinker()
        await resources.aclose()

    asyncio.run(main())
    assert order == ["remember", "thinker", "runner"]
    assert [m.content for m in MemoryStore(database).active(user)] == ["三月跑完半马"]


def test_session_end_closes_everything_even_when_the_wrap_up_fails():
    order: list[str] = []

    async def remember(kind, content):
        raise RuntimeError("db down")

    class Closer:
        def __init__(self, name):
            self.name = name

        async def aclose(self):
            order.append(self.name)

    async def main():
        resources = SessionResources(Closer("runner"))
        resources.advisor, _, _ = make_advisor(
            FakeThink(RuntimeError("magpie down")), remember=remember
        )
        resources.advisor.conversation.append("跑者：x")
        resources.thinker = Closer("thinker")
        await resources.aclose()
        assert resources.advisor._closed

    asyncio.run(main())
    assert order == ["thinker", "runner"]


def test_magpie_brain_closes_its_http_client():
    closed = []

    class Client:
        async def close(self):
            closed.append(True)

    brain = AdvisorBrain(AdvisorSettings(api_key="mk"), Client())
    asyncio.run(brain.aclose())
    assert closed == [True]


def test_wrap_up_skips_without_a_conversation_or_a_store():
    async def main():
        think = FakeThink('{"memories": []}')
        advisor, _, _ = make_advisor(think)
        assert await advisor.wrap_up() == 0
        written: list = []

        async def remember(kind, content):
            written.append((kind, content))
            raise RuntimeError("db down")

        advisor, _, _ = make_advisor(
            FakeThink('{"memories": [{"kind": "note", "content": "x"}]}'), remember=remember
        )
        advisor.conversation.append("跑者：x")
        assert await advisor.wrap_up() == 0 and written == [("note", "x")]
        await advisor.finish()

    asyncio.run(main())


def test_conversation_lines_are_collected():
    advisor, _, _ = make_advisor(FakeThink())

    class Ev:
        def __init__(self, role, text):
            self.item = llm.ChatMessage(role=role, content=[text])

    advisor.on_item(Ev("user", "左膝有点疼"))
    advisor.on_item(Ev("assistant", "那就慢一点"))
    advisor.on_item(Ev("system", "【运动状态】"))
    # the omni path sends cues and status summaries as user turns: not the runner's words
    advisor.on_item(Ev("user", "【教练提示】完成第 1 公里，配速 5:30"))
    advisor.on_item(Ev("user", "【运动状态】心率 150"))
    advisor.on_item(Ev("assistant", "[ERROR: timeout]"))
    assert list(advisor.conversation) == ["跑者：左膝有点疼", "教练：那就慢一点"]


# -- magpie brain ---------------------------------------------------------------------------------


class FakeCompletions:
    def __init__(self, outcomes):
        self.outcomes = outcomes
        self.models: list[str] = []

    async def create(self, *, model, messages, max_tokens):
        self.models.append(model)
        outcome = self.outcomes[model]
        if isinstance(outcome, Exception):
            raise outcome
        if outcome == "hang":
            await asyncio.sleep(10)

        class Msg:
            content = outcome

        class Choice:
            message = Msg()

        class Reply:
            choices = [Choice()]

        return Reply()


class FakeClient:
    def __init__(self, outcomes):
        self.chat = type("Chat", (), {})()
        self.chat.completions = FakeCompletions(outcomes)


def test_magpie_falls_back_to_sol_then_gives_up():
    s = AdvisorSettings.from_env({"MAGPIE_API_KEY": "mk", "COACH_ADVISOR_TIMEOUT_S": "0.05"})
    assert s is not None and s.models == ("group/auto-claude-opus-5-5", "codex/gpt-6.2-sol")
    opus, sol = s.models

    async def main():
        client = FakeClient({opus: "hang", sol: json.dumps({"say": "SILENT"})})
        assert await AdvisorBrain(s, client).think("sys", "p") == '{"say": "SILENT"}'
        assert client.chat.completions.models == [opus, sol]
        client = FakeClient({opus: RuntimeError("503"), sol: RuntimeError("429")})
        assert await AdvisorBrain(s, client).think("sys", "p") is None

    asyncio.run(main())


def test_no_magpie_key_means_no_advisor():
    assert advisor_brain({}) is None and advisor_brain(BOTH) is not None


# -- coach wiring ---------------------------------------------------------------------------------


def test_notes_ride_in_the_agent_instructions():
    async def main():
        agent = CoachAgent(CoachBrain(Athlete("a")))
        base = agent.instructions
        await agent.set_note("strategy", "【后台策略备忘】压住前三公里")
        assert agent.instructions == base + "\n【后台策略备忘】压住前三公里"
        await agent.set_note("strategy", "")
        assert agent.instructions == base

    asyncio.run(main())


class FakeSession:
    user_state = "listening"
    agent_state = "listening"

    def generate_reply(self, **kwargs):
        return None

    def interrupt(self):
        return None


class NoteAgent:
    def __init__(self):
        self.notes: list[tuple[str, str]] = []

    async def apply_profile(self):
        return None

    async def inject_status(self, text):
        raise AssertionError("4-live takes no conversation items")

    async def set_note(self, key, text):
        self.notes.append((key, text))


def test_the_loop_keeps_the_live_status_in_the_instructions_for_4_live():
    async def main():
        clock = Clock()
        agent = NoteAgent()

        async def publish(cue):
            return None

        loop = CoachLoop(
            CoachBrain(Athlete("a")), agent, FakeSession(), publish, clock, status_note=True
        )
        await loop.step()
        assert agent.notes == []
        clock.t = STATUS_NOTE_EVERY_S
        await loop.step()
        assert agent.notes[0][0] == "status" and "还没开始运动" in agent.notes[0][1]

    asyncio.run(main())


def test_brain_listeners_hear_splits_and_the_insight_is_a_quiet_cue():
    clock = synth.Clock()
    brain = CoachBrain(Athlete("a"), clock=clock)
    heard: list[str] = []
    brain.listeners.append(lambda ev: heard.append(ev.kind))

    def tick():
        brain.tick(user_speaking=False, agent_speaking=False)

    synth.Runner(brain.on_frame, clock, on_tick=tick).run(340, speed=3.0)
    assert any(kind.startswith("split:") for kind in heard)
    brain.offer_insight("心率漂了")
    advisor = [c for c in brain.queue.pending if c.event.kind == "advisor"]
    assert advisor[0].priority is CuePriority.COMPANION
    assert "后台分析：心率漂了" in advisor[0].event.facts
