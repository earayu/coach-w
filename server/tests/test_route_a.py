"""Route A: settings, which brain thinks, and the deep -> fast fallback (COCH-28)."""

import asyncio

import pytest
from livekit.agents import (
    APIConnectionError,
    APIConnectOptions,
    APIStatusError,
    APITimeoutError,
    llm,
)
from livekit.plugins import openai

from coachw.providers import (
    FAST,
    PROVIDER_SPECS,
    SOL,
    create_agent_session,
    default_provider,
    provider_catalog,
    route_a_default,
    uses_v2_core,
)
from coachw.providers.dashscope_asr import STT
from coachw.providers.dashscope_tts import TTS
from coachw.providers.route_a import RouteASettings, brain, with_fallback

DASH = {"DASHSCOPE_API_KEY": "d-key"}
BOTH = DASH | {"MAGPIE_API_KEY": "m-key"}


# -- settings -------------------------------------------------------------------------------------


def test_settings_defaults_and_overrides():
    s = RouteASettings.from_env(DASH)
    assert s.fast_model == "qwen4-35b-a3b" and s.sol_model == "codex/gpt-6.2-sol"
    assert s.magpie_url == "https://magpie.apemind.ai/v1" and s.magpie_key == ""
    assert s.sol_reasoning == "low" and s.vad_silence_ms == 500
    assert s.tts.model == "qwen-audio-4-tts" and s.tts.voice == "longanhuan_v4"
    assert s.tts.api_key == s.asr.api_key == "d-key"
    assert s.asr.model == "qwen3-asr-flash-realtime"
    custom = RouteASettings.from_env(
        BOTH
        | {
            "MAGPIE_BASE_URL": "https://magpie.example/v1",
            "COACH_VOICE_MODEL": "qwen-audio-4-tts-pro",
            "COACH_TTS_VOICE": "longxiaochun_v4",
            "COACH_SOL_TIMEOUT_S": "2.5",
            "COACH_VAD_SILENCE_MS": "400",
        }
    )
    assert custom.magpie_url == "https://magpie.example/v1" and custom.magpie_key == "m-key"
    assert custom.tts.model == "qwen-audio-4-tts-pro" and custom.tts.voice == "longxiaochun_v4"
    assert custom.sol_timeout_s == 2.5 and custom.vad_silence_ms == 400


def test_settings_need_the_dashscope_key():
    with pytest.raises(ValueError, match="DASHSCOPE_API_KEY"):
        RouteASettings.from_env({"MAGPIE_API_KEY": "m-key"})


# -- which brain ----------------------------------------------------------------------------------


def test_the_fast_coach_thinks_with_qwen4_without_thinking():
    fast = brain(RouteASettings.from_env(BOTH), deep=False)
    assert isinstance(fast, openai.LLM) and fast.model == "qwen4-35b-a3b"
    assert fast._opts.extra_body == {"enable_thinking": False}
    assert "dashscope" in str(fast._client.base_url)


def test_the_deep_coach_is_sol_backed_by_the_fast_brain():
    deep = brain(RouteASettings.from_env(BOTH), deep=True)
    assert isinstance(deep, llm.FallbackAdapter)
    sol, fast = deep._llm_instances
    assert sol.model == "codex/gpt-6.2-sol" and sol._opts.reasoning_effort == "low"
    assert str(sol._client.base_url) == "https://magpie.apemind.ai/v1/"
    assert fast.model == "qwen4-35b-a3b"


def test_the_deep_coach_without_magpie_thinks_fast():
    deep = brain(RouteASettings.from_env(DASH), deep=True)
    assert isinstance(deep, openai.LLM) and deep.model == "qwen4-35b-a3b"


def test_both_coaches_build_a_full_pipeline_session():
    async def build(name: str):
        # as in the worker: the session is made inside the job's event loop
        return create_agent_session(name, BOTH)

    for name in (SOL, FAST):
        session = asyncio.run(build(name))
        assert isinstance(session.stt, STT) and isinstance(session.tts, TTS)
    assert isinstance(asyncio.run(build(SOL)).llm, llm.FallbackAdapter)


# -- the fallback, with fake brains ---------------------------------------------------------------


class FakeStream(llm.LLMStream):
    async def _run(self) -> None:
        await self._llm.behave(self)


class FakeLLM(llm.LLM):
    def __init__(self, name: str, behave) -> None:
        super().__init__()
        self.name = name
        self.behave_fn = behave
        self.calls = 0
        self.attempts: list[tuple[float, int]] = []

    @property
    def model(self) -> str:
        return self.name

    async def behave(self, stream: FakeStream) -> None:
        self.calls += 1
        opts = stream._conn_options
        self.attempts.append((opts.timeout, opts.max_retry))
        await self.behave_fn(stream)

    def chat(self, *, chat_ctx, tools=None, conn_options=None, **_kw) -> FakeStream:
        return FakeStream(
            self, chat_ctx=chat_ctx, tools=tools or [], conn_options=conn_options or NO_RETRY
        )


