"""Our own sign-in session (COCH-39): a short access token and a long refresh token.

- Access token: HS256 JWT signed with `JWT_SECRET`, `sub` = `users.id`, 15 minutes by default.
  Every request still looks the user up, so a deleted account stops working at once.
- Refresh token: 32 random bytes, URL-safe. Only its SHA-256 is stored (`refresh_tokens`); it is
  rotated on every use (`AccountStore.rotate_refresh`).

There is no built-in secret: without `JWT_SECRET` the API issues no session at all (503) and
accepts no Bearer token, while invite codes keep working.
"""

from __future__ import annotations

import hashlib
import secrets
import time
from collections.abc import Callable
from dataclasses import dataclass

import jwt

ISSUER = "coachw"
AUDIENCE = "coachw-api"
ACCESS_TYPE = "access"
MIN_SECRET_BYTES = 32


class AccessTokenInvalid(Exception):
    pass


@dataclass(frozen=True, slots=True)
class IssuedAccess:
    token: str
    expires_in: int


def hash_refresh(raw: str) -> str:
    return hashlib.sha256(raw.encode()).hexdigest()


def new_refresh() -> tuple[str, str]:
    """(token for the phone, hash to store)."""
    raw = secrets.token_urlsafe(32)
    return raw, hash_refresh(raw)


class SessionTokens:
    def __init__(
        self,
        secret: str,
        *,
        access_ttl_s: int = 900,
        refresh_ttl_s: int = 60 * 86400,
        clock: Callable[[], float] = time.time,
    ) -> None:
        if len(secret.encode()) < MIN_SECRET_BYTES:
            raise ValueError(f"JWT_SECRET must be at least {MIN_SECRET_BYTES} bytes")
        self._secret = secret
        self.access_ttl_s = access_ttl_s
        self.refresh_ttl_s = refresh_ttl_s
        self._clock = clock

    def now(self) -> float:
        return self._clock()

    def access(self, user_id: str) -> IssuedAccess:
        now = int(self._clock())
        claims = {
            "iss": ISSUER,
            "aud": AUDIENCE,
            "sub": user_id,
            "typ": ACCESS_TYPE,
            "iat": now,
            "exp": now + self.access_ttl_s,
        }
        return IssuedAccess(jwt.encode(claims, self._secret, algorithm="HS256"), self.access_ttl_s)

    def read_access(self, token: str) -> str:
        """The user id in a valid, unexpired access token."""
        try:
            claims = jwt.decode(
                token,
                self._secret,
                algorithms=["HS256"],
                audience=AUDIENCE,
                issuer=ISSUER,
                # exp is required here and checked below against our clock (tests move it)
                options={
                    "require": ["iss", "aud", "sub", "iat", "exp"],
                    "verify_exp": False,
                    "verify_iat": False,
                },
            )
        except jwt.PyJWTError as e:
            raise AccessTokenInvalid(type(e).__name__) from None
        if claims.get("typ") != ACCESS_TYPE or not isinstance(claims["sub"], str):
            raise AccessTokenInvalid("not an access token")
        exp = claims["exp"]
        if not isinstance(exp, int | float) or exp <= self._clock():
            raise AccessTokenInvalid("ExpiredSignatureError")
        return claims["sub"]
