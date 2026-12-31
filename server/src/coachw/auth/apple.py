"""Sign in with Apple identity tokens, checked on the server (COCH-39).

The phone gets an identity token (an RS256 JWT) from `ASAuthorizationAppleIDProvider` and posts
it to `POST /v1/auth/apple`. It is trusted only after all of this holds:

- its signature verifies against a key from Apple's published JWKS
  (https://appleid.apple.com/auth/keys), picked by the token's `kid`; RS256 only;
- `iss` is https://appleid.apple.com, `aud` is our bundle id (`APPLE_BUNDLE_ID`);
- `exp` has not passed (60 s leeway for clock skew), `iat` and `sub` are present;
- when the phone sends the raw nonce, the token's `nonce` is its SHA-256 (hex), as the app put it
  in the request.

Apple's keys are cached in memory for an hour. A token signed with a key we have not seen
refreshes them early, at most once a minute, so a forged `kid` cannot make us hammer Apple. If
Apple cannot be reached, keys already cached keep working; with none, sign-in answers 503.

Nothing here logs the token, `sub` or the e-mail address.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import threading
import time
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import jwt

logger = logging.getLogger("coachw.auth.apple")

APPLE_ISSUER = "https://appleid.apple.com"
APPLE_JWKS_URL = "https://appleid.apple.com/auth/keys"
DEFAULT_BUNDLE_ID = "com.earayu.coachw"
MAX_JWKS_BYTES = 256 * 1024
MAX_TOKEN_CHARS = 8192


class AppleTokenInvalid(Exception):
    """The identity token is not one Apple issued for this app, or it has expired (401)."""


class AppleKeysUnavailable(Exception):
    """Apple's keys could not be fetched and none are cached (503)."""


def fetch_apple_jwks(timeout_s: float = 5.0) -> dict[str, Any]:
    request = urllib.request.Request(APPLE_JWKS_URL, headers={"Accept": "application/json"})
    with urllib.request.urlopen(request, timeout=timeout_s) as response:  # noqa: S310 - fixed https
        if response.status != 200:
            raise RuntimeError(f"Apple answered {response.status}")
        return json.loads(response.read(MAX_JWKS_BYTES + 1)[:MAX_JWKS_BYTES])


class AppleKeys:
    """Apple's signing keys by `kid`, cached; thread-safe (sign-in runs in worker threads)."""

    def __init__(
        self,
        fetch: Callable[[], dict[str, Any]] = fetch_apple_jwks,
        *,
        ttl_s: float = 3600.0,
        min_refresh_s: float = 60.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._fetch = fetch
        self._ttl_s = ttl_s
        self._min_refresh_s = min_refresh_s
        self._clock = clock
        self._lock = threading.Lock()
        self._keys: dict[str, jwt.PyJWK] = {}
        self._fetched_at: float | None = None
        self._tried_at: float | None = None

    def _refresh(self) -> None:
        self._tried_at = self._clock()
        try:
            raw = self._fetch()
            keys = {}
            for entry in raw.get("keys", []):
                if (
                    entry.get("kty") != "RSA"
                    or entry.get("use", "sig") != "sig"
                    or "kid" not in entry
                ):
                    continue
                if entry.get("alg", "RS256") != "RS256":
                    continue
                keys[entry["kid"]] = jwt.PyJWK(entry, algorithm="RS256")
        except Exception as e:  # network, bad JSON, a key that does not parse
            logger.warning("Apple JWKS refresh failed: %s", type(e).__name__)
            return
        if not keys:
            logger.warning("Apple JWKS had no usable RS256 keys")
            return
        self._keys = keys
        self._fetched_at = self._tried_at

    def key(self, kid: str) -> jwt.PyJWK:
        with self._lock:
            now = self._clock()
            stale = self._fetched_at is None or now - self._fetched_at >= self._ttl_s
            unknown = kid not in self._keys
            may_retry = self._tried_at is None or now - self._tried_at >= self._min_refresh_s
            if (stale or unknown) and may_retry:
                self._refresh()
            if not self._keys:
                raise AppleKeysUnavailable
            found = self._keys.get(kid)
        if found is None:
            raise AppleTokenInvalid("unknown signing key")
        return found


@dataclass(frozen=True, slots=True)
class AppleIdentity:
    sub: str
    """Apple's stable user id for this team; PRIVATE, never logged or returned."""
    email: str | None


class AppleVerifier:
    def __init__(self, keys: AppleKeys, audience: str, *, leeway_s: float = 60.0) -> None:
        if not audience:
            raise ValueError("APPLE_BUNDLE_ID is empty")
        self._keys = keys
        self._audience = audience
        self._leeway_s = leeway_s

    def verify(self, token: str, nonce: str | None = None) -> AppleIdentity:
        """The identity in `token`, or AppleTokenInvalid / AppleKeysUnavailable."""
        if not token or len(token) > MAX_TOKEN_CHARS:
            raise AppleTokenInvalid("malformed token")
        try:
            header = jwt.get_unverified_header(token)
        except jwt.PyJWTError:
            raise AppleTokenInvalid("malformed token") from None
        if header.get("alg") != "RS256" or not isinstance(header.get("kid"), str):
            raise AppleTokenInvalid("unexpected token header")
        key = self._keys.key(header["kid"])
        try:
            claims = jwt.decode(
                token,
                key.key,
                algorithms=["RS256"],
                audience=self._audience,
                issuer=APPLE_ISSUER,
                leeway=self._leeway_s,
                options={"require": ["iss", "aud", "exp", "iat", "sub"]},
            )
        except jwt.PyJWTError as e:
            raise AppleTokenInvalid(type(e).__name__) from None
        sub = claims["sub"]
        if not isinstance(sub, str) or not sub or len(sub) > 255:
            raise AppleTokenInvalid("bad subject")
        if nonce is not None:
            expected = hashlib.sha256(nonce.encode()).hexdigest()
            got = claims.get("nonce")
            if not isinstance(got, str) or not hmac.compare_digest(got, expected):
                raise AppleTokenInvalid("nonce mismatch")
        email = claims.get("email")
        email = email.strip()[:320] if isinstance(email, str) and email.strip() else None
        return AppleIdentity(sub=sub, email=email)
