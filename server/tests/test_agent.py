import asyncio
import json
import uuid
from pathlib import Path
from types import SimpleNamespace

import pytest

from coachw.agent.coach import (
    INSTRUCTIONS,
    SESSION_CAP_FAREWELL,
    SESSION_LENGTH_FAREWELL,
    CoachAgent,
    cap_farewell,
    instructions,
)
from coachw.agent.feedback import FeedbackCatcher
from coachw.agent.memory import AthleteMemory
from coachw.agent.voice_start import VoiceStart
from coachw.agent.worker import (
    AthleteInbox,
    TurnLog,
    answer_heartbeat,
    ask_phone_for_places,
    ask_phone_to_start,
    end_when_cap_reached,
    handle_athlete_words,
    read_session_meta,
)
from coachw.coach.brain import CoachBrain
from coachw.coach.format import format_pace
from coachw.coach.metrics_state import STALE_AFTER_S, MetricsState
from coachw.profiles.base import Athlete
from coachw.profiles.running import RUNNING
from coachw.protocol import METRICS_TOPIC, MetricsFrame
from coachw.session import SessionMeta

FIXTURES = Path(__file__).resolve().parents[2] / "protocol" / "fixtures"
FULL = json.loads((FIXTURES / "metrics_frame_v1_full.json").read_text())


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def frame(**patch) -> MetricsFrame:
    return MetricsFrame.from_dict(FULL | patch)


def test_no_frame_yet():
    snap = MetricsState().snapshot()
    assert snap["available"] is False


def test_snapshot_reports_frame_without_coordinates():
    clock = Clock()
    store = MetricsState(clock=clock)
    store.update(frame())
    clock.now += 1.5
    snap = store.snapshot()
    assert snap["available"] is True
    assert snap["hr_bpm"] == 152
    assert snap["distance_m"] == 2034.1
    assert snap["age_s"] == 1.5
    assert snap["pace_per_km"] == "5'12\""
    assert "lat" not in snap and "lon" not in snap


def test_missing_metrics_are_omitted_not_zero():
    store = MetricsState()
    store.update(MetricsFrame.from_json((FIXTURES / "metrics_frame_v1_minimal.json").read_text()))
    snap = store.snapshot()
    assert "hr_bpm" not in snap and "pace_per_km" not in snap


def test_stale_frame_is_not_current():
    clock = Clock()
    store = MetricsState(clock=clock)
    store.update(frame())
    clock.now += STALE_AFTER_S + 1
    snap = store.snapshot()
    assert snap["available"] is False
    assert "hr_bpm" not in snap


def test_late_frames_never_overwrite_newer():
    store = MetricsState()
    assert store.update(frame(seq=10, ts=2000, hr_bpm=150))
    assert not store.update(frame(seq=9, ts=1000, hr_bpm=99))
    assert not store.update(frame(seq=10, ts=2000, hr_bpm=99))
    assert store.update(frame(seq=11, ts=3000, hr_bpm=151))
    assert store.latest.hr_bpm == 151


@pytest.mark.parametrize(
    ("speed", "pace"), [(1000 / 330, "5'30\""), (2.778, "6'00\""), (0.1, None), (0.0, None)]
)
def test_format_pace(speed, pace):
    assert format_pace(speed) == pace


def packet(data: bytes, topic: str = METRICS_TOPIC, identity: str = "athlete"):
    return SimpleNamespace(data=data, topic=topic, participant=SimpleNamespace(identity=identity))


def brain() -> CoachBrain:
    return CoachBrain(Athlete(athlete_id=str(uuid.uuid4())))


def listener(b: CoachBrain):
    inbox = AthleteInbox()
    inbox.attach(b, "athlete")
    return inbox.on_data


def test_listener_takes_metrics_only_from_the_athlete():
    b = brain()
    on_data = listener(b)
    raw = json.dumps(FULL).encode()
    on_data(packet(raw, topic="other"))
    on_data(packet(raw, identity="someone-else"))
    assert b.state.latest is None
    on_data(packet(raw))
    assert b.state.latest.seq == 128
    assert b.profile.name == "running"


def test_listener_drops_bad_frames():
    b = brain()
    on_data = listener(b)
    on_data(packet(b"not json"))
    on_data(packet(json.dumps(FULL | {"v": 2}).encode()))
    on_data(packet(b"[]"))
    assert b.state.latest is None


