"""Route B (COCH-33): the 4-live protocol frames, the omni comparison, the async advisor and
the runner-facing catalog. No network: the WebSocket task is stubbed and events are recorded."""

import asyncio
import json
import uuid
from datetime import UTC, date

import pytest
import synth
from livekit.agents import AgentSession, llm
from livekit.plugins import aliyun
from runners import add_user

from coachw.agent.advisor import DRIFT_COOLDOWN_S, AsyncCoachAdvisor, parse_advice
from coachw.agent.coach import CoachAgent
from coachw.agent.loop import STATUS_NOTE_EVERY_S, CoachLoop
from coachw.agent.runner_context import RunnerContext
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
    set_delegate,
    status_in_instructions,
    uses_advisor,
    uses_v2_core,
)
from coachw.providers.magpie import AdvisorBrain, AdvisorSettings, advisor_brain
from coachw.providers.qwen_live import (
    DELEGATION_FALLBACK,
    DELEGATION_REQUESTED,
    DELEGATION_RESULT,
    LIVE_MODEL,
    OMNI_MODEL,
    LiveDuplexModel,
)
from coachw.runner.memories import MemoryStore

DASH = {"DASHSCOPE_API_KEY": "dk"}
BOTH = DASH | {"MAGPIE_API_KEY": "mk"}


# -- 4-live protocol ------------------------------------------------------------------------------


@pytest.fixture
def sent(monkeypatch):
    """Every client event the session queues, with the WebSocket task stubbed out."""
    events: list[dict] = []

    async def no_socket(self):
        return None

    monkeypatch.setattr(aliyun.realtime.RealtimeSession, "_main_task", no_socket)
    monkeypatch.setattr(
        aliyun.realtime.RealtimeSession, "send_event", lambda self, event: events.append(event)
    )
    return events


def live_session():
    model = get_realtime_model(LIVE_DUPLEX, DASH)
    assert isinstance(model, LiveDuplexModel)
    return model, model.session()


def instructions_sent(events):
    return [e["session"]["instructions"] for e in events if e["type"] == "session.update"]


def test_session_update_turns_on_duplex_and_client_delegation(sent):
    async def main():
        model, session = live_session()
        assert model.model == LIVE_MODEL
        await session.update_instructions("你是教练")
        update = session._create_session_update_event()
        s = update["session"]
        assert s["turn_detection"] == {"type": "duplex"}
        assert s["input_audio_format"] == "pcm" and s["output_audio_format"] == "pcm"
        assert s["delegation"]["type"] == "client"
        assert s["instructions"] == "你是教练"
        uuid.UUID(update["event_id"])
        assert session._create_chat_ctx_events() == []  # nothing replayed on reconnect

    asyncio.run(main())


def test_every_event_has_a_unique_event_id_and_no_item_is_ever_created(sent):
    async def main():
        _, session = live_session()
        await session.update_instructions("你是教练")
        session.send_event({"type": "conversation.item.create", "item": {}})
        ctx = llm.ChatContext.empty()
        ctx.add_message(role="user", content="我心率多少")
        ctx.add_message(role="system", content="【运动状态】心率 150")
        await session.update_chat_ctx(ctx)
        future = session.generate_reply(instructions="【教练提示】完成第 1 公里")
        future.cancel()
        assert sent and all(e["type"] != "conversation.item.create" for e in sent)
        ids = [e["event_id"] for e in sent]
        assert len(ids) == len(set(ids)) and all(ids)
        await session.aclose()

    asyncio.run(main())


def test_a_cue_rides_in_the_instructions_and_is_dropped_after_it_is_said(sent):
    async def main():
        _, session = live_session()
        await session.update_instructions("你是教练")
        session.generate_reply(instructions="【教练提示】完成第 1 公里").cancel()
        assert "现在主动对跑者说：【教练提示】完成第 1 公里" in instructions_sent(sent)[-1]
        session._handle_response_done({"type": "response.done", "response": {}})
        assert instructions_sent(sent)[-1] == "你是教练"

    asyncio.run(main())


def test_barge_in_drops_the_cue(sent):
    async def main():
        _, session = live_session()
        await session.update_instructions("你是教练")
        session.generate_reply(instructions="【教练提示】上坡了").cancel()
        session._handle_server_event({"type": "input_audio_buffer.speech_started"})
        assert instructions_sent(sent)[-1] == "你是教练"

    asyncio.run(main())


