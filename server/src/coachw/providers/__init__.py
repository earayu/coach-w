"""Voice provider registry: the Route A coach pipelines (COCH-28), the older realtime models
and the OpenRouter pipeline.

Vendor SDKs and plugins are imported only inside this package (AGENTS.md), so switching models
never touches coach code. Each provider reads its own settings and keys from the server's
environment; the phone only ever sees the product names below, never a key or a model name.
"""

from __future__ import annotations

import os
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Literal

if TYPE_CHECKING:
    from livekit.agents import AgentSession, llm

ProviderKind = Literal["realtime", "pipeline"]

SOL = "v2_pipeline_sol"
FAST = "v2_pipeline_fast"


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
    """Pipelines get the v2 coach core: live context injected as a system message for each
    turn, proactive lines as `instructions=`. The realtime models keep the workarounds they
    needed (status and cues as user turns, spec 14.1)."""
    spec = PROVIDER_BY_ID.get(name)
    return spec is not None and spec.kind == "pipeline"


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


PROVIDERS: dict[str, Callable[[Mapping[str, str]], llm.RealtimeModel]] = {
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
