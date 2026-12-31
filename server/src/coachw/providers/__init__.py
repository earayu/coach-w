"""Voice provider registry: the coaches a runner picks (COCH-42), the engines they run on (the
Route A pipelines, COCH-28, and the Route B full-duplex realtime coach, COCH-33), and the older
realtime models and the OpenRouter pipeline kept for development comparisons.

The single source for both: a coach (`warm`, `strict`, `buddy`, `pacer`) is a persona (who the
coach is and how it talks) on top of an engine id from this same table, with its own voice.
`POST /v1/providers` lists only the coaches unless the server or the request asks for the
experimental entries; `POST /v1/session` still takes every engine id the shipped builds send.

Vendor SDKs and plugins are imported only inside this package (AGENTS.md), so switching models
never touches coach code. Each provider reads its own settings and keys from the server's
environment; the phone only ever sees the product names below, never a key or a model name.
"""

from __future__ import annotations

import os
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any, Literal

if TYPE_CHECKING:
    from livekit.agents import AgentSession, llm

ProviderKind = Literal["realtime", "pipeline"]

SOL = "v2_pipeline_sol"
FAST = "v2_pipeline_fast"
LIVE_DUPLEX = "v2_live_duplex"
LIVE_OMNI = "v2_live_omni"
# Route B: the realtime voice is backed by the server-side advisor (Magpie, COCH-33)
ADVISED = (LIVE_DUPLEX, LIVE_OMNI)

# The coaches a runner picks (COCH-42)
WARM = "warm"
STRICT = "strict"
BUDDY = "buddy"
PACER = "pacer"
DEFAULT_COACH = WARM


@dataclass(frozen=True, slots=True)
class CoachPersona:
    """Who the coach is, in one line, and how it talks, in a line or two. Replaces only the
    first line of the coach prompt; the rules under it stay the same for every coach."""

    identity: str
    style: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class ProviderSpec:
    id: str
    title: str
    """What the runner sees in the app: an experience, not a model (COCH-28)."""
    detail: str
    kind: ProviderKind
    env_keys: tuple[str, ...]
    tagline: str = ""
    engine: str = ""
    """The engine id (another spec in this table) a coach runs on; "" = this spec is an engine."""
    persona: CoachPersona | None = None
    voice: str = ""
    """The coach's voice; "" = the engine's default. `COACH_VOICE_<ID>` overrides it."""
    experimental: bool = False
    """Hidden from `/v1/providers` unless asked for: engines and development comparisons."""

    @property
    def engine_id(self) -> str:
        return self.engine or self.id


@dataclass(frozen=True, slots=True)
class ProviderStatus:
    id: str
    title: str
    detail: str
    kind: ProviderKind
    configured: bool
    # Kept for apps that still decode it; never names a key any more: keys are the server's
    # business, the phone only learns whether a coach is available (COCH-28).
    missing_env: str = ""
    tagline: str = ""
    experimental: bool = False
    is_default: bool = False

    @property
    def label(self) -> str:
        return self.title

    def as_json(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "label": self.title,
            "title": self.title,
            "detail": self.detail,
            "kind": self.kind,
            "configured": self.configured,
            "missing_env": self.missing_env,
            "tagline": self.tagline,
            "is_default": self.is_default,
        }


