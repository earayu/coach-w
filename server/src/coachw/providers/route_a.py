"""Route A: the v2 coach as a streaming pipeline (COCH-28).

DashScope `qwen3-asr-flash-realtime` (ears) -> a strong text brain with native tool calling ->
DashScope `qwen-audio-4-tts` over a kept-open duplex WebSocket (voice), with local Silero VAD for
barge-in and turn ends.

Two brains, picked by the provider:
- `v2_pipeline_sol` (deep coach, the maintainer's default): Magpie `codex/gpt-6.2-sol` with low
  reasoning effort (TTFT ~1.2 s from the Hong Kong host). When Magpie has no key, or one turn
  times out / fails (5xx, 429, network), that turn is answered by the fast brain instead, so the
  coach never goes quiet mid-run (`llm.FallbackAdapter`, which also retries Magpie in the
  background and switches back once it answers).
- `v2_pipeline_fast` (fast coach): DashScope `qwen4-35b-a3b` with thinking off (TTFT 403 ms,
  first sentence 458 ms from the Hong Kong host).

Every key comes from the server's environment; the phone never sees one.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from dataclasses import dataclass, replace

from livekit.agents import AgentSession, llm
from livekit.plugins import openai, silero

from coachw.providers import dashscope_asr, dashscope_tts

logger = logging.getLogger("coachw.agent")

DEFAULT_MAGPIE_BASE_URL = "https://magpie.apemind.ai/v1"
DEFAULT_SOL_MODEL = "codex/gpt-6.2-sol"
DEFAULT_SOL_REASONING = "low"
DEFAULT_DASHSCOPE_LLM_URL = "https://dashscope.aliyuncs.com/compatible-mode/v1"
DEFAULT_FAST_MODEL = "qwen4-35b-a3b"
# A deep-brain turn that has not answered by now is answered by the fast brain.
SOL_TIMEOUT_S = 4.0
VAD_SILENCE_MS = 500


def _get(env: Mapping[str, str], name: str, default: str = "") -> str:
    return env.get(name, "").strip() or default


@dataclass(frozen=True, slots=True)
class RouteASettings:
    dashscope_key: str
    tts: dashscope_tts.TTSOptions
    asr: dashscope_asr.ASROptions
    dashscope_llm_url: str = DEFAULT_DASHSCOPE_LLM_URL
    fast_model: str = DEFAULT_FAST_MODEL
    magpie_key: str = ""
    magpie_url: str = DEFAULT_MAGPIE_BASE_URL
    sol_model: str = DEFAULT_SOL_MODEL
    sol_reasoning: str = DEFAULT_SOL_REASONING
    sol_timeout_s: float = SOL_TIMEOUT_S
    vad_silence_ms: int = VAD_SILENCE_MS

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> RouteASettings:
        key = _get(env, "DASHSCOPE_API_KEY")
        if not key:
            raise ValueError("DASHSCOPE_API_KEY is required")
        return cls(
            dashscope_key=key,
            dashscope_llm_url=_get(env, "DASHSCOPE_LLM_BASE_URL", DEFAULT_DASHSCOPE_LLM_URL),
            fast_model=_get(env, "COACH_FAST_MODEL", DEFAULT_FAST_MODEL),
            magpie_key=_get(env, "MAGPIE_API_KEY"),
            magpie_url=_get(env, "MAGPIE_BASE_URL", DEFAULT_MAGPIE_BASE_URL),
            sol_model=_get(env, "COACH_SOL_MODEL", DEFAULT_SOL_MODEL),
            sol_reasoning=_get(env, "COACH_SOL_REASONING", DEFAULT_SOL_REASONING),
            sol_timeout_s=float(_get(env, "COACH_SOL_TIMEOUT_S", str(SOL_TIMEOUT_S))),
            tts=dashscope_tts.TTSOptions(
                api_key=key,
                model=_get(env, "COACH_VOICE_MODEL", dashscope_tts.DEFAULT_MODEL),
                voice=_get(env, "COACH_TTS_VOICE", dashscope_tts.DEFAULT_VOICE),
                url=_get(env, "DASHSCOPE_TTS_URL", dashscope_tts.DEFAULT_URL),
            ),
            asr=dashscope_asr.ASROptions(
                api_key=key,
                model=_get(env, "COACH_ASR_MODEL", dashscope_asr.DEFAULT_MODEL),
                url=_get(env, "DASHSCOPE_ASR_URL", dashscope_asr.DEFAULT_URL),
            ),
            vad_silence_ms=int(_get(env, "COACH_VAD_SILENCE_MS", str(VAD_SILENCE_MS))),
        )


def fast_brain(s: RouteASettings) -> llm.LLM:
    return openai.LLM(
        model=s.fast_model,
        api_key=s.dashscope_key,
        base_url=s.dashscope_llm_url,
        extra_body={"enable_thinking": False},
    )


def deep_brain(s: RouteASettings) -> llm.LLM:
    return openai.LLM(
        model=s.sol_model,
        api_key=s.magpie_key,
        base_url=s.magpie_url,
        reasoning_effort=s.sol_reasoning,  # type: ignore[arg-type]
    )


def brain(s: RouteASettings, *, deep: bool) -> llm.LLM:
    """The deep brain backed by the fast one, or the fast one alone."""
    if not deep:
        return fast_brain(s)
    if not s.magpie_key:
        logger.info("MAGPIE_API_KEY not set: the deep coach thinks with the fast brain")
        return fast_brain(s)
    return with_fallback(deep_brain(s), fast_brain(s), timeout_s=s.sol_timeout_s)


def with_fallback(primary: llm.LLM, backup: llm.LLM, *, timeout_s: float) -> llm.LLM:
    # no retry on the primary: a failed turn goes to the backup at once
    return llm.FallbackAdapter([primary, backup], attempt_timeout=timeout_s, max_retry_per_llm=0)


def create_route_a_session(env: Mapping[str, str], *, deep: bool, voice: str = "") -> AgentSession:
    """`voice`: the coach's own TTS voice (COCH-42); "" keeps `COACH_TTS_VOICE` / the default."""
    s = RouteASettings.from_env(env)
    if voice:
        s = replace(s, tts=replace(s.tts, voice=voice))
    return AgentSession(
        vad=silero.VAD.load(min_silence_duration=s.vad_silence_ms / 1000),
        stt=dashscope_asr.STT(s.asr),
        llm=brain(s, deep=deep),
        tts=dashscope_tts.TTS(s.tts),
        turn_handling={
            "turn_detection": "vad",
            "endpointing": {"min_delay": s.vad_silence_ms / 1000},
            "interruption": {"enabled": True, "mode": "vad"},
        },
    )