def test_tool_results_go_into_the_instructions(sent):
    async def main():
        _, session = live_session()
        await session.update_instructions("你是教练")
        ctx = llm.ChatContext.empty()
        ctx.items.append(
            llm.FunctionCallOutput(
                call_id="c1", name="get_metrics", output='{"hr": 150}', is_error=False
            )
        )
        await session.update_chat_ctx(ctx)
        assert '【工具结果】\nget_metrics：{"hr": 150}' in instructions_sent(sent)[-1]
        sent.clear()
        await session.update_chat_ctx(ctx)  # the same output again: nothing new to say
        assert sent == []

    asyncio.run(main())


def test_a_delegated_question_is_answered_by_the_advisor(sent):
    async def main():
        model, session = live_session()
        asked: list[str] = []

        async def advisor(question: str) -> str:
            asked.append(question)
            return "这周量够了，今天放松跑"

        model.delegate = advisor
        session._handle_server_event(
            {"type": DELEGATION_REQUESTED, "delegation_id": "d1", "query": "今天该跑多快"}
        )
        await asyncio.gather(*session._delegations)
        result = [e for e in sent if e["type"] == DELEGATION_RESULT]
        assert asked == ["今天该跑多快"]
        assert result[0]["delegation_id"] == "d1"
        assert result[0]["result"] == "这周量够了，今天放松跑"

    asyncio.run(main())


def test_a_failing_or_missing_advisor_still_answers_the_delegation(sent):
    async def main():
        model, session = live_session()

        async def broken(question: str) -> str:
            raise RuntimeError("magpie down")

        for delegate in (None, broken):
            model.delegate = delegate
            session._handle_server_event(
                {"type": DELEGATION_REQUESTED, "delegation_id": "d", "query": "q"}
            )
            await asyncio.gather(*session._delegations)
        results = [e["result"] for e in sent if e["type"] == DELEGATION_RESULT]
        assert results == [DELEGATION_FALLBACK, DELEGATION_FALLBACK]

    asyncio.run(main())


def test_a_reconnect_or_close_cancels_pending_delegations(sent):
    async def main():
        model, session = live_session()
        model.delegate = lambda q: asyncio.sleep(60, result="late")
        session._handle_server_event(
            {"type": DELEGATION_REQUESTED, "delegation_id": "d1", "query": "q"}
        )
        (task,) = session._delegations
        session._create_session_update_event()  # a new socket
        await asyncio.sleep(0)
        assert task.cancelled() and not session._delegations
        assert not [e for e in sent if e["type"] == DELEGATION_RESULT]

    asyncio.run(main())


def test_usage_on_an_unlisted_model_is_counted_without_a_price(sent):
    async def main():
        _, session = live_session()
        usage = {"input_tokens_details": {"audio_tokens": 7}, "output_tokens_details": {}}
        assert session._record_response_usage_cost(response_id="r", usage=usage) == (0, 7, 0, 0)

    asyncio.run(main())


def test_set_delegate_reaches_only_the_duplex_model(sent):
    async def main():
        async def advisor(question: str) -> str:
            return ""

        live = create_agent_session(LIVE_DUPLEX, DASH)
        set_delegate(live, advisor)
        assert live.llm.delegate is advisor
        set_delegate(create_agent_session(LIVE_OMNI, DASH), advisor)  # no-op, no error

    asyncio.run(main())


# -- omni comparison ------------------------------------------------------------------------------


def test_omni_runs_on_the_aliyun_plugin_with_server_vad():
    async def main():
        model = get_realtime_model(LIVE_OMNI, DASH | {"QWEN_OMNI_VAD_SILENCE_MS": "900"})
        assert model.model == OMNI_MODEL
        assert model._opts.turn_detection == {"type": "server_vad", "silence_duration_ms": 900}
        assert isinstance(create_agent_session(LIVE_OMNI, DASH), AgentSession)

    asyncio.run(main())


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


def test_route_a_stays_the_default():
    assert default_provider(BOTH) == SOL and default_provider(DASH) == FAST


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
        advisor.on_event(event("split:2"))  # busy: skipped, no queue of stale thoughts
        assert loop.time() - started < 0.05 and said == []
        await settle(advisor)
        assert said == ["慢点"]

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