# What the runner reads in the app names a coach, never a model, vendor or test line
# (tests/test_coach_personas.py keeps it that way).
COACH_SPECS: tuple[ProviderSpec, ...] = (
    ProviderSpec(
        id=WARM,
        title="林教练 · 温和私教",
        detail="沉稳温和、懂鼓励，结合你最近的跑量和心率，给具体又不焦虑的建议",
        tagline="稳稳陪你跑，每一步都算数",
        kind="pipeline",
        env_keys=("DASHSCOPE_API_KEY",),
        engine=SOL,
        persona=CoachPersona(
            identity="你是林教练，跑者耳机里的中文跑步私教，沉稳温和，像认识他很久的老朋友。",
            style=("多鼓励、不制造焦虑；结合他最近的跑量和心率，给具体、温和、能照做的建议。",),
        ),
    ),
    ProviderSpec(
        id=STRICT,
        title="雷教练 · 硬核备赛",
        detail="盯配速、盯心率区间，直给间歇和阈值训练建议，干脆利落",
        tagline="目标就在前面，别松劲",
        kind="pipeline",
        env_keys=("DASHSCOPE_API_KEY",),
        engine=SOL,
        persona=CoachPersona(
            identity="你是雷教练，备赛跑者的硬核教练，说话干脆利落、要求高。",
            style=(
                "盯配速和心率区间，偏离就直说怎么调；建议给到间歇、阈值、节奏跑这一层，少寒暄。",
                "严格但不贬低人；身体不适时安全永远优先。",
            ),
        ),
    ),
    ProviderSpec(
        id=BUDDY,
        title="小满 · 轻松跑友",
        detail="像身边一起夜跑的搭子，随时插话、随时打断，聊着天就把五公里跑完",
        tagline="边跑边聊，不知不觉就到终点",
        kind="realtime",
        env_keys=("DASHSCOPE_API_KEY",),
        engine=LIVE_DUPLEX,
        persona=CoachPersona(
            identity="你是小满，跑者的夜跑搭子，轻松爱聊、像朋友一样陪他跑。",
            style=("语气轻快随意，他插话就顺着聊；聊天归聊天，提醒和数字照样准确。",),
        ),
    ),
    ProviderSpec(
        id=PACER,
        title="阿风 · 极速配速员",
        detail="开口最快、短促利落，专注每公里的节奏和呼吸提醒",
        tagline="稳住节奏，呼吸跟上",
        kind="pipeline",
        env_keys=("DASHSCOPE_API_KEY",),
        engine=FAST,
        persona=CoachPersona(
            identity="你是阿风，跑者身边的配速员，开口快、话最短。",
            style=("一次一句、越短越好；专注每公里的节奏、步频和呼吸，不展开讲道理。",),
        ),
    ),
)

# Engines the coaches run on and development comparisons: hidden from the app's list unless
# asked for, still accepted from the builds that send these ids (COCH-42).
ENGINE_SPECS: tuple[ProviderSpec, ...] = (
    ProviderSpec(
        id=SOL,
        title="深度教练",
        detail="想得更深、建议更具体，像认识你很久的私教（内测）",
        kind="pipeline",
        env_keys=("DASHSCOPE_API_KEY",),
        experimental=True,
    ),
    ProviderSpec(
        id=FAST,
        title="极速教练",
        detail="开口最快，边跑边聊不等待（内测）",
        kind="pipeline",
        env_keys=("DASHSCOPE_API_KEY",),
        experimental=True,
    ),
    ProviderSpec(
        id="qwen",
        title="经典教练",
        detail="上一代实时语音教练，留作对比",
        kind="realtime",
        env_keys=("DASHSCOPE_API_KEY", "QWEN_API_KEY"),
        experimental=True,
    ),
    ProviderSpec(
        id=LIVE_DUPLEX,
        title="实时全双工教练",
        detail="像打电话一样随时插话、随时打断，后台同时帮你做深度分析（内测）",
        kind="realtime",
        env_keys=("DASHSCOPE_API_KEY",),
        experimental=True,
    ),
    ProviderSpec(
        id=LIVE_OMNI,
        title="轻快实时教练",
        detail="轻快的实时陪跑，留作对比（内测）",
        kind="realtime",
        env_keys=("DASHSCOPE_API_KEY",),
        experimental=True,
    ),
    ProviderSpec(
        id="openrouter",
        title="实验线路 A",
        detail="开发对比用",
        kind="pipeline",
        env_keys=("OPENROUTER_API_KEY",),
        experimental=True,
    ),
    ProviderSpec(
        id="openai",
        title="实验线路 B",
        detail="开发对比用",
        kind="realtime",
        env_keys=("OPENAI_API_KEY",),
        experimental=True,
    ),
    ProviderSpec(
        id="gemini",
        title="实验线路 C",
        detail="开发对比用",
        kind="realtime",
        env_keys=("GOOGLE_API_KEY", "GEMINI_API_KEY"),
        experimental=True,
    ),
    ProviderSpec(
        id="xai",
        title="实验线路 D",
        detail="开发对比用",
        kind="realtime",
        env_keys=("XAI_API_KEY",),
        experimental=True,
    ),
)
PROVIDER_SPECS: tuple[ProviderSpec, ...] = COACH_SPECS + ENGINE_SPECS
PROVIDER_BY_ID: dict[str, ProviderSpec] = {spec.id: spec for spec in PROVIDER_SPECS}
COACH_IDS: tuple[str, ...] = tuple(spec.id for spec in COACH_SPECS)


