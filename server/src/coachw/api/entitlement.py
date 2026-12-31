"""Voice-minute allowance and Pro subscriptions (COCH-45, docs/spec.md 3.1).

- `GET /v1/me/entitlement` (Bearer, or `X-Invite-Code` + `X-Athlete-Id`): the plan and today's
  voice minutes, `{plan, is_pro, daily_voice_minutes, used_voice_minutes,
  remaining_voice_minutes, product_id, expires_at}`. Never writes.
- `POST /v1/me/subscription/apple` (Bearer only) `{signed_transaction}`: a StoreKit 2
  `Transaction.jwsRepresentation`. Verified against Apple Root CA - G3 (`billing/storekit.py`),
  then: `bundleId == APPLE_BUNDLE_ID`, `productId` in `APPLE_PRO_PRODUCT_IDS`, not revoked, not
  expired, and `appAccountToken`, when the app set one, is this account's athlete id (or user
  id). Recorded in `user_entitlements`; answers like the GET. A subscription already unlocking
  another account is 409.

`Allowances` is also what `POST /v1/session` asks for the day's minutes, so both always agree.
Logs carry the user or athlete id only: never the JWS or transaction ids.
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Annotated, Any

import psycopg
from fastapi import APIRouter, Header, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from coachw.api.deps import Authenticator, Principal, bearer_token
from coachw.api.quota import MinuteLedger
from coachw.api.voice_usage import account_quota_key, invite_quota_key
from coachw.billing.entitlements import (
    BillingSettings,
    Entitlement,
    EntitlementStore,
    SubscriptionTaken,
    daily_minutes,
    entitlement_json,
)
from coachw.billing.storekit import MAX_JWS_CHARS, StoreKitVerifier, TransactionInvalid
from coachw.workouts.store import AccountGone, WorkoutStore, WrongInvite

logger = logging.getLogger("coachw.api.entitlement")

LOOKUP_TIMEOUT_S = 2.0

Auth = Annotated[str, Header()]
Invite = Annotated[str | None, Header(alias="X-Invite-Code")]
Athlete = Annotated[str | None, Header(alias="X-Athlete-Id")]


class AppleSubscription(BaseModel):
    model_config = ConfigDict(extra="ignore")

    signed_transaction: str = Field(min_length=1, max_length=MAX_JWS_CHARS)


class Allowances:
    """How many voice minutes a principal has today, and under which ledger key."""

    def __init__(
        self,
        settings: BillingSettings,
        entitlements: EntitlementStore | None,
        workouts: WorkoutStore | None,
        clock: Callable[[], float],
    ) -> None:
        self.settings = settings
        self.entitlements = entitlements
        self.workouts = workouts
        self.clock = clock

    def now(self) -> datetime:
        return datetime.fromtimestamp(self.clock(), UTC)

    def base(self, who: Principal) -> tuple[str, int]:
        """(ledger key, minutes before Pro): the invite's (shared by every athlete on it, also
        once signed in), or the free allowance of an account without an invite."""
        if who.invite is not None:
            return invite_quota_key(who.invite.code), who.invite.daily_minutes
        assert who.user_id is not None  # only a signed-in account comes without an invite
        return account_quota_key(who.user_id), self.settings.free_daily_minutes

    def _user_id(self, who: Principal) -> str | None:
        """Read only: an invite athlete with nothing stored yet has no user (and no Pro)."""
        if who.user_id is not None:
            return who.user_id
        assert self.workouts is not None
        user_id, _ = self.workouts.own_user(who.athlete_id, who.invite_name)
        return str(user_id) if user_id is not None else None

    def lookup(self, who: Principal, user_id: str | None = None) -> Entitlement | None:
        """Blocking. Raises WrongInvite / AccountGone like the other athlete reads."""
        if self.entitlements is None:
            return None
        user_id = user_id or self._user_id(who)
        return self.entitlements.get(user_id) if user_id else None

    async def for_session(self, who: Principal, user_id: str | None) -> Entitlement | None:
        """The Pro check of `POST /v1/session`: a slow or failing database costs the Pro
        minutes for this one token, never the token."""
        if self.entitlements is None or not user_id:
            return None
        try:
            return await asyncio.wait_for(
                asyncio.to_thread(self.entitlements.get, user_id), LOOKUP_TIMEOUT_S
            )
        except TimeoutError:
            logger.warning("entitlement lookup timed out athlete_id=%s", who.athlete_id)
        except psycopg.Error as e:
            logger.warning("entitlement lookup failed: %s", type(e).__name__)
        return None

    def daily(self, who: Principal, entitlement: Entitlement | None) -> tuple[str, int]:
        key, base = self.base(who)
        return key, daily_minutes(base, entitlement, self.now(), self.settings)


def entitlement_router(
    auth: Authenticator,
    allowances: Allowances,
    ledger: MinuteLedger,
    verifier: StoreKitVerifier,
    bundle_id: str,
) -> APIRouter:
    router = APIRouter()
    settings = allowances.settings

    def answer(who: Principal, entitlement: Entitlement | None) -> dict[str, Any]:
        key, daily = allowances.daily(who, entitlement)
        used_s = ledger.used_s(key, allowances.clock())
        return entitlement_json(entitlement, daily, used_s, allowances.now())

    # async on purpose (see app.py): the ledger is only read on the event loop
    @router.get("/v1/me/entitlement")
    async def get_entitlement(
        authorization: Auth = "", invite: Invite = None, athlete: Athlete = None
    ) -> dict[str, Any]:
        who = await auth.principal(authorization, invite, athlete)
        try:
            entitlement = await asyncio.to_thread(allowances.lookup, who)
        except WrongInvite:
            raise HTTPException(403, "this athlete belongs to another invite") from None
        except AccountGone:
            raise HTTPException(401, "account not found", {"WWW-Authenticate": "Bearer"}) from None
        return answer(who, entitlement)

    @router.post("/v1/me/subscription/apple")
    async def apple_subscription(request: Request, authorization: Auth = "") -> Any:
        if allowances.entitlements is None:
            raise HTTPException(503, "subscriptions are not configured on this server")
        if not bearer_token(authorization):
            # a subscription belongs to an account: invite codes cannot hold one
            return JSONResponse(
                {"detail": "sign in to restore or buy Pro"},
                status_code=401,
                headers={"WWW-Authenticate": "Bearer"},
            )
        who = await auth.from_bearer(authorization)
        assert who is not None and who.user_id is not None
        try:  # validated by hand so a 422 never echoes the transaction back
            req = AppleSubscription.model_validate_json(await request.body())
        except ValidationError as e:
            errors = e.errors(include_url=False, include_input=False, include_context=False)
            raise HTTPException(422, errors) from None

        try:
            txn = await asyncio.to_thread(verifier.verify, req.signed_transaction)
        except TransactionInvalid as e:
            logger.info("storekit transaction rejected user_id=%s: %s", who.user_id, e)
            raise HTTPException(422, "invalid signed transaction") from None

        def refuse(reason: str, status: int = 422) -> HTTPException:
            logger.info("storekit transaction refused user_id=%s: %s", who.user_id, reason)
            return HTTPException(status, reason)

        if txn.bundle_id != bundle_id:
            raise refuse("transaction is for another app")
        if txn.product_id not in settings.pro_product_ids:
            raise refuse("not a Pro subscription product")
        if txn.environment != "Production" and not (
            settings.allow_sandbox and txn.environment == "Sandbox"
        ):
            raise refuse("sandbox transactions are not accepted")
        if txn.app_account_token is not None and not _same_uuid(
            txn.app_account_token, (who.athlete_id, who.user_id)
        ):
            raise refuse("this purchase was made for another account", 403)
        entitlements = allowances.entitlements
        now = allowances.now()
        if txn.revoked_at is not None:
            await asyncio.to_thread(
                entitlements.revoke, who.user_id, txn.original_transaction_id, txn.revoked_at
            )
            raise refuse("this subscription was refunded or revoked")
        if txn.expires_at is None or txn.expires_at <= now:
            raise refuse("this subscription has expired")
        try:
            entitlement = await asyncio.to_thread(
                lambda: entitlements.grant_pro(
                    who.user_id or "",
                    product_id=txn.product_id,
                    original_transaction_id=txn.original_transaction_id,
                    expires_at=txn.expires_at or now,
                )
            )
        except SubscriptionTaken:
            raise refuse("this subscription already unlocks another account", 409) from None
        except AccountGone:
            raise HTTPException(401, "account not found", {"WWW-Authenticate": "Bearer"}) from None
        logger.info(
            "pro subscription recorded user_id=%s environment=%s", who.user_id, txn.environment
        )
        return answer(who, entitlement)

    return router


def _same_uuid(value: str, candidates: tuple[str | None, ...]) -> bool:
    try:
        token = uuid.UUID(value)
    except ValueError:
        return False
    for c in candidates:
        try:
            if c is not None and uuid.UUID(c) == token:
                return True
        except ValueError:
            continue
    return False
