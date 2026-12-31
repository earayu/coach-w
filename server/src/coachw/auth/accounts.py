"""Users as accounts (COCH-39): Sign in with Apple, claiming a seed athlete, sessions, deletion.

A user row is still the athlete (`users.athlete_id` is what the coach, LiveKit and the runs key
on). Sign in with Apple adds `apple_sub` to it:

- a new Apple ID gets a fresh row: a server-made athlete id, no invite, private page, the default
  trim, a random readable handle (`runner-xxxxxx`);
- a seed athlete (invite code + the phone's athlete id) can bind their Apple ID to their existing
  row, keeping every run and memory, only when that invite owns the row and no Apple ID is bound
  to it yet (`ClaimRefused` otherwise). Their `invite_name` stays, so the installed app keeps
  working with its invite code until the Apple sign-in app replaces it;
- an Apple ID that already has an account never takes over a second row (`AppleIdTaken`).

Never logged here: apple_sub, the e-mail address, invite names, tokens.
"""

from __future__ import annotations

import secrets
import string
import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from psycopg import Connection, errors

from coachw.db.database import Database
from coachw.workouts.store import DEFAULT_TRIM_M, Profile, handle_problem

HANDLE_PREFIX = "runner-"
HANDLE_ALPHABET = string.ascii_lowercase + string.digits
HANDLE_ATTEMPTS = 8
ACCOUNT_COLUMNS = (
    "id, athlete_id, invite_name, apple_sub, handle, display_name, is_public, privacy_trim_m,"
    " subscription_tier"
)


class ClaimRefused(Exception):
    """The invite does not own this athlete, or another Apple ID already has it (403)."""


class AppleIdTaken(Exception):
    """This Apple ID already has an account for a different athlete (409)."""


@dataclass(frozen=True, slots=True)
class Account:
    user_id: str
    athlete_id: str
    invite_name: str | None
    """PRIVATE: the invite the row was first written under, None for Apple-only accounts."""
    profile: Profile
    subscription_tier: str

    def private(self) -> dict[str, Any]:
        """What the signed-in athlete sees about themselves."""
        return {
            "athlete_id": self.athlete_id,
            **self.profile.private(),
            "subscription_tier": self.subscription_tier,
        }


@dataclass(frozen=True, slots=True)
class NewRefresh:
    """A refresh token to store with a sign-in, in the same transaction."""

    token_hash: str
    expires_at: datetime
    now: datetime


@dataclass(frozen=True, slots=True)
class SignIn:
    account: Account
    created: bool
    claimed: bool


def _account(row: Mapping[str, Any]) -> Account:
    return Account(
        user_id=str(row["id"]),
        athlete_id=row["athlete_id"],
        invite_name=row["invite_name"],
        profile=Profile(
            row["handle"], row["display_name"], row["is_public"], row["privacy_trim_m"]
        ),
        subscription_tier=row["subscription_tier"],
    )


def default_handle() -> str:
    handle = HANDLE_PREFIX + "".join(secrets.choice(HANDLE_ALPHABET) for _ in range(6))
    assert handle_problem(handle) is None
    return handle


def _constraint(e: errors.UniqueViolation) -> str:
    return e.diag.constraint_name or ""