def test_session_meta_from_participant():
    athlete = str(uuid.uuid4())
    meta = SessionMeta(athlete, 900)
    assert read_session_meta(SimpleNamespace(metadata=meta.to_json())) == meta


def test_session_meta_fallback(monkeypatch):
    monkeypatch.setenv("COACHW_SESSION_MAX_MINUTES", "5")
    assert read_session_meta(SimpleNamespace(metadata="")).max_session_s == 300


def test_tool_result_is_plain_json():
    store = MetricsState()
    store.update(frame())
    data = json.loads(json.dumps(store.snapshot()))
    assert data["state"] == "running"
    assert data["hr_bpm"] == 152


def test_cap_says_goodbye_then_closes_the_room():
    calls = []

    class Handle:
        async def wait_for_playout(self):
            calls.append("playout")

    class Session:
        def generate_reply(self, **kwargs):
            calls.append("farewell")
            return Handle()

    class Ctx:
        async def delete_room(self):
            calls.append("delete_room")

        def shutdown(self, reason):
            calls.append("shutdown")

    asyncio.run(end_when_cap_reached(Ctx(), Session(), 0))
    assert calls == ["farewell", "playout", "delete_room", "shutdown"]


def test_farewell_only_blames_the_day_when_the_day_cut_the_session_short():
    assert cap_farewell(3600, 3600) == SESSION_LENGTH_FAREWELL
    assert cap_farewell(900, 3600) == SESSION_CAP_FAREWELL
    assert "用完" in SESSION_CAP_FAREWELL and "自动回来" in SESSION_LENGTH_FAREWELL


def guidance() -> str:
    """Everything the model is told: the persona and every tool's description (COCH-28)."""
    agent = CoachAgent(CoachBrain(Athlete(athlete_id="a")))
    return INSTRUCTIONS + "\n".join(f"{t.info.name}: {t.info.description}" for t in agent.tools)


def test_prompt_forbids_guessing_numbers():
    assert "禁止估计" in INSTRUCTIONS
    assert "get_metrics" in guidance()


def test_prompt_covers_the_feedback_from_the_coch_19_run():
    # asked "which model are you" three times, the coach gave the same sentence three times
    assert "不要复读" in INSTRUCTIONS and "绝不一字不差" in INSTRUCTIONS
    # asked to talk about how the run felt, it read every metric out instead
    assert "运动后复盘" in guidance() and "不要把数据一项项念一遍" in guidance()
    assert "具体" in INSTRUCTIONS and "动态拉伸" in RUNNING.prompt


def test_feedback_is_noted_only_when_it_can_be_kept():
    assert "ok 为 false" in guidance() and "note_feedback" in guidance()
    brain = CoachBrain(Athlete(athlete_id="a"))
    assert json.loads(asyncio.run(CoachAgent(brain).note_feedback(None, "加个按钮"))) == {
        "ok": False
    }


def test_turn_log_counts_without_keeping_words(caplog: pytest.LogCaptureFixture) -> None:
    turns = TurnLog()
    with caplog.at_level("INFO", logger="coachw.agent"):
        turns.on_user_input(SimpleNamespace(transcript="我现在心率多少", is_final=False))
        turns.on_user_input(SimpleNamespace(transcript="我现在心率多少", is_final=True))
        turns.on_item_added(SimpleNamespace(item=SimpleNamespace(role="user")))
        turns.on_item_added(SimpleNamespace(item=SimpleNamespace(role="assistant")))
        turns.on_error(SimpleNamespace(source=object(), error=TimeoutError()))
    assert turns.summary(frames=12) == (
        "session summary: frames=12 user_turns=1 coach_replies=1 errors=1"
    )
    assert "心率" not in caplog.text


def test_a_new_coach_continues_the_conversation_it_is_given():
    text = instructions([("user", "帮我记一下：要能查附近厕所"), ("coach", "记下了")])
    assert "用户：帮我记一下：要能查附近厕所" in text and "教练：记下了" in text
    assert "不要重新自我介绍" in text
    assert "刚才的对话" not in instructions()


def test_the_coach_answers_heartbeats():
    assert answer_heartbeat(SimpleNamespace()) == "pong"


