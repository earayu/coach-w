"""Who gets how many voice minutes: free, invite, Pro (COCH-45, docs/spec.md 3.1).

Running data (stats, routes, posters) is free forever; only the realtime voice coach is metered:

- an account that came without an invite gets `COACHW_FREE_DAILY_MINUTES` (default 15) a day;
- an invite (also once its seed athlete signs in with Apple) keeps the invite's own minutes;
- an active Pro subscription raises either to at least `COACHW_PRO_DAILY_MINUTES` (default 180).

Pro is bought through StoreKit 2 and recorded in `user_entitlements`. One App Store subscription
(`original_transaction_id`) unlocks one account: a second account presenting it gets
`SubscriptionTaken` (409), so one purchase cannot be passed around. Deleting the account frees it
(the row cascades with `users`).
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from psycopg import errors

from coachw.db.database import Database
from coachw.workouts.store import AccountGone

DEFAULT_PRO_PRODUCT_IDS = ("com.earayu.coachw.pro.monthly", "com.earayu.coachw.pro.yearly")


@dataclass(frozen=True, slots=True)
class BillingSettings:
    free_daily_minutes: int = 15
    """Voice minutes a day for an account without an invite."""
    pro_daily_minutes: int = 180
    pro_product_ids: frozenset[str] = frozenset(DEFAULT_PRO_PRODUCT_IDS)
    allow_sandbox: bool = True
    """Accept StoreKit sandbox transactions (TestFlight, App Review buy in the sandbox)."""

    @classmethod
    def from_env(cls, env: Mapping[str, str] = os.environ) -> BillingSettings:
        def minutes(name: str, raw: str) -> int:
            try:
                value = int(raw)
            except ValueError:
                raise ValueError(f"{name} must be a whole number of minutes") from None
            if value <= 0:
                raise ValueError(f"{name} must be positive")
            return value

        # COACHW_ACCOUNT_DAILY_MINUTES is the COCH-39 name of the same allowance
        free_name = "COACHW_FREE_DAILY_MINUTES"
        legacy = "COACHW_ACCOUNT_DAILY_MINUTES"
        if not env.get(free_name, "").strip() and env.get(legacy, "").strip():
            free_name = legacy
        free = minutes(free_name, env.get(free_name, "").strip() or "15")
        pro = minutes(
            "COACHW_PRO_DAILY_MINUTES", env.get("COACHW_PRO_DAILY_MINUTES", "").strip() or "180"
        )
        raw_products = env.get("APPLE_PRO_PRODUCT_IDS", "").strip()
        products = frozenset(
            p.strip() for p in (raw_products or ",".join(DEFAULT_PRO_PRODUCT_IDS)).split(",")
        ) - {""}
        if not products:
            raise ValueError("APPLE_PRO_PRODUCT_IDS is empty")
        sandbox = env.get("APPLE_STOREKIT_ALLOW_SANDBOX", "1").strip().lower()
        return cls(
            free_daily_minutes=free,
            pro_daily_minutes=pro,
            pro_product_ids=products,
            allow_sandbox=sandbox not in ("0", "false", "no", "off"),
        )


@dataclass(frozen=True, slots=True)
class Entitlement:
    plan: str
    product_id: str | None
    original_transaction_id: str | None
    expires_at: datetime | None

    def is_pro(self, now: datetime) -> bool:
        return self.plan == "pro" and self.expires_at is not None and self.expires_at > now


def daily_minutes(
    base: int, entitlement: Entitlement | None, now: datetime, s: BillingSettings
) -> int:
    """The day's voice minutes: Pro never lowers what the invite or the free plan gives."""
    if entitlement is not None and entitlement.is_pro(now):
        return max(base, s.pro_daily_minutes)
    return base