class AccountStore:
    def __init__(self, db: Database) -> None:
        self.db = db

    def by_id(self, user_id: str) -> Account | None:
        try:
            uuid.UUID(user_id)
        except ValueError:
            return None
        with self.db.connection() as conn:
            row = conn.execute(
                f"SELECT {ACCOUNT_COLUMNS} FROM users WHERE id = %s", (user_id,)
            ).fetchone()
        return _account(row) if row else None

    # --- Sign in with Apple ---

    def sign_in_with_apple(
        self,
        apple_sub: str,
        *,
        email: str | None = None,
        display_name: str = "",
        claim: tuple[str, str] | None = None,
        refresh: NewRefresh | None = None,
    ) -> SignIn:
        """Find or create the account of an Apple ID. `claim`: (athlete id, invite name) of a
        seed athlete to bind on first sign-in, already checked against the invite list.
        `refresh`: the session's refresh token, stored in the same transaction, so an account
        deleted at the same moment never meets a token insert for a row that is gone."""
        # Two first sign-ins of the same Apple ID (or claims of the same athlete) can race: the
        # loser's insert hits a unique constraint, and a second pass finds the winner's row.
        for attempt in range(2):
            try:
                with self.db.connection() as conn, conn.transaction():
                    result = self._sign_in(conn, apple_sub, email, display_name, claim)
                    if refresh is not None:
                        self._add_refresh(conn, result.account.user_id, refresh)
                    return result
            except errors.UniqueViolation as e:
                if attempt or _constraint(e) not in ("users_apple_sub_key", "users_athlete_id_key"):
                    raise
        raise AssertionError("unreachable")

    def _sign_in(
        self,
        conn: Connection,
        apple_sub: str,
        email: str | None,
        display_name: str,
        claim: tuple[str, str] | None,
    ) -> SignIn:
        row = conn.execute(
            f"SELECT {ACCOUNT_COLUMNS} FROM users WHERE apple_sub = %s FOR UPDATE", (apple_sub,)
        ).fetchone()
        if row is not None:
            if claim is not None and claim[0] != row["athlete_id"]:
                raise AppleIdTaken
            return SignIn(self._touch(conn, row, email, display_name), False, False)

        if claim is None:
            return SignIn(
                self._insert(conn, str(uuid.uuid4()), None, apple_sub, email, display_name),
                True,
                False,
            )

        athlete_id, invite_name = claim
        row = conn.execute(
            f"SELECT {ACCOUNT_COLUMNS} FROM users WHERE athlete_id = %s FOR UPDATE",
            (athlete_id,),
        ).fetchone()
        if row is None:
            # the invite is valid and nothing was written for this athlete yet: like any first
            # write, the row is created bound to the invite (and now to the Apple ID)
            account = self._insert(conn, athlete_id, invite_name, apple_sub, email, display_name)
            return SignIn(account, True, True)
        if row["invite_name"] is None or row["invite_name"] != invite_name:
            raise ClaimRefused
        if row["apple_sub"] == apple_sub:
            # the same Apple ID claimed it a moment ago (a parallel first sign-in): this is the
            # repeated sign-in it would have been one request later
            return SignIn(self._touch(conn, row, email, display_name), False, False)
        if row["apple_sub"] is not None:
            raise ClaimRefused
        claimed = conn.execute(
            f"""
            UPDATE users SET apple_sub = %s, email = COALESCE(%s, email),
                display_name = CASE WHEN display_name = '' THEN %s ELSE display_name END,
                updated_at = now()
            WHERE id = %s RETURNING {ACCOUNT_COLUMNS}
            """,
            (apple_sub, email, display_name, row["id"]),
        ).fetchone()
        assert claimed is not None
        return SignIn(_account(claimed), False, True)

    @staticmethod
    def _touch(
        conn: Connection, row: Mapping[str, Any], email: str | None, display_name: str
    ) -> Account:
        """A returning Apple ID: keep the e-mail current, fill an empty display name."""
        if email is None and (not display_name or row["display_name"]):
            return _account(row)
        updated = conn.execute(
            f"""
            UPDATE users SET email = COALESCE(%s, email),
                display_name = CASE WHEN display_name = '' THEN %s ELSE display_name END,
                updated_at = now()
            WHERE id = %s RETURNING {ACCOUNT_COLUMNS}
            """,
            (email, display_name, row["id"]),
        ).fetchone()
        assert updated is not None
        return _account(updated)

    @staticmethod
    def _insert(
        conn: Connection,
        athlete_id: str,
        invite_name: str | None,
        apple_sub: str,
        email: str | None,
        display_name: str,
    ) -> Account:
        for attempt in range(HANDLE_ATTEMPTS):
            try:
                with conn.transaction():  # savepoint: a taken handle only retries the insert
                    row = conn.execute(
                        f"""
                        INSERT INTO users (athlete_id, invite_name, apple_sub, email, display_name,
                                           handle, is_public, privacy_trim_m)
                        VALUES (%s, %s, %s, %s, %s, %s, FALSE, %s)
                        RETURNING {ACCOUNT_COLUMNS}
                        """,
                        (
                            athlete_id,
                            invite_name,
                            apple_sub,
                            email,
                            display_name,
                            default_handle(),
                            DEFAULT_TRIM_M,
                        ),
                    ).fetchone()
            except errors.UniqueViolation as e:
                if _constraint(e) != "users_handle_key" or attempt == HANDLE_ATTEMPTS - 1:
                    raise
                continue
            assert row is not None
            return _account(row)
        raise AssertionError("unreachable")

    # --- refresh tokens ---

    @staticmethod
    def _add_refresh(conn: Connection, user_id: str, refresh: NewRefresh) -> None:
        # Forget this user's long-dead tokens while we are here: expired ones, and revoked ones
        # after 30 days. Compared with now, never with the new token's expiry, so the user's
        # other devices keep their sessions and a just-revoked token is still recognised when
        # it is replayed.
        conn.execute(
            "DELETE FROM refresh_tokens WHERE user_id = %s"
            " AND (expires_at < %s OR revoked_at < %s - interval '30 days')",
            (user_id, refresh.now, refresh.now),
        )
        conn.execute(
            "INSERT INTO refresh_tokens (user_id, token_hash, expires_at) VALUES (%s, %s, %s)",
            (user_id, refresh.token_hash, refresh.expires_at),
        )

    def rotate_refresh(
        self, token_hash: str, new_hash: str, new_expires_at: datetime, now: datetime
    ) -> Account | None:
        """Swap a valid refresh token for a new one; None when it is unknown, expired or
        revoked. A revoked token used again means it leaked: every session of that user ends."""
        with self.db.connection() as conn, conn.transaction():
            row = conn.execute(
                "SELECT id, user_id, expires_at, revoked_at FROM refresh_tokens"
                " WHERE token_hash = %s FOR UPDATE",
                (token_hash,),
            ).fetchone()
            if row is None:
                return None
            if row["revoked_at"] is not None:
                conn.execute(
                    "UPDATE refresh_tokens SET revoked_at = %s"
                    " WHERE user_id = %s AND revoked_at IS NULL",
                    (now, row["user_id"]),
                )
                return None
            if row["expires_at"] <= now:
                return None
            conn.execute(
                "UPDATE refresh_tokens SET revoked_at = %s WHERE id = %s", (now, row["id"])
            )
            conn.execute(
                "INSERT INTO refresh_tokens (user_id, token_hash, expires_at) VALUES (%s, %s, %s)",
                (row["user_id"], new_hash, new_expires_at),
            )
            user = conn.execute(
                f"SELECT {ACCOUNT_COLUMNS} FROM users WHERE id = %s", (row["user_id"],)
            ).fetchone()
        return _account(user) if user else None

    def revoke_refresh(self, token_hash: str, now: datetime) -> None:
        with self.db.connection() as conn:
            conn.execute(
                "UPDATE refresh_tokens SET revoked_at = %s"
                " WHERE token_hash = %s AND revoked_at IS NULL",
                (now, token_hash),
            )

    # --- deletion (App Store guideline 5.1.1(v)) ---

    def delete(self, user_id: str) -> bool:
        """Remove the user and everything stored for them, in one transaction. Only rows with
        this user id are touched. False when there was nothing to delete."""
        with self.db.connection() as conn, conn.transaction():
            row = conn.execute(
                "SELECT id FROM users WHERE id = %s FOR UPDATE", (user_id,)
            ).fetchone()
            if row is None:
                return False
            # the foreign keys cascade too; spelled out so nothing depends on that alone
            conn.execute("DELETE FROM coach_memories WHERE user_id = %s", (user_id,))
            conn.execute("DELETE FROM refresh_tokens WHERE user_id = %s", (user_id,))
            conn.execute("DELETE FROM workouts WHERE user_id = %s", (user_id,))
            conn.execute("DELETE FROM user_entitlements WHERE user_id = %s", (user_id,))
            # the account's own voice ledger (an invite's is shared and stays)
            conn.execute(
                "DELETE FROM voice_usage_daily WHERE quota_key = %s", (f"account:{user_id}",)
            )
            conn.execute("DELETE FROM users WHERE id = %s", (user_id,))
        return True
