from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass
from zoneinfo import ZoneInfo

from coachw.api.invites import InviteBook
from coachw.api.ratelimit import RateLimitSettings
from coachw.api.running_page import RunningPageSettings
from coachw.auth.apple import DEFAULT_BUNDLE_ID
from coachw.auth.session_tokens import MIN_SECRET_BYTES
from coachw.billing.entitlements import BillingSettings
from coachw.providers import (
    DEFAULT_COACH,
    ProviderStatus,
    default_provider,
    provider_catalog,
    show_experimental,
)


@dataclass(frozen=True, slots=True)
class AuthSettings:
    """Sign in with Apple and our sessions (COCH-39)."""

    jwt_secret: str = ""
    """Signs access tokens. Unset: no sign-in (503) and no Bearer tokens; invites still work."""
    apple_bundle_id: str = DEFAULT_BUNDLE_ID
    """The `aud` an Apple identity token must carry."""
    access_ttl_s: int = 900
    refresh_ttl_s: int = 60 * 86400

    @property
    def enabled(self) -> bool:
        return bool(self.jwt_secret)

    @classmethod
    def from_env(cls, env: Mapping[str, str] = os.environ) -> AuthSettings:
        secret = env.get("JWT_SECRET", "").strip()
        if secret and len(secret.encode()) < MIN_SECRET_BYTES:
            # a weak secret is a mistake to fix, not a reason to sign with it
            raise ValueError(
                f"JWT_SECRET must be at least {MIN_SECRET_BYTES} bytes (openssl rand -hex 32)"
            )
        return cls(
            jwt_secret=secret,
            apple_bundle_id=env.get("APPLE_BUNDLE_ID", "").strip() or DEFAULT_BUNDLE_ID,
            access_ttl_s=int(env.get("COACHW_ACCESS_TOKEN_TTL_S", "900")),
            refresh_ttl_s=int(env.get("COACHW_REFRESH_TOKEN_TTL_DAYS", "60")) * 86400,
        )


@dataclass(frozen=True, slots=True)
class ApiSettings:
    livekit_api_key: str
    livekit_api_secret: str
    # LiveKit server API as seen from the token API, e.g. ws://127.0.0.1:7880
    livekit_url: str
    # URL the phone connects to; in production wss://<domain> behind Caddy
    livekit_public_url: str
    invites: InviteBook
    session_max_s: int
    min_session_s: int
    token_ttl_s: int
    quota_tz: ZoneInfo
    default_provider: str = DEFAULT_COACH
    providers: tuple[ProviderStatus, ...] = ()
    # list the engines and development comparisons in /v1/providers (COCH-42)
    show_experimental: bool = False
    running_page: RunningPageSettings = RunningPageSettings()
    # PostgreSQL for runs and profiles (COCH-25); empty turns those endpoints off (404)
    database_url: str = ""
    auth: AuthSettings = AuthSettings()
    # the agent's transcripts, when this API can see them: account deletion erases them too
    transcript_dir: str = ""
    # free / invite / Pro voice minutes and the StoreKit products (COCH-45)
    billing: BillingSettings = BillingSettings()
    rate_limits: RateLimitSettings = RateLimitSettings()

    @classmethod
    def from_env(cls, env: Mapping[str, str] = os.environ) -> ApiSettings:
        def need(name: str) -> str:
            if not (value := env.get(name, "").strip()):
                raise ValueError(f"{name} is required")
            return value

        invites = InviteBook.parse(env.get("COACHW_INVITES", ""))
        if not len(invites):
            raise ValueError("COACHW_INVITES is empty: nobody could get a token")
        return cls(
            livekit_api_key=need("LIVEKIT_API_KEY"),
            livekit_api_secret=need("LIVEKIT_API_SECRET"),
            livekit_url=need("LIVEKIT_URL"),
            livekit_public_url=env.get("LIVEKIT_PUBLIC_URL") or need("LIVEKIT_URL"),
            invites=invites,
            session_max_s=int(env.get("COACHW_SESSION_MAX_MINUTES", "60")) * 60,
            min_session_s=int(env.get("COACHW_MIN_SESSION_S", "60")),
            token_ttl_s=int(env.get("COACHW_TOKEN_TTL_S", "600")),
            quota_tz=ZoneInfo(env.get("COACHW_QUOTA_TZ", "Asia/Shanghai")),
            default_provider=default_provider(env),
            providers=provider_catalog(env),
            show_experimental=show_experimental(env),
            running_page=RunningPageSettings.from_env(env),
            database_url=env.get("COACHW_DATABASE_URL", "").strip(),
            auth=AuthSettings.from_env(env),
            transcript_dir=env.get("COACHW_TRANSCRIPT_DIR", "").strip(),
            billing=BillingSettings.from_env(env),
            rate_limits=RateLimitSettings.from_env(env),
        )
