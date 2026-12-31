"""The coaches a runner picks (COCH-42): what the app may show, how a pick reaches the agent, and
that the shipped builds' engine ids keep working.

Static and fast on purpose: no model, no network, no database."""

import asyncio
import json

import pytest
from fastapi.testclient import TestClient
from test_api import ALICE, ATHLETE, ENV, Clock, Coaches, verify

from coachw.agent.coach import IDENTITY, INSTRUCTIONS, RULES, CoachAgent, instructions
from coachw.agent.worker import resolve_coach
from coachw.api.app import create_app
from coachw.api.config import ApiSettings
from coachw.coach.brain import CoachBrain
from coachw.profiles.base import Athlete
from coachw.providers import (
    BUDDY,
    COACH_SPECS,
    FAST,
    LIVE_DUPLEX,
    PACER,
    SOL,
    STRICT,
    WARM,
    coach_voice,
    create_agent_session,
    engine_of,
    persona_of,
    provider_catalog,
    status_in_instructions,
    uses_advisor,
    uses_v2_core,
)
from coachw.providers.dashscope_tts import DEFAULT_VOICE as TTS_DEFAULT_VOICE
from coachw.providers.qwen_live import LIVE_VOICE
from coachw.session import SessionMeta

COACHES = ["warm", "strict", "buddy", "pacer"]
# Engine ids Build 16/17/18 may have saved and still send
SHIPPED_IDS = ["v2_pipeline_sol", "v2_pipeline_fast", "v2_live_duplex", "v2_live_omni", "qwen"]
# Never in what the runner reads: models, vendors, test lines
FORBIDDEN = (
    "qwen",
    "gpt",
    "claude",
    "opus",
    "sol",
    "magpie",
    "dashscope",
    "openai",
    "gemini",
    "grok",
    "内测",
    "实验",
    "对比",
)
FIELDS = ("id", "label", "title", "detail", "tagline", "kind", "configured", "is_default")
DASH = {"DASHSCOPE_API_KEY": "d-key"}


@pytest.fixture
def client() -> TestClient:
    return TestClient(
        create_app(ApiSettings.from_env(ENV | DASH), clock=Clock(), has_coach=Coaches())
    )


def listed(client: TestClient) -> dict:
    r = client.post("/v1/providers", json={"invite_code": ALICE})
    assert r.status_code == 200
    return r.json()


def session_meta(client: TestClient, provider: str) -> SessionMeta:
    r = client.post(
        "/v1/session",
        json={"invite_code": ALICE, "athlete_id": ATHLETE, "voice_provider": provider},
    )
    assert r.status_code == 200, (provider, r.text)
    return SessionMeta.from_json(verify(r.json()["token"]).metadata)


# -- what the app shows ---------------------------------------------------------------------------


def test_default_list_is_the_four_coaches_with_every_field(client: TestClient):
    body = listed(client)
    assert body["default_provider"] == "warm"
    assert [p["id"] for p in body["providers"]] == COACHES
    for p in body["providers"]:
        assert set(FIELDS) <= set(p), p
        assert p["title"] and p["label"] == p["title"] and p["detail"] and p["tagline"]
        assert p["configured"] is True
    assert [p["id"] for p in body["providers"] if p["is_default"]] == ["warm"]


def test_default_list_names_no_model_vendor_or_test_line(client: TestClient):
    for p in listed(client)["providers"]:
        shown = " ".join(str(p[k]) for k in ("title", "label", "detail", "tagline")).lower()
        for word in FORBIDDEN:
            assert word not in shown, (p["id"], word)


def test_every_coach_spec_is_clean_too():
    # the source table, so a new coach cannot slip a model name past the endpoint test
    for spec in COACH_SPECS:
        shown = f"{spec.title}{spec.detail}{spec.tagline}".lower()
        for word in FORBIDDEN:
            assert word not in shown, (spec.id, word)
        assert not spec.experimental and spec.persona is not None


def test_configured_follows_the_servers_keys():
    env = ENV | {"COACHW_INVITES": ENV["COACHW_INVITES"]}
    c = TestClient(create_app(ApiSettings.from_env(env), clock=Clock(), has_coach=Coaches()))
    body = listed(c)
    assert [p["configured"] for p in body["providers"]] == [False] * 4
    assert body["default_provider"] == "warm"
    assert "API_KEY" not in json.dumps(body)