def entitlement_json(
    entitlement: Entitlement | None, daily: int, used_s: float, now: datetime
) -> dict[str, Any]:
    """`GET /v1/me/entitlement` and `POST /v1/me/subscription/apple` answer with this."""
    pro = entitlement is not None and entitlement.is_pro(now)
    used = used_s / 60
    return {
        "plan": "pro" if pro else "free",
        "is_pro": pro,
        "daily_voice_minutes": daily,
        "used_voice_minutes": round(used, 1),
        "remaining_voice_minutes": round(max(0.0, daily - used), 1),
        "product_id": entitlement.product_id if pro and entitlement else None,
        "expires_at": entitlement.expires_at.isoformat() if pro and entitlement else None,
    }


class SubscriptionTaken(Exception):
    """This App Store subscription already unlocks another account (409)."""


COLUMNS = "plan, product_id, original_transaction_id, expires_at"


def _entitlement(row: Mapping[str, Any] | None) -> Entitlement | None:
    if row is None:
        return None
    return Entitlement(
        row["plan"], row["product_id"], row["original_transaction_id"], row["expires_at"]
    )


class EntitlementStore:
    def __init__(self, db: Database) -> None:
        self.db = db

    def get(self, user_id: str) -> Entitlement | None:
        with self.db.connection() as conn:
            row = conn.execute(
                f"SELECT {COLUMNS} FROM user_entitlements WHERE user_id = %s", (user_id,)
            ).fetchone()
        return _entitlement(row)

    def grant_pro(
        self,
        user_id: str,
        *,
        product_id: str,
        original_transaction_id: str,
        expires_at: datetime,
    ) -> Entitlement:
        """Record a verified, active subscription for this account. The same subscription
        presented again only moves the expiry later (an old renewal cannot shorten it)."""
        try:
            with self.db.connection() as conn, conn.transaction():
                if (
                    conn.execute(
                        "SELECT 1 FROM users WHERE id = %s FOR UPDATE", (user_id,)
                    ).fetchone()
                    is None
                ):
                    raise AccountGone
                owner = conn.execute(
                    "SELECT user_id FROM user_entitlements WHERE original_transaction_id = %s"
                    " FOR UPDATE",
                    (original_transaction_id,),
                ).fetchone()
                if owner is not None and str(owner["user_id"]) != str(user_id):
                    raise SubscriptionTaken
                row = conn.execute(
                    f"""
                    INSERT INTO user_entitlements AS e
                        (user_id, plan, product_id, original_transaction_id, expires_at)
                    VALUES (%(user)s, 'pro', %(product)s, %(otid)s, %(expires)s)
                    ON CONFLICT (user_id) DO UPDATE SET
                        plan = 'pro',
                        product_id = CASE
                            WHEN e.original_transaction_id = EXCLUDED.original_transaction_id
                                 AND e.expires_at > EXCLUDED.expires_at
                            THEN e.product_id ELSE EXCLUDED.product_id END,
                        expires_at = CASE
                            WHEN e.original_transaction_id = EXCLUDED.original_transaction_id
                            THEN GREATEST(e.expires_at, EXCLUDED.expires_at)
                            ELSE EXCLUDED.expires_at END,
                        original_transaction_id = EXCLUDED.original_transaction_id,
                        updated_at = now()
                    RETURNING {COLUMNS}
                    """,
                    {
                        "user": user_id,
                        "product": product_id,
                        "otid": original_transaction_id,
                        "expires": expires_at,
                    },
                ).fetchone()
        except errors.UniqueViolation:  # another account recorded it at the same moment
            raise SubscriptionTaken from None
        entitlement = _entitlement(row)
        assert entitlement is not None
        return entitlement

    def revoke(self, user_id: str, original_transaction_id: str, revoked_at: datetime) -> None:
        """Apple refunded or revoked this subscription: Pro ends for the account holding it."""
        with self.db.connection() as conn:
            conn.execute(
                "UPDATE user_entitlements SET plan = 'free',"
                " expires_at = LEAST(COALESCE(expires_at, %s), %s), updated_at = now()"
                " WHERE user_id = %s AND original_transaction_id = %s",
                (revoked_at, revoked_at, user_id, original_transaction_id),
            )
