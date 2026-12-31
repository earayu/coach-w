"""The athlete's own profile and dashboard, and the public page's data (COCH-25).

- `GET / PATCH /v1/me/profile`, `GET /v1/me/dashboard?year=all|YYYY`: the athlete, recognised
  today by invite code + athlete id in headers (`X-Invite-Code`, `X-Athlete-Id`). `authenticate`
  is the one place that decides who is asking; Sign in with Apple will add a Bearer JWT there.
- `GET /v1/u/{handle}/dashboard?year=all|YYYY`: no sign-in. Only for a user whose page is public;
  every other case is the same 404, so the answer never tells a private page from a missing one.

Both dashboards are built from display columns only (`WorkoutStore.runs`): routes appear as the
summary line already trimmed by the owner's `privacy_trim_m`. Nothing here returns athlete_id,
apple_sub, the invite name or a raw coordinate, and nothing is logged beyond athlete_id. An
athlete id answers only to the invite it is bound to (`WrongInvite` → 403); GETs never write.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from typing import Annotated, Any

from fastapi import APIRouter, Header, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, StrictBool, ValidationError, field_validator

from coachw.api.invites import InviteBook
from coachw.session import parse_athlete_id
from coachw.workouts.dashboard import dashboard, parse_year
from coachw.workouts.store import (
    MAX_DISPLAY_NAME,
    MAX_TRIM_M,
    HandleTaken,
    WorkoutStore,
    WrongInvite,
    handle_problem,
)

logger = logging.getLogger("coachw.api.profiles")

NOT_FOUND = "Not Found"

# request parts (module level: FastAPI resolves these annotations by name)
Auth = Annotated[str, Header()]
Invite = Annotated[str | None, Header(alias="X-Invite-Code")]
Athlete = Annotated[str | None, Header(alias="X-Athlete-Id")]
Year = Annotated[str, Query()]


class ProfileChanges(BaseModel):
    """PATCH body: only the fields sent change; `handle: null` removes the handle."""

    model_config = ConfigDict(extra="forbid")

    handle: str | None = None
    display_name: str = Field(default="", max_length=MAX_DISPLAY_NAME)
    is_public: StrictBool = False
    privacy_trim_m: int = Field(default=200, ge=0, le=MAX_TRIM_M, strict=True)

    @field_validator("handle")
    @classmethod
    def _handle(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip().lower()
        if problem := handle_problem(value):
            raise ValueError(problem)
        return value

    @field_validator("display_name")
    @classmethod
    def _display_name(cls, value: str) -> str:
        value = value.strip()
        if not value.isprintable():
            raise ValueError("display_name must be printable")
        return value


def _year(raw: str) -> int | None:
    try:
        return parse_year(raw)
    except ValueError:
        raise HTTPException(422, "year must be 'all' or YYYY") from None


def profiles_router(invites: InviteBook, store: WorkoutStore | None) -> APIRouter:
    router = APIRouter()
    if store is None:
        # No database: these routes answer 404 like any unknown path.
        return router

    def authenticate(
        authorization: str, invite_code: str | None, athlete_id: str | None
    ) -> tuple[str, str]:
        """(athlete id, invite name) of who is asking. Bearer tokens (Sign in with Apple,
        Phase 2) will be read here."""
        if authorization.lower().startswith("bearer "):
            raise HTTPException(401, "bearer tokens are not supported yet")
        if not invite_code or not athlete_id:
            raise HTTPException(401, "X-Invite-Code and X-Athlete-Id are required")
        try:
            athlete = parse_athlete_id(athlete_id)
        except ValueError:
            raise HTTPException(422, "athlete_id must be a UUID") from None
        invite = invites.find(invite_code)
        if invite is None:
            logger.info("profile rejected: unknown invite code athlete_id=%s", athlete)
            raise HTTPException(401, "unknown invite code")
        return athlete, invite.name

    async def as_owner(fn: Callable[..., Any], *args: Any) -> Any:
        try:
            return await asyncio.to_thread(fn, *args)
        except WrongInvite:
            logger.info("profile rejected: athlete bound to another invite athlete_id=%s", args[0])
            raise HTTPException(403, "this athlete belongs to another invite") from None

    @router.get("/v1/me/profile")
    async def get_profile(
        x_invite_code: Invite = None, x_athlete_id: Athlete = None, authorization: Auth = ""
    ) -> dict[str, Any]:
        athlete, invite = authenticate(authorization, x_invite_code, x_athlete_id)
        profile = await as_owner(store.profile, athlete, invite)
        return profile.private()

    @router.patch("/v1/me/profile")
    async def patch_profile(
        request: Request,
        x_invite_code: Invite = None,
        x_athlete_id: Athlete = None,
        authorization: Auth = "",
    ) -> Any:
        athlete, invite = authenticate(authorization, x_invite_code, x_athlete_id)
        try:
            body = ProfileChanges.model_validate_json(await request.body())
        except ValidationError as e:
            errors = e.errors(include_url=False, include_input=False, include_context=False)
            return JSONResponse({"detail": errors}, status_code=422)
        changes = body.model_dump(include=body.model_fields_set)
        try:
            profile = await as_owner(store.update_profile, athlete, invite, changes)
        except HandleTaken:
            raise HTTPException(409, "this handle is taken") from None
        logger.info("profile updated athlete_id=%s fields=%s", athlete, sorted(changes))
        return profile.private()

    @router.get("/v1/me/dashboard")
    async def my_dashboard(
        year: Year = "all",
        x_invite_code: Invite = None,
        x_athlete_id: Athlete = None,
        authorization: Auth = "",
    ) -> dict[str, Any]:
        athlete, invite = authenticate(authorization, x_invite_code, x_athlete_id)
        chosen = _year(year)
        user_id, profile = await as_owner(store.own_user, athlete, invite)
        rows = await asyncio.to_thread(store.runs, user_id)
        return dashboard(profile.public(), rows, chosen)

    @router.get("/v1/u/{handle}/dashboard")
    async def public_dashboard(handle: str, year: Year = "all") -> dict[str, Any]:
        handle = handle.lower()
        if handle_problem(handle):
            raise HTTPException(404, NOT_FOUND)
        chosen = _year(year)
        found = await asyncio.to_thread(store.public_user, handle)
        if found is None:
            raise HTTPException(404, NOT_FOUND)
        user_id, profile = found
        rows = await asyncio.to_thread(store.runs, user_id)
        return dashboard(profile.public(), rows, chosen)

    return router
