"""Token API: invite code or signed-in account -> short-lived LiveKit token for one coach
session (spec 3.1).

Also signs people in with Apple and deletes accounts (`auth.py`, COCH-39); every athlete
endpoint decides who is asking in `deps.py` (Bearer token first, invite code otherwise).

Also keeps runs in PostgreSQL and relays the owner's to running_page (`running_page.py`,
spec 11.1), and serves profiles and dashboards (`profiles.py`, COCH-25).

Voice minutes come from `entitlement.py` (free, invite, Pro via StoreKit 2; COCH-45); settled
usage is saved in PostgreSQL (`voice_usage.py`) so a restart keeps the day's count. The public
write endpoints are rate limited per client address (`ratelimit.py`)."""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated

import psycopg
from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import JSONResponse
from livekit import api
from pydantic import BaseModel

from coachw.api.auth import auth_router
from coachw.api.config import ApiSettings
from coachw.api.deps import Authenticator
from coachw.api.entitlement import Allowances, entitlement_router
from coachw.api.profiles import profiles_router
from coachw.api.quota import MinuteLedger
from coachw.api.ratelimit import RateLimiter
from coachw.api.running_page import Dispatch, running_page_router
from coachw.api.tokens import issue_token, new_room_name
from coachw.api.voice_usage import VoiceUsageStore, VoiceUsageWriter
from coachw.auth.accounts import AccountStore
from coachw.auth.apple import AppleKeys, AppleVerifier
from coachw.auth.session_tokens import SessionTokens
from coachw.billing.entitlements import EntitlementStore
from coachw.billing.storekit import StoreKitVerifier
from coachw.db.database import Database
from coachw.providers import PROVIDER_BY_ID, listed_providers
from coachw.session import SessionMeta
from coachw.workouts.store import WorkoutStore, WrongInvite

# Only athlete_id and room are logged; never the invite code or the person's name (spec 11).
logger = logging.getLogger("coachw.api")

# module level: FastAPI resolves these annotations by name
Authorization = Annotated[str, Header()]

RUNNER_USER_TIMEOUT_S = 2.0
HEALTH_DB_TIMEOUT_S = 3.0
# Under HEALTH_DB_TIMEOUT_S, so PostgreSQL cancels a stalled probe itself and the connection goes
# back to the pool; `asyncio.wait_for` alone would leave the thread holding it (COCH-53 review).
HEALTH_POOL_WAIT_S = 1.0
HEALTH_STATEMENT_TIMEOUT_MS = 2000


def database_health(database: Database) -> dict[str, int | None]:
    """The schema version and row counts `/healthz` reports; raises when the database cannot
    answer. Counts only: nothing here can name a person."""
    timeout = f"{int(HEALTH_STATEMENT_TIMEOUT_MS)}ms"
    with database.connection(timeout=HEALTH_POOL_WAIT_S) as conn, conn.transaction():
        # transaction-local (is_local=true): the pooled connection keeps its usual settings
        conn.execute("SELECT set_config('statement_timeout', %s, true)", (timeout,))
        conn.execute("SELECT set_config('lock_timeout', %s, true)", (timeout,))
        # one statement, so one statement_timeout bounds the whole probe
        row = conn.execute(
            """
            SELECT (SELECT max(version) FROM schema_migrations) AS schema_version,
                   (SELECT count(*) FROM users) AS users_count,
                   (SELECT count(*) FROM workouts) AS workouts_count
            """
        ).fetchone()
    assert row is not None
    return {
        "schema_version": row["schema_version"],
        "users_count": row["users_count"],
        "workouts_count": row["workouts_count"],
    }


class SessionRequest(BaseModel):
    # the installed apps; ignored when the request carries a Bearer token (COCH-39)
    invite_code: str = ""
    athlete_id: str = ""
    # the coach chosen in the app (POST /v1/providers ids), or an engine id the shipped builds
    # send (`v2_pipeline_sol`, `qwen`, ...); "" = server default
    voice_provider: str = ""


class ProvidersRequest(BaseModel):
    invite_code: str = ""
    # also list the engines and development comparisons (COCH-42); off for every app build
    experimental: bool = False