def engine_of(name: str) -> str:
    """The engine a coach or provider id runs on (an engine id is its own engine)."""
    spec = PROVIDER_BY_ID.get(name)
    return spec.engine_id if spec is not None else name


def persona_of(name: str) -> CoachPersona | None:
    spec = PROVIDER_BY_ID.get(name)
    return spec.persona if spec is not None else None


def coach_voice(name: str, env: Mapping[str, str] = os.environ) -> str:
    """The coach's voice: `COACH_VOICE_<ID>` from the server's environment, else the coach's
    own, else "" (the engine's default voice)."""
    spec = PROVIDER_BY_ID.get(name)
    if spec is None or spec.persona is None:
        return ""
    return env.get(f"COACH_VOICE_{spec.id.upper()}", "").strip() or spec.voice


def show_experimental(env: Mapping[str, str] = os.environ) -> bool:
    return env.get("COACHW_SHOW_EXPERIMENTAL_PROVIDERS", "").strip().lower() in (
        "1",
        "true",
        "yes",
        "on",
    )


def magpie_configured(env: Mapping[str, str]) -> bool:
    return bool(env.get("MAGPIE_API_KEY", "").strip())


def route_a_default(env: Mapping[str, str] = os.environ) -> str:
    """The deep coach when its brain (Magpie) has a key, else the fast one."""
    return SOL if magpie_configured(env) else FAST


def uses_v2_core(name: str) -> bool:
    """Pipelines and 4-live get the v2 coach core: proactive lines as `instructions=`, no
    user-turn workarounds. The other realtime models keep the workarounds they needed (status
    and cues as user turns, spec 14.1). Takes a coach id too (its engine decides)."""
    name = engine_of(name)
    spec = PROVIDER_BY_ID.get(name)
    return spec is not None and (spec.kind == "pipeline" or name == LIVE_DUPLEX)


def status_in_instructions(name: str) -> bool:
    """4-live takes no conversation items: the live status rides in the instructions."""
    return engine_of(name) == LIVE_DUPLEX


def uses_advisor(name: str) -> bool:
    return engine_of(name) in ADVISED


def set_delegate(session: AgentSession, delegate: Callable[[str], Awaitable[str]]) -> None:
    """Route the realtime model's delegated questions to `delegate` (4-live only)."""
    from livekit.agents import llm as lk_llm

    from coachw.providers.qwen_live import LiveDuplexModel

    model = session.llm
    if isinstance(model, lk_llm.DuplexRealtimeAdapter) and isinstance(
        model.duplex_model, LiveDuplexModel
    ):
        model.duplex_model.delegate = delegate


def _qwen(env: Mapping[str, str]) -> llm.RealtimeModel:
    from coachw.providers.qwen import create_qwen_realtime

    return create_qwen_realtime(env)


def _openai(env: Mapping[str, str]) -> llm.RealtimeModel:
    from coachw.providers.openai_realtime import create_openai_realtime

    return create_openai_realtime(env)


def _gemini(env: Mapping[str, str]) -> llm.RealtimeModel:
    from coachw.providers.gemini import create_gemini_realtime

    return create_gemini_realtime(env)


def _xai(env: Mapping[str, str]) -> llm.RealtimeModel:
    from coachw.providers.xai_realtime import create_xai_realtime

    return create_xai_realtime(env)


def _live_duplex(env: Mapping[str, str], voice: str = "") -> llm.RealtimeModel:
    from coachw.providers.qwen_live import create_live_duplex

    return create_live_duplex(env, voice=voice)


def _live_omni(env: Mapping[str, str]) -> llm.RealtimeModel:
    from coachw.providers.qwen_live import create_omni_realtime

    return create_omni_realtime(env)


PROVIDERS: dict[str, Callable[[Mapping[str, str]], llm.RealtimeModel]] = {
    LIVE_DUPLEX: _live_duplex,
    LIVE_OMNI: _live_omni,
    "qwen": _qwen,
    "openai": _openai,
    "gemini": _gemini,
    "xai": _xai,
}


def default_provider(env: Mapping[str, str] = os.environ) -> str:
    """`COACHW_PROVIDER` (any coach or engine id), else the warm coach (COCH-42)."""
    return env.get("COACHW_PROVIDER", "").strip() or DEFAULT_COACH