def test_coaches_run_on_their_engines():
    assert [engine_of(c) for c in COACHES] == [SOL, SOL, LIVE_DUPLEX, FAST]
    assert all(uses_v2_core(c) for c in COACHES)
    assert status_in_instructions(BUDDY) and uses_advisor(BUDDY)
    assert not status_in_instructions(WARM) and not uses_advisor(PACER)
    assert {p.id: p.kind for p in provider_catalog(DASH) if p.id in COACHES} == {
        WARM: "pipeline",
        STRICT: "pipeline",
        BUDDY: "realtime",
        PACER: "pipeline",
    }


# -- a pick reaches the agent ---------------------------------------------------------------------


def test_coach_rides_as_its_engine_plus_coach_id(client: TestClient):
    for coach in COACHES:
        meta = session_meta(client, coach)
        assert (meta.voice_provider, meta.coach_id) == (engine_of(coach), coach)
        assert resolve_coach(meta, {}) == (coach, engine_of(coach))


def test_shipped_engine_ids_still_work_unchanged(client: TestClient):
    for old in SHIPPED_IDS:
        meta = session_meta(client, old)
        assert (meta.voice_provider, meta.coach_id) == (old, "")
        # no persona: the same coach that build talked to before
        assert resolve_coach(meta, {}) == ("", old)


def test_no_pick_is_the_server_default(client: TestClient):
    meta = session_meta(client, "")
    assert (meta.voice_provider, meta.coach_id) == ("", "")
    assert resolve_coach(meta, {}) == (WARM, SOL)
    assert resolve_coach(meta, {"COACHW_PROVIDER": "qwen"}) == ("", "qwen")
    assert resolve_coach(meta, {"COACHW_PROVIDER": "pacer"}) == (PACER, FAST)


def test_old_session_metadata_still_parses():
    raw = json.dumps({"athlete_id": ATHLETE, "max_session_s": 600, "voice_provider": SOL})
    meta = SessionMeta.from_json(raw)
    assert meta.coach_id == "" and resolve_coach(meta, {}) == ("", SOL)


def test_each_coach_gets_its_own_prompt_on_the_same_rules():
    prompts = {c: instructions(persona=persona_of(c)) for c in COACHES}
    assert len(set(prompts.values())) == 4
    for coach, text in prompts.items():
        persona = persona_of(coach)
        assert persona is not None and text.startswith(persona.identity)
        # the shared rules (numbers from live data only, safety) stay word for word
        assert RULES in text and "禁止估计" in text
        assert IDENTITY not in text
        # short persona, never the old wall of rules
        assert len(text) <= 450, (coach, len(text))
    assert "林教练" in prompts[WARM] and "雷教练" in prompts[STRICT]
    assert "小满" in prompts[BUDDY] and "阿风" in prompts[PACER]
    # no coach picked: exactly the prompt the shipped builds had
    assert instructions() == INSTRUCTIONS


def test_agent_carries_the_persona():
    brain = CoachBrain(Athlete(athlete_id="a"))
    assert "雷教练" in CoachAgent(brain, persona=persona_of(STRICT)).instructions
    assert CoachAgent(brain).instructions.startswith(IDENTITY)


# -- voices ---------------------------------------------------------------------------------------


def test_coach_voice_is_configurable_per_coach():
    assert coach_voice(WARM, {}) == ""  # the engine's default voice
    assert coach_voice(STRICT, {"COACH_VOICE_STRICT": " v-strict "}) == "v-strict"
    assert coach_voice(SOL, {"COACH_VOICE_SOL": "x"}) == ""  # engines have no coach voice


def test_coach_voice_reaches_the_tts_and_the_realtime_model():
    env = DASH | {"COACH_VOICE_PACER": "v-pacer", "COACH_VOICE_BUDDY": "v-buddy"}

    async def main():
        assert create_agent_session(PACER, env).tts.opts.voice == "v-pacer"
        assert create_agent_session(WARM, env).tts.opts.voice == TTS_DEFAULT_VOICE
        assert create_agent_session(BUDDY, env).llm.duplex_model.voice == "v-buddy"
        assert create_agent_session(LIVE_DUPLEX, env).llm.duplex_model.voice == LIVE_VOICE

    asyncio.run(main())
