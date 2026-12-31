"""The v2 coach core (COCH-28): what was cut stays cut, and the live context goes in cleanly."""

import asyncio
import re
from pathlib import Path

from livekit.agents import llm
from synth import Clock, Runner

from coachw.agent.coach import INSTRUCTIONS, CoachAgent, instructions
from coachw.coach.brain import CoachBrain
from coachw.profiles.base import Athlete

SRC = Path(__file__).resolve().parents[1] / "src" / "coachw"


def sources() -> dict[str, str]:
    return {str(p.relative_to(SRC)): p.read_text(encoding="utf-8") for p in SRC.rglob("*.py")}


# -- static contract ------------------------------------------------------------------------------


def test_the_prompt_wall_is_a_short_persona():
    assert len(INSTRUCTIONS) <= 400
    # the product rule survives the cut (AGENTS.md constraint 2)
    assert "禁止估计" in INSTRUCTIONS
    # none of the old wall's sections
    for heading in ("数字规则（最重要）", "系统消息：", "用常识看数据：", "运动开始前："):
        assert heading not in INSTRUCTIONS


def test_timed_small_talk_is_gone():
    for path, text in sources().items():
        for word in ("_companion", "companion_topics", "companion_spoken", "check_in"):
            assert word not in text, (path, word)


def test_the_cue_writer_is_gone():
    assert not (SRC / "agent" / "cue_writer.py").exists()
    assert not (SRC / "providers" / "writer.py").exists()
    for path, text in sources().items():
        assert not re.search(r"CueWriter|TextWriter|cue_writer|writer_models", text), path


def test_qwen_workarounds_live_with_the_qwen_provider():
    for path, text in sources().items():
        if path.startswith("providers/"):
            continue
        assert "TurnGuard" not in text and "pending_user_audio" not in text, path
    assert not (SRC / "agent" / "turns.py").exists()


# -- the live context -----------------------------------------------------------------------------


def running_brain() -> CoachBrain:
    clock = Clock()
    brain = CoachBrain(Athlete(athlete_id="a"), clock=clock)
    Runner(brain.on_frame, clock).run(30, hr=147)
    return brain


def turn(agent: CoachAgent) -> llm.ChatContext:
    ctx = llm.ChatContext()
    ctx.add_message(role="assistant", content="今天想怎么跑？")
    asyncio.run(
        agent.on_user_turn_completed(ctx, llm.ChatMessage(role="user", content=["心率多少"]))
    )
    return ctx


def test_v2_puts_the_live_status_before_the_athletes_words_as_system():
    agent = CoachAgent(running_brain())
    ctx = turn(agent)
    status = ctx.items[-1]
    assert status.role == "system" and status.text_content.startswith("【运动状态")
    assert "心率 147" in status.text_content
    # only this reply's copy: the conversation itself never fills up with readings
    assert all(item.role != "system" for item in agent.chat_ctx.items)


def test_legacy_keeps_the_status_out_of_the_turn():
    agent = CoachAgent(running_brain(), legacy=True)
    assert len(turn(agent).items) == 1
    assert "【运动状态】开头的消息是手表数据" in agent.instructions
    assert "【运动状态】" not in CoachAgent(running_brain()).instructions


def test_the_profile_card_goes_into_the_instructions():
    card = "【跑者画像】共3次跑步。近7天1次5.0公里。"
    agent = CoachAgent(running_brain(), card=card)
    assert agent.instructions.startswith(INSTRUCTIONS) and card in agent.instructions
    assert instructions() == INSTRUCTIONS
