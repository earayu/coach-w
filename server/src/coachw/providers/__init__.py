"""Voice provider registry: the Route A coach pipelines (COCH-28), the Route B full-duplex
realtime coaches (COCH-33), the older realtime models and the OpenRouter pipeline.

Vendor SDKs and plugins are imported only inside this package (AGENTS.md), so switching models
never touches coach code. Each provider reads its own settings and keys from the server's
environment; the phone only ever sees the product names below, never a key or a model name.
"""

from __future__ import annotations

import os
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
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


@dataclass(frozen=True, slots=True)
class ProviderSpec:
    id: str
    title: str
    """What the runner sees in the app: an experience, not a model (COCH-28)."""
    detail: str
    kind: ProviderKind
    env_keys: tuple[str, ...]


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
        }


PROVIDER_SPECS: tuple[ProviderSpec, ...] = (
    ProviderSpec(
        id=SOL,
        title="深度教练",
        detail="想得更深、建议更具体，像认识你很久的私教（内测）",
        kind="pipeline",
        env_keys=("DASHSCOPE_API_KEY",),
    ),
    ProviderSpec(
        id=FAST,
        title="极速教练",
        detail="开口最快，边跑边聊不等待（内测）",
        kind="pipeline",
        env_keys=("DASHSCOPE_API_KEY",),
    ),
    ProviderSpec(
        id="qwen",
        title="经典教练",
        detail="上一代实时语音教练，留作对比",
        kind="realtime",
        env_keys=("DASHSCOPE_API_KEY", "QWEN_API_KEY"),
    ),
    ProviderSpec(
        id=LIVE_DUPLEX,
        title="实时全双工教练",
        detail="像打电话一样随时插话、随时打断，后台同时帮你做深度分析（内测）",
        kind="realtime",
        env_keys=("DASHSCOPE_API_KEY",),
    ),
    ProviderSpec(
        id=LIVE_OMNI,
        title="轻快实时教练",
        detail="轻快的实时陪跑，留作对比（内测）",
        kind="realtime",
        env_keys=("DASHSCOPE_API_KEY",),
    ),
    ProviderSpec(
        id="openrouter",
        title="实验线路 A",
        detail="开发对比用",
        kind="pipeline",
        env_keys=("OPENROUTER_API_KEY",),
    ),
    ProviderSpec(
        id="openai",
        title="实验线路 B",
        detail="开发对比用",
        kind="realtime",
        env_keys=("OPENAI_API_KEY",),
    ),
    ProviderSpec(
        id="gemini",
        title="实验线路 C",
        detail="开发对比用",
        kind="realtime",
        env_keys=("GOOGLE_API_KEY", "GEMINI_API_KEY"),
    ),
    ProviderSpec(
        id="xai",
        title="实验线路 D",
        detail="开发对比用",
        kind="realtime",
        env_keys=("XAI_API_KEY",),
    ),
)
PROVIDER_BY_ID: dict[str, ProviderSpec] = {spec.id: spec for spec in PROVIDER_SPECS}


def magpie_configured(env: Mapping[str, str]) -> bool:
    return bool(env.get("MAGPIE_API_KEY", "").strip())


def route_a_default(env: Mapping[str, str] = os.environ) -> str:
    """The deep coach when its brain (Magpie) has a key, else the fast one."""
    return SOL if magpie_configured(env) else FAST


def uses_v2_core(name: str) -> bool:
    """Pipelines and 4-live get the v2 coach core: proactive lines as `instructions=`, no
    user-turn workarounds. The other realtime models keep the workarounds they needed (status
    and cues as user turns, spec 14.1)."""
    spec = PROVIDER_BY_ID.get(name)
    return spec is not None and (spec.kind == "pipeline" or name == LIVE_DUPLEX)


def status_in_instructions(name: str) -> bool:
    """4-live takes no conversation items: the live status rides in the instructions."""
    return name == LIVE_DUPLEX


def uses_advisor(name: str) -> bool:
    return name in ADVISED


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


def _live_duplex(env: Mapping[str, str]) -> llm.RealtimeModel:
    from coachw.providers.qwen_live import create_live_duplex

    return create_live_duplex(env)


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
    return env.get("COACHW_PROVIDER", "").strip() or route_a_default(env)


def allowed_providers(env: Mapping[str, str] = os.environ) -> tuple[str, ...]:
    """Providers this server exposes (`COACHW_PROVIDERS`, comma-separated; default all, the
    Route A default first)."""
    raw = env.get("COACHW_PROVIDERS")
    if raw is None:
        ids = [spec.id for spec in PROVIDER_SPECS]
        if route_a_default(env) == FAST:
            ids.remove(FAST)
            ids.insert(0, FAST)
        return tuple(ids)
    seen: list[str] = []
    for item in raw.split(","):
        name = item.strip()
        if name in PROVIDER_BY_ID and name not in seen:
            seen.append(name)
    return tuple(seen)


def is_provider_configured(name: str, env: Mapping[str, str] = os.environ) -> bool:
    spec = PROVIDER_BY_ID.get(name)
    if spec is None:
        return False
    return any(env.get(k, "").strip() for k in spec.env_keys)


def provider_catalog(env: Mapping[str, str] = os.environ) -> tuple[ProviderStatus, ...]:
    """All providers allowed on this server and whether each can run (never keys or values)."""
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
            )
        )
    return tuple(result)


def get_realtime_model(name: str, env: Mapping[str, str] = os.environ) -> llm.RealtimeModel:
    try:
        factory = PROVIDERS[name]
    except KeyError:
        raise ValueError(
            f"unknown realtime provider {name!r}; available: {sorted(PROVIDERS)}"
        ) from None
    return factory(env)


def create_agent_session(name: str, env: Mapping[str, str] = os.environ) -> AgentSession:
    """Create a LiveKit `AgentSession` for any supported voice provider (realtime or pipeline)."""
    if name in (SOL, FAST):
        from coachw.providers.route_a import create_route_a_session

        return create_route_a_session(env, deep=name == SOL)
    if name == "openrouter":
        from coachw.providers.openrouter import create_openrouter_session

        return create_openrouter_session(env)
    if name in PROVIDERS:
        from livekit.agents import AgentSession

        return AgentSession(llm=get_realtime_model(name, env))
    raise ValueError(f"unknown voice provider {name!r}; available: {sorted(PROVIDER_BY_ID)}")


def attach_workarounds(name: str, session: AgentSession) -> None:
    """Session-level workarounds only an old model needs (COCH-22: Qwen 3.1 answered noise and
    said its own placeholders). The Route A pipelines get none."""
    if name == "qwen":
        from coachw.providers.qwen_turns import TurnGuard

        TurnGuard(session).attach()