class FakeParticipant:
    def __init__(self, reply=None, error: Exception | None = None) -> None:
        self.reply, self.error, self.calls = reply, error, []

    async def perform_rpc(self, **kwargs):
        self.calls.append(kwargs)
        if self.error:
            raise self.error
        return self.reply


def test_places_come_from_the_athletes_phone():
    phone = FakeParticipant(json.dumps({"available": True, "places": [{"name": "公厕"}]}))
    room = SimpleNamespace(local_participant=phone)
    result = asyncio.run(ask_phone_for_places(room, "athlete-1", "厕所"))
    assert result["places"] == [{"name": "公厕"}]
    [call] = phone.calls
    assert call["destination_identity"] == "athlete-1" and call["method"] == "coach.places"
    assert json.loads(call["payload"]) == {"query": "厕所"}


def test_a_phone_that_cannot_answer_means_no_places():
    room = SimpleNamespace(local_participant=FakeParticipant(error=TimeoutError()))
    assert asyncio.run(ask_phone_for_places(room, "a", ""))["available"] is False
    room = SimpleNamespace(local_participant=FakeParticipant("not json"))
    assert asyncio.run(ask_phone_for_places(room, "a", ""))["available"] is False


def test_the_coach_is_told_to_look_around_instead_of_guessing_places():
    assert "look_around" in guidance() and "不要编地名" in guidance()


def test_start_asks_the_athletes_phone():
    phone = FakeParticipant(json.dumps({"ok": True, "status": "starting"}))
    room = SimpleNamespace(local_participant=phone)
    assert asyncio.run(ask_phone_to_start(room, "athlete-1", "running"))["ok"] is True
    [call] = phone.calls
    assert call["method"] == "coach.start" and json.loads(call["payload"]) == {
        "activity": "running"
    }
    room = SimpleNamespace(local_participant=FakeParticipant(error=TimeoutError()))
    assert asyncio.run(ask_phone_to_start(room, "a", "running"))["ok"] is False


def start_tool_agent(started: list[str]) -> CoachAgent:
    async def start(activity: str) -> dict:
        started.append(activity)
        return {"ok": True}

    return CoachAgent(CoachBrain(Athlete(athlete_id="a")), start=start)


def test_start_workout_tool_starts_only_when_no_workout_runs():
    started: list[str] = []
    agent = start_tool_agent(started)
    for dropped in ("cycling", "walking", "hiking", "other", "swimming"):
        assert json.loads(asyncio.run(agent.start_workout(None, dropped)))["ok"] is False
    ok = json.loads(asyncio.run(agent.start_workout(None, "running")))
    assert ok["ok"] is True and started == ["running"]
    agent.brain.on_frame(MetricsFrame.from_dict(FULL))
    busy = json.loads(asyncio.run(agent.start_workout(None, "running")))
    assert busy == {"ok": False, "reason": "a workout is already running"}
    assert started == ["running"]


def test_the_coach_starts_the_workout_only_when_asked():
    assert "start_workout" in guidance() and "明确要开始" in guidance()
    assert "只陪跑步" in guidance()


def test_handle_athlete_words_runs_voice_start_and_feedback_without_crashing(tmp_path):
    started: list[str] = []
    b = brain()
    memory = AthleteMemory(tmp_path, b.athlete.athlete_id)

    async def start(activity: str) -> dict:
        started.append(activity)
        return {"ok": True}

    agent = CoachAgent(b, start=start, memory=memory)
    tasks: list[object] = []

    async def main():
        handle_athlete_words(
            SimpleNamespace(is_final=True, transcript="开始跑步"),
            brain=b,
            agent=agent,
            memory=memory,
            feedback=FeedbackCatcher(),
            voice_start=VoiceStart(),
            run=lambda coro: tasks.append(asyncio.create_task(coro)),
            now=100.0,
        )
        handle_athlete_words(
            SimpleNamespace(is_final=True, transcript="提一个产品建议：希望配速播报更清楚"),
            brain=b,
            agent=agent,
            memory=memory,
            feedback=FeedbackCatcher(),
            voice_start=VoiceStart(),
            run=lambda coro: tasks.append(asyncio.create_task(coro)),
            now=200.0,
        )
        await asyncio.gather(*tasks)

    asyncio.run(main())
    assert started == ["running"]
    assert list((tmp_path / "feedback").glob("*.jsonl"))