def allowed_providers(env: Mapping[str, str] = os.environ) -> tuple[str, ...]:
    """Coaches and engines this server accepts, coaches first.

    `COACHW_PROVIDERS` (comma-separated) limits the experimental entries to the ones it names;
    the coaches stay unless it names at least one coach, then only the named coaches stay.
    Unset: everything, the Route A default first among the engines."""
    raw = env.get("COACHW_PROVIDERS")
    if raw is None:
        engines = [spec.id for spec in ENGINE_SPECS]
        if route_a_default(env) == FAST:
            engines.remove(FAST)
            engines.insert(0, FAST)
        return COACH_IDS + tuple(engines)
    seen: list[str] = []
    for item in raw.split(","):
        name = item.strip()
        if name in PROVIDER_BY_ID and name not in seen:
            seen.append(name)
    named_coaches = [n for n in seen if n in COACH_IDS]
    coaches = [n for n in COACH_IDS if n in named_coaches] if named_coaches else list(COACH_IDS)
    return tuple(coaches + [n for n in seen if n not in COACH_IDS])


def is_provider_configured(name: str, env: Mapping[str, str] = os.environ) -> bool:
    spec = PROVIDER_BY_ID.get(name)
    if spec is None:
        return False
    return any(env.get(k, "").strip() for k in spec.env_keys)


def provider_catalog(env: Mapping[str, str] = os.environ) -> tuple[ProviderStatus, ...]:
    """Every coach and engine allowed on this server and whether each can run (never keys or
    values), experimental entries included and marked."""
    default = default_provider(env)
    result: list[ProviderStatus] = []
    for name in allowed_providers(env):
        spec = PROVIDER_BY_ID[name]
        result.append(
            ProviderStatus(
                id=spec.id,
                title=spec.title,
                detail=spec.detail,
                kind=spec.kind,
                configured=is_provider_configured(name, env),
                tagline=spec.tagline,
                experimental=spec.experimental,
                is_default=spec.id == default,
            )
        )
    return tuple(result)


def listed_providers(
    catalog: tuple[ProviderStatus, ...], default: str, *, experimental: bool
) -> tuple[str, tuple[ProviderStatus, ...]]:
    """What `/v1/providers` shows: the coaches, plus the experimental entries when asked for.
    The default it reports is always one of the shown entries."""
    shown = tuple(p for p in catalog if experimental or not p.experimental)
    ids = [p.id for p in shown]
    if default not in ids:
        default = next((p.id for p in shown if p.configured), ids[0] if ids else default)
    return default, tuple(replace(p, is_default=p.id == default) for p in shown)


def get_realtime_model(name: str, env: Mapping[str, str] = os.environ) -> llm.RealtimeModel:
    try:
        factory = PROVIDERS[name]
    except KeyError:
        raise ValueError(
            f"unknown realtime provider {name!r}; available: {sorted(PROVIDERS)}"
        ) from None
    return factory(env)


def create_agent_session(
    name: str, env: Mapping[str, str] = os.environ, *, voice: str = ""
) -> AgentSession:
    """Create a LiveKit `AgentSession` for any supported voice provider (realtime or pipeline).

    A coach id runs on its engine with its own voice; `voice` overrides it ("" = the coach's
    voice, else the engine's default)."""
    if (spec := PROVIDER_BY_ID.get(name)) is not None and spec.persona is not None:
        voice = voice or coach_voice(name, env)
        name = spec.engine_id
    if name in (SOL, FAST):
        from coachw.providers.route_a import create_route_a_session

        return create_route_a_session(env, deep=name == SOL, voice=voice)
    if name == "openrouter":
        from coachw.providers.openrouter import create_openrouter_session

        return create_openrouter_session(env)
    if name == LIVE_DUPLEX:
        from livekit.agents import AgentSession

        return AgentSession(llm=_live_duplex(env, voice))
    if name in PROVIDERS:
        from livekit.agents import AgentSession

        return AgentSession(llm=get_realtime_model(name, env))
    raise ValueError(f"unknown voice provider {name!r}; available: {sorted(PROVIDER_BY_ID)}")


def attach_workarounds(name: str, session: AgentSession) -> None:
    """Session-level workarounds only an old model needs (COCH-22: Qwen 3.1 answered noise and
    said its own placeholders). The Route A pipelines get none."""
    if engine_of(name) == "qwen":
        from coachw.providers.qwen_turns import TurnGuard

        TurnGuard(session).attach()