NO_RETRY = APIConnectOptions(max_retry=0, timeout=1)


def says(text: str):
    async def behave(stream: FakeStream) -> None:
        stream._event_ch.send_nowait(
            llm.ChatChunk(id="c", delta=llm.ChoiceDelta(role="assistant", content=text))
        )

    return behave


def fails(error: Exception):
    async def behave(stream: FakeStream) -> None:
        raise error

    return behave


async def hangs(stream: FakeStream) -> None:
    # as the OpenAI plugin does: the request times out after conn_options.timeout
    try:
        await asyncio.wait_for(asyncio.sleep(10), stream._conn_options.timeout)
    except TimeoutError:
        raise APITimeoutError() from None


async def reply(brain_llm: llm.LLM) -> str:
    ctx = llm.ChatContext()
    ctx.add_message(role="user", content="我现在心率多少")
    parts = []
    async with brain_llm.chat(chat_ctx=ctx, conn_options=NO_RETRY) as stream:
        async for chunk in stream:
            if chunk.delta and chunk.delta.content:
                parts.append(chunk.delta.content)
    return "".join(parts)


@pytest.mark.parametrize(
    "sol_fails",
    [
        fails(APIStatusError("overloaded", status_code=503)),
        fails(APIStatusError("rate limited", status_code=429)),
        fails(APIConnectionError("network")),
        hangs,
    ],
    ids=["5xx", "429", "network", "timeout"],
)
def test_a_failed_sol_turn_is_answered_by_the_fast_brain(sol_fails):
    async def main():
        sol = FakeLLM("sol", sol_fails)
        fast = FakeLLM("fast", says("心率一百四十八，挺稳的。"))
        adapter = with_fallback(sol, fast, timeout_s=0.2)
        assert await reply(adapter) == "心率一百四十八，挺稳的。"
        assert fast.calls == 1
        # every sol attempt (the turn's, and the background probe) gets the short timeout and
        # no retries of its own: a failed turn goes to the fast brain at once
        assert sol.attempts and set(sol.attempts) == {(0.2, 0)}
        # sol is skipped while it is down, and probed in the background (one probe at a time)
        await adapter._status[0].recovering_task
        sol.behave_fn = says("深度的回答。")
        assert await reply(adapter) == "心率一百四十八，挺稳的。"
        for _ in range(50):
            if adapter._status[0].available:
                break
            await asyncio.sleep(0.02)
        # it answered the probe: the next turn is sol's again
        assert await reply(adapter) == "深度的回答。"
        assert fast.calls == 2
        await adapter.aclose()

    asyncio.run(main())


def test_a_healthy_sol_answers_alone():
    async def main():
        sol = FakeLLM("sol", says("心率一百四十八。"))
        fast = FakeLLM("fast", says("不该是我"))
        adapter = with_fallback(sol, fast, timeout_s=0.5)
        assert await reply(adapter) == "心率一百四十八。"
        assert fast.calls == 0
        await adapter.aclose()

    asyncio.run(main())


# -- the catalog ----------------------------------------------------------------------------------


def test_route_a_is_the_default_engine_deep_when_magpie_has_a_key():
    # the runner's default is the warm coach (COCH-42); among the engines Route A comes first
    assert default_provider(BOTH) == default_provider(DASH) == "warm"
    assert route_a_default(BOTH) == SOL and route_a_default(DASH) == FAST
    assert default_provider(DASH | {"COACHW_PROVIDER": "qwen"}) == "qwen"

    def engines(env: dict[str, str]) -> list[str]:
        return [p.id for p in provider_catalog(env) if p.experimental]

    assert engines(BOTH)[:3] == [SOL, FAST, "qwen"]
    assert engines(DASH)[:3] == [FAST, SOL, "qwen"]


def test_runners_see_product_names_not_models_or_keys():
    for status in provider_catalog(BOTH):
        shown = f"{status.label}{status.detail}"
        for word in ("qwen", "gpt", "sol", "magpie", "claude", "gemini", "openai", "API_KEY"):
            assert word not in shown.lower(), (status.id, word)
        assert status.missing_env == "" and status.as_json()["label"] == status.label
    labels = {p.id: p.label for p in provider_catalog(BOTH)}
    assert labels[SOL] == "深度教练" and labels[FAST] == "极速教练"


def test_only_pipelines_get_the_v2_core():
    assert uses_v2_core(SOL) and uses_v2_core(FAST)
    assert not uses_v2_core("qwen") and not uses_v2_core("bogus")
    assert {s.kind for s in PROVIDER_SPECS if s.id in (SOL, FAST)} == {"pipeline"}
