"""The advisor's text brain (COCH-33): Magpie, OpenAI-compatible, off the voice path.

`group/auto-claude-opus-5-5` first; when it times out or fails, `codex/gpt-6.2-sol`; when both
fail, or Magpie has no key, there is no advice and the realtime coach carries on alone.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Mapping
from dataclasses import dataclass

import openai

logger = logging.getLogger("coachw.agent")

DEFAULT_BASE_URL = "https://magpie.apemind.ai/v1"
DEFAULT_MODELS = ("group/auto-claude-opus-5-5", "codex/gpt-6.2-sol")
TIMEOUT_S = 12.0
MAX_TOKENS = 500


@dataclass(frozen=True, slots=True)
class AdvisorSettings:
    api_key: str
    base_url: str = DEFAULT_BASE_URL
    models: tuple[str, ...] = DEFAULT_MODELS
    timeout_s: float = TIMEOUT_S

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> AdvisorSettings | None:
        key = env.get("MAGPIE_API_KEY", "").strip()
        if not key:
            return None
        raw = env.get("COACH_ADVISOR_MODELS", "").strip()
        models = tuple(m.strip() for m in raw.split(",") if m.strip()) or DEFAULT_MODELS
        return cls(
            api_key=key,
            base_url=env.get("MAGPIE_BASE_URL", "").strip() or DEFAULT_BASE_URL,
            models=models,
            timeout_s=float(env.get("COACH_ADVISOR_TIMEOUT_S", "").strip() or TIMEOUT_S),
        )


class AdvisorBrain:
    def __init__(self, settings: AdvisorSettings, client: openai.AsyncOpenAI | None = None):
        self.settings = settings
        self.client = client or openai.AsyncOpenAI(
            api_key=settings.api_key, base_url=settings.base_url, max_retries=0
        )

    async def think(
        self, system: str, prompt: str, *, timeout_s: float | None = None
    ) -> str | None:
        """The first model's answer that arrives in time, or None. Never raises."""
        for model in self.settings.models:
            try:
                reply = await asyncio.wait_for(
                    self.client.chat.completions.create(
                        model=model,
                        messages=[
                            {"role": "system", "content": system},
                            {"role": "user", "content": prompt},
                        ],
                        max_tokens=MAX_TOKENS,
                    ),
                    timeout_s or self.settings.timeout_s,
                )
                if text := (reply.choices[0].message.content or "").strip():
                    return text
            except Exception as e:  # timeout, 5xx, 429, network: try the next one
                logger.info("advisor model %s failed: %s", model, type(e).__name__)
        return None

    async def aclose(self) -> None:
        await self.client.close()


def advisor_brain(env: Mapping[str, str]) -> AdvisorBrain | None:
    settings = AdvisorSettings.from_env(env)
    return AdvisorBrain(settings) if settings is not None else None
