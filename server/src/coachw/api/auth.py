"""Sign in with Apple, sessions and account deletion (COCH-39).

- `POST /v1/auth/apple` `{identity_token, nonce?, display_name?, invite_code?, athlete_id?}`:
  checks the Apple identity token (`coachw.auth.apple`), finds or creates the account and returns
  an access token and a refresh token. No invite is needed. A seed athlete sends their invite
  code and athlete id once to keep their runs: allowed only when that invite owns the athlete and
  no other Apple ID has claimed it (403 otherwise; 409 when this Apple ID already has another
  account).
- `POST /v1/auth/refresh` `{refresh_token}`: a new pair; the old refresh token stops working.
- `POST /v1/auth/logout` `{refresh_token}`: ends that session (204, also when already ended).
- `DELETE /v1/me` (Bearer only): deletes the account and everything stored for it (runs, coach
  memories, sessions); its public page is gone at once. 204, also when already deleted. Where
  the API sees `COACHW_TRANSCRIPT_DIR`, the athlete's voice transcripts, kept requests and
  feedback lines go too (`erase.py`, COCH-42).

Without `JWT_SECRET` or the database these answer 503; invite codes keep working regardless.
Logs carry the user id only: never a token, apple_sub, e-mail or invite.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, Header, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from coachw.api.deps import Authenticator, bearer_token
from coachw.api.erase import erase_voice_files
from coachw.auth.accounts import (
    Account,
    AccountStore,
    AppleIdTaken,
    ClaimRefused,
    NewRefresh,
)
from coachw.auth.apple import AppleKeysUnavailable, AppleTokenInvalid, AppleVerifier
from coachw.auth.session_tokens import SessionTokens, hash_refresh, new_refresh
from coachw.session import parse_athlete_id
from coachw.workouts.store import MAX_DISPLAY_NAME

logger = logging.getLogger("coachw.api.auth")

Auth = Annotated[str, Header()]


class AppleSignIn(BaseModel):
    model_config = ConfigDict(extra="ignore")

    identity_token: str = Field(min_length=1, max_length=8192)
    # the raw nonce the app hashed into the Apple request; checked when sent
    nonce: str | None = Field(default=None, min_length=1, max_length=256)
    # Apple gives the name to the app only on the very first authorization
    display_name: str = Field(default="", max_length=200)
    # a seed athlete keeping their runs: both or neither
    invite_code: str | None = Field(default=None, max_length=256)
    athlete_id: str | None = Field(default=None, max_length=64)

    @field_validator("display_name")
    @classmethod
    def _display_name(cls, value: str) -> str:
        value = " ".join(value.split())[:MAX_DISPLAY_NAME]
        return value if value.isprintable() else ""


class RefreshBody(BaseModel):
    model_config = ConfigDict(extra="ignore")

    refresh_token: str = Field(min_length=1, max_length=512)


def _now(tokens: SessionTokens) -> datetime:
    return datetime.fromtimestamp(tokens.now(), UTC)


def auth_router(
    authenticator: Authenticator,
    accounts: AccountStore | None,
    tokens: SessionTokens | None,
    apple: AppleVerifier | None,
    transcript_dir: Path | None = None,
) -> APIRouter:
    router = APIRouter()

    def ready() -> tuple[AccountStore, SessionTokens]:
        if accounts is None or tokens is None:
            raise HTTPException(503, "sign-in is not configured on this server")
        return accounts, tokens

    async def body(model: type[BaseModel], request: Request) -> Any:
        # validated by hand so a 422 never echoes a token back
        try:
            return model.model_validate_json(await request.body())
        except ValidationError as e:
            errors = e.errors(include_url=False, include_input=False, include_context=False)
            raise HTTPException(422, errors) from None

    def pair(account: Account, issuer: SessionTokens, refresh: str) -> dict:
        access = issuer.access(account.user_id)
        return {
            "token_type": "Bearer",
            "access_token": access.token,
            "expires_in": access.expires_in,
            "refresh_token": refresh,
            "refresh_expires_in": issuer.refresh_ttl_s,
            "user": account.private(),
        }

    @router.post("/v1/auth/apple")
    async def sign_in_with_apple(request: Request) -> Any:
        store, issuer = ready()
        if apple is None:
            raise HTTPException(503, "sign-in is not configured on this server")
        req: AppleSignIn = await body(AppleSignIn, request)

        athlete = None
        if req.invite_code or req.athlete_id:
            if not (req.invite_code and req.athlete_id):
                raise HTTPException(422, "send invite_code and athlete_id together")
            try:
                athlete = parse_athlete_id(req.athlete_id)
            except ValueError:
                raise HTTPException(422, "athlete_id must be a UUID") from None

        try:
            identity = await asyncio.to_thread(apple.verify, req.identity_token, req.nonce)
        except AppleTokenInvalid as e:
            logger.info("apple sign-in rejected: %s", e)
            raise HTTPException(401, "invalid Apple identity token") from None
        except AppleKeysUnavailable:
            raise HTTPException(503, "cannot reach Apple to check the sign-in") from None

        # the invite is looked at only after Apple vouched for the caller, so this endpoint
        # cannot be used to test invite codes
        claim = None
        if athlete is not None:
            invite = authenticator.invites.find(req.invite_code or "")
            if invite is None:
                logger.info("apple claim refused: unknown invite athlete_id=%s", athlete)
                raise HTTPException(403, "this invite code cannot claim this athlete")
            claim = (athlete, invite.name)

        refresh, refresh_hash = new_refresh()
        now = _now(issuer)
        new_refresh_row = NewRefresh(
            refresh_hash, datetime.fromtimestamp(issuer.now() + issuer.refresh_ttl_s, UTC), now
        )
        try:
            # the account and its first refresh token are written in one transaction
            result = await asyncio.to_thread(
                store.sign_in_with_apple,
                identity.sub,
                email=identity.email,
                display_name=req.display_name,
                claim=claim,
                refresh=new_refresh_row,
            )
        except ClaimRefused:
            logger.info("apple claim refused athlete_id=%s", claim[0] if claim else "")
            raise HTTPException(403, "this invite code cannot claim this athlete") from None
        except AppleIdTaken:
            raise HTTPException(409, "this Apple ID already has another account") from None
        logger.info(
            "apple sign-in user_id=%s created=%s claimed=%s",
            result.account.user_id,
            result.created,
            result.claimed,
        )
        return {
            **pair(result.account, issuer, refresh),
            "created": result.created,
            "claimed": result.claimed,
        }

    @router.post("/v1/auth/refresh")
    async def refresh(request: Request) -> Any:
        store, issuer = ready()
        req: RefreshBody = await body(RefreshBody, request)
        new, new_hash = new_refresh()
        now = _now(issuer)
        expires = datetime.fromtimestamp(issuer.now() + issuer.refresh_ttl_s, UTC)
        account = await asyncio.to_thread(
            store.rotate_refresh, hash_refresh(req.refresh_token), new_hash, expires, now
        )
        if account is None:
            raise HTTPException(401, "invalid or expired refresh token")
        return pair(account, issuer, new)

    @router.post("/v1/auth/logout", status_code=204)
    async def logout(request: Request) -> Response:
        store, issuer = ready()
        req: RefreshBody = await body(RefreshBody, request)
        await asyncio.to_thread(store.revoke_refresh, hash_refresh(req.refresh_token), _now(issuer))
        return Response(status_code=204)

    @router.delete("/v1/me", status_code=204)
    async def delete_me(authorization: Auth = "") -> Response:
        store, _ = ready()
        token = bearer_token(authorization)
        if not token:
            # an invite code cannot delete: only the signed-in owner of the account
            return JSONResponse(
                {"detail": "sign in to delete your account"},
                status_code=401,
                headers={"WWW-Authenticate": "Bearer"},
            )
        user_id = await authenticator.user_id_of(token)
        account = await asyncio.to_thread(store.by_id, user_id)
        deleted = await asyncio.to_thread(store.delete, user_id)
        erased = 0
        if account is not None and transcript_dir is not None:
            erased = await asyncio.to_thread(erase_voice_files, transcript_dir, account.athlete_id)
        logger.info(
            "account deleted user_id=%s was_present=%s voice_items_erased=%d",
            user_id,
            deleted,
            erased,
        )
        return Response(status_code=204)

    return router