class SessionResponse(BaseModel):
    server_url: str
    room: str
    token: str
    token_expires_at: datetime
    max_session_s: int


CoachCheck = Callable[[str], Awaitable[bool]]


def livekit_coach_check(settings: ApiSettings) -> CoachCheck:
    """Whether a coach is in the room right now. A room whose coach has left (its session ended,
    the agent restarted) gets no new one dispatched on rejoin: such a room is not reused."""

    async def has_coach(room: str) -> bool:
        lk = api.LiveKitAPI(
            settings.livekit_url.replace("ws", "http", 1),
            settings.livekit_api_key,
            settings.livekit_api_secret,
        )
        try:
            found = await lk.room.list_participants(api.ListParticipantsRequest(room=room))
        except Exception as e:  # unknown room, LiveKit unreachable: start over in a new room
            logger.info("room %s not reusable: %s", room, type(e).__name__)
            return False
        finally:
            await lk.aclose()
        return any(p.kind == api.ParticipantInfo.AGENT for p in found.participants)

    return has_coach


def create_app(
    settings: ApiSettings,
    clock: Callable[[], float] = time.time,
    has_coach: CoachCheck | None = None,
    running_page_dispatch: Dispatch | None = None,
    database: Database | None = None,
    apple_keys: AppleKeys | None = None,
    storekit: StoreKitVerifier | None = None,
    rate_clock: Callable[[], float] = time.monotonic,
) -> FastAPI:
    """`database`: an open pool to use (tests); otherwise one is opened from
    `settings.database_url`, migrated, and closed when the app stops. `apple_keys`: Apple's
    signing keys (tests pass their own); by default fetched from Apple. `storekit`: the StoreKit 2
    verifier (tests pin their own root); by default pinned to Apple Root CA - G3."""
    owned = None
    if database is None and settings.database_url:
        owned = database = Database(settings.database_url).open()
        database.migrate()

    usage_writer = VoiceUsageWriter(VoiceUsageStore(database)) if database is not None else None

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        yield
        if usage_writer is not None:
            usage_writer.close()
        if owned is not None:
            owned.close()

    app = FastAPI(title="coach-w token API", docs_url=None, redoc_url=None, lifespan=lifespan)
    store = WorkoutStore(database) if database is not None else None
    accounts = AccountStore(database) if database is not None else None
    tokens = apple = None
    if settings.auth.enabled and accounts is not None:
        tokens = SessionTokens(
            settings.auth.jwt_secret,
            access_ttl_s=settings.auth.access_ttl_s,
            refresh_ttl_s=settings.auth.refresh_ttl_s,
            clock=clock,
        )
        apple = AppleVerifier(apple_keys or AppleKeys(), settings.auth.apple_bundle_id)
    elif not settings.auth.enabled:
        logger.info("JWT_SECRET unset: Sign in with Apple is off, invite codes only")
    auth = Authenticator(settings.invites, tokens, accounts if tokens else None)
    transcripts = Path(settings.transcript_dir) if settings.transcript_dir else None
    app.include_router(auth_router(auth, accounts if tokens else None, tokens, apple, transcripts))
    running_page, app.state.running_page_sync = running_page_router(
        settings.running_page, auth, store, running_page_dispatch
    )
    app.include_router(running_page)
    app.include_router(profiles_router(auth, store))
    has_coach = has_coach or livekit_coach_check(settings)
    ledger = MinuteLedger(settings.quota_tz, usage_writer.add if usage_writer else None)
    app.state.voice_usage = usage_writer
    if database is not None:
        # today's settled minutes survive a restart or a deploy. Like the migration, a database
        # that cannot answer stops the start (the container restarts and tries again) rather
        # than opening everyone's day at zero.
        ledger.restore(VoiceUsageStore(database).load(ledger.day(clock())))
    allowances = Allowances(
        settings.billing,
        EntitlementStore(database) if database is not None else None,
        store,
        clock,
    )
    app.include_router(
        entitlement_router(
            auth,
            allowances,
            ledger,
            storekit or StoreKitVerifier(),
            settings.auth.apple_bundle_id,
        )
    )
    limiter = RateLimiter(settings.rate_limits, rate_clock)

    @app.middleware("http")
    async def rate_limit(request: Request, call_next):  # type: ignore[no-untyped-def]
        route = limiter.route(request.method, request.url.path)
        if route is not None:
            client = request.client.host if request.client else ""
            wait = limiter.check(route, client)
            if wait is not None:
                logger.info("rate limited route=%s", route.lower())
                return JSONResponse(
                    {"detail": "too many requests, try again later"},
                    status_code=429,
                    headers={"Retry-After": str(wait)},
                )
        return await call_next(request)

    # One room per athlete until LiveKit finishes it: a phone that reconnects (its own retry, a
    # fresh token) lands back with the same coach and conversation instead of a new one (COCH-15).
    # Keep the provider alongside the room name so switching providers starts a fresh room.
    rooms: dict[tuple[str, str], tuple[str, str]] = {}
    providers_by_id = {p.id: p for p in settings.providers}
    webhooks = api.WebhookReceiver(
        api.TokenVerifier(settings.livekit_api_key, settings.livekit_api_secret)
    )

    async def runner_user(athlete_id: str, invite_name: str | None) -> str:
        """The athlete's user id for the coach's history and memories (COCH-28), resolved under
        their invite like every other write; "" when there is none to give."""
        if store is None:
            return ""
        try:
            # the phone gives up on the token after 15 s: a slow database costs only the memory
            return await asyncio.wait_for(
                asyncio.to_thread(store.ensure_user, athlete_id, invite_name), RUNNER_USER_TIMEOUT_S
            )
        except TimeoutError:
            logger.warning(
                "runner user lookup timed out, no runner memory athlete_id=%s", athlete_id
            )
            return ""
        except WrongInvite:
            logger.info(
                "athlete id bound to another invite, no runner memory athlete_id=%s", athlete_id
            )
            return ""
        except psycopg.Error as e:  # the coach talks without the database
            logger.warning("runner user lookup failed: %s", type(e).__name__)
            return ""

    started = time.monotonic()

    # Internal only: bound to 127.0.0.1:8000 and never proxied by Caddy (deploy/Caddyfile only
    # forwards /v1/*). Counts and versions, never an id, a name, a key or a coordinate.
    @app.get("/healthz")
    async def healthz() -> JSONResponse:
        body: dict[str, object] = {
            "ok": True,
            "db_ok": None,  # no database configured (tests, invite-only dev runs)
            "schema_version": None,
            "users_count": None,
            "workouts_count": None,
            "active_sessions": ledger.active_sessions(),
            "uptime_s": int(time.monotonic() - started),
        }
        if database is None:
            return JSONResponse(body)
        try:
            body.update(
                await asyncio.wait_for(
                    asyncio.to_thread(database_health, database), HEALTH_DB_TIMEOUT_S
                )
            )
            body["db_ok"] = True
        except (TimeoutError, psycopg.Error) as e:
            logger.warning("healthz: database check failed: %s", type(e).__name__)
            body.update(ok=False, db_ok=False)
            return JSONResponse(body, status_code=503)
        return JSONResponse(body)

    @app.post("/v1/providers")
    async def list_providers(
        req: ProvidersRequest, authorization: Authorization = "", experimental: bool = False
    ) -> dict:
        """The coaches the runner picks from (COCH-42); the engines and development comparisons
        only with `COACHW_SHOW_EXPERIMENTAL_PROVIDERS=1` or `experimental` in the body or query."""
        if await auth.from_bearer(authorization) is None and (
            settings.invites.find(req.invite_code) is None
        ):
            raise HTTPException(401, "unknown invite code")
        default, shown = listed_providers(
            settings.providers,
            settings.default_provider,
            experimental=settings.show_experimental or req.experimental or experimental,
        )
        return {"default_provider": default, "providers": [p.as_json() for p in shown]}

    # async on purpose: FastAPI runs plain `def` handlers in a thread pool, where parallel requests
    # and the webhook would read and replace the ledger at the same time. Nothing here blocks.
    @app.post("/v1/session")
    async def create_session(
        req: SessionRequest, authorization: Authorization = ""
    ) -> SessionResponse:
        who = await auth.principal(authorization, req.invite_code, req.athlete_id)
        athlete_id = who.athlete_id

        provider = req.voice_provider.strip()
        if provider:
            if provider not in PROVIDER_BY_ID:
                raise HTTPException(422, f"unknown voice provider: {provider}")
            status = providers_by_id.get(provider)
            if status is None:
                raise HTTPException(400, f"voice provider '{provider}' is not enabled")
            if not status.configured:
                # the keys live on the server only; the phone cannot fix this
                raise HTTPException(400, f"voice provider '{provider}' is not available")
        effective_provider = provider or settings.default_provider
        user_id = who.user_id or await runner_user(athlete_id, who.invite_name)
        # Daily minutes: the invite's (shared by every athlete on it, also once signed in) or
        # the free allowance of an account without an invite; an active Pro raises either.
        entitlement = await allowances.for_session(who, user_id)
        quota_key, daily_minutes = allowances.daily(who, entitlement)

        key = (quota_key, athlete_id)
        entry = rooms.get(key)
        candidate = entry[0] if entry is not None and entry[1] == effective_provider else None
        # Check LiveKit before touching the ledger so everything below runs without yielding
        # to another request or webhook on the event loop.
        coach_present = candidate is not None and await has_coach(candidate)

        now = clock()
        if (
            candidate is not None
            and not coach_present
            and (cur := rooms.get(key)) is not None
            and cur[0] == candidate
        ):
            del rooms[key]
        ledger.supersede(quota_key, athlete_id)
        remaining = daily_minutes * 60 - ledger.used_s(quota_key, now)
        cur_entry = rooms.get(key)
        room = (
            candidate
            if coach_present and cur_entry is not None and cur_entry[0] == candidate
            else None
        )
        reused = room is not None and ledger.reuse(
            room, quota_key, athlete_id, now, settings.token_ttl_s
        )
        if not reused and remaining < settings.min_session_s:
            logger.info("rejected: daily minutes used up athlete_id=%s", athlete_id)
            raise HTTPException(429, "daily voice minutes used up")

        # a live room's coach keeps the cap it started with; this one applies if it restarts
        max_session_s = max(0, int(min(remaining, settings.session_max_s)))
        # A coach rides as its engine plus `coach_id`: an agent older than coaches still runs
        # the engine; a shipped build's engine id goes through unchanged (COCH-42).
        spec = PROVIDER_BY_ID.get(provider)
        if spec is not None and spec.persona is not None:
            meta = SessionMeta(athlete_id, max_session_s, spec.engine_id, user_id, provider)
        else:
            meta = SessionMeta(athlete_id, max_session_s, provider, user_id)
        issued = issue_token(
            api_key=settings.livekit_api_key,
            api_secret=settings.livekit_api_secret,
            meta=meta,
            room=room if reused and room else new_room_name(),
            ttl_s=settings.token_ttl_s,
        )
        if not reused:
            ledger.reserve(
                quota_key,
                issued.room,
                issued.identity,
                meta.max_session_s,
                now,
                settings.token_ttl_s,
            )
            rooms[key] = (issued.room, effective_provider)
        logger.info(
            "issued athlete_id=%s room=%s provider=%s max_session_s=%d reused=%s",
            athlete_id,
            issued.room,
            effective_provider,
            meta.max_session_s,
            reused,
        )
        return SessionResponse(
            server_url=settings.livekit_public_url,
            room=issued.room,
            token=issued.token,
            token_expires_at=datetime.fromtimestamp(now + settings.token_ttl_s, UTC),
            max_session_s=meta.max_session_s,
        )

    @app.post("/livekit/webhook", status_code=204)
    async def livekit_webhook(request: Request) -> None:
        body = (await request.body()).decode()
        try:
            event = webhooks.receive(body, request.headers.get("Authorization", ""))
        except Exception:
            raise HTTPException(401, "invalid webhook signature") from None
        now = clock()
        if event.event == "participant_joined":
            ledger.joined(event.room.name, event.participant.identity, now)
        elif event.event == "participant_left":
            ledger.left(event.room.name, event.participant.identity, now)
        elif event.event == "room_finished":
            ledger.room_finished(event.room.name, now)
            for key in [k for k, entry in rooms.items() if entry[0] == event.room.name]:
                del rooms[key]

    return app
