"""Who is asking: the one place every athlete endpoint decides it (COCH-39).

Two ways in, while the installed apps move from invite codes to Sign in with Apple:

1. `Authorization: Bearer <access token>` (Sign in with Apple). Takes precedence: when the header
   is there it must be valid (401 otherwise), and any athlete id or invite code the client also
   sent is ignored. The athlete is the one stored on the token's user, never one from the request.
2. Invite code + athlete id, as the installed builds send them (headers for `/v1/me/*`, the body
   for `/v1/session`, `/v1/providers` and running_page uploads). An athlete id answers only to
   the invite it is bound to (`WrongInvite`, checked by the store).

Bearer tokens are accepted only when `JWT_SECRET` is set and the database is on.
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from typing import Literal

from fastapi import HTTPException

from coachw.api.invites import Invite, InviteBook
from coachw.auth.accounts import Account, AccountStore
from coachw.auth.session_tokens import AccessTokenInvalid, SessionTokens
from coachw.session import parse_athlete_id

logger = logging.getLogger("coachw.api.auth")


@dataclass(frozen=True, slots=True)
class Principal:
    athlete_id: str
    invite_name: str | None
    """What the store compares with `users.invite_name`; None for an Apple-only account."""
    invite: Invite | None
    """The invite that sets the daily voice minutes: the one presented, or the one a claimed
    seed account was first written under."""
    user_id: str | None
    """Known for Bearer requests; invite requests resolve it when they need it."""
    via: Literal["bearer", "invite"]


def bearer_token(authorization: str) -> str | None:
    """The token of an `Authorization: Bearer` header; None without one."""
    scheme, _, token = authorization.strip().partition(" ")
    if scheme.lower() != "bearer":
        return None
    return token.strip()


class Authenticator:
    def __init__(
        self,
        invites: InviteBook,
        tokens: SessionTokens | None = None,
        accounts: AccountStore | None = None,
    ) -> None:
        self.invites = invites
        self.tokens = tokens
        self.accounts = accounts

    @property
    def accepts_bearer(self) -> bool:
        return self.tokens is not None and self.accounts is not None

    async def user_id_of(self, token: str) -> str:
        """The user id in a valid access token (the user may have been deleted since)."""
        if self.tokens is None:
            raise HTTPException(401, "bearer tokens are not accepted by this server")
        try:
            return self.tokens.read_access(token)
        except AccessTokenInvalid:
            raise HTTPException(
                401, "invalid or expired access token", {"WWW-Authenticate": "Bearer"}
            ) from None

    async def account(self, token: str) -> Account:
        user_id = await self.user_id_of(token)
        assert self.accounts is not None  # tokens without accounts are never configured
        account = await asyncio.to_thread(self.accounts.by_id, user_id)
        if account is None:  # deleted since the token was issued
            raise HTTPException(401, "account not found", {"WWW-Authenticate": "Bearer"})
        return account

    async def from_bearer(self, authorization: str) -> Principal | None:
        token = bearer_token(authorization)
        if token is None:
            return None
        if not self.accepts_bearer:
            raise HTTPException(401, "bearer tokens are not accepted by this server")
        account = await self.account(token)
        return Principal(
            athlete_id=account.athlete_id,
            invite_name=account.invite_name,
            invite=self.invites.by_name(account.invite_name),
            user_id=account.user_id,
            via="bearer",
        )

    def from_invite(self, invite_code: str | None, athlete_id: str | None) -> Principal:
        if not invite_code or not athlete_id:
            raise HTTPException(401, "sign in, or send an invite code and athlete id")
        try:
            athlete = parse_athlete_id(athlete_id)
        except ValueError:
            raise HTTPException(422, "athlete_id must be a UUID") from None
        invite = self.invites.find(invite_code)
        if invite is None:
            logger.info("rejected: unknown invite code athlete_id=%s", athlete)
            raise HTTPException(401, "unknown invite code")
        return Principal(athlete, invite.name, invite, None, "invite")

    async def principal(
        self, authorization: str, invite_code: str | None, athlete_id: str | None
    ) -> Principal:
        """Bearer first, invite code + athlete id otherwise."""
        found = await self.from_bearer(authorization)
        return found if found is not None else self.from_invite(invite_code, athlete_id)
