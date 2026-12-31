"""StoreKit 2 signed transactions, checked on the server (COCH-45).

The app posts `Transaction.jwsRepresentation` (a compact JWS) after a purchase or a restore. It
is trusted only after all of this holds, the way Apple's App Store Server Library checks it:

- the header is `alg: ES256` with an `x5c` chain of exactly three certificates (leaf,
  intermediate, root);
- the root is byte for byte Apple Root CA - G3 (pinned below; tests pass their own root);
- the leaf is issued by the intermediate and the intermediate by the root (signature and issuer
  name); the intermediate is a CA; the leaf carries Apple's App Store receipt
  signing marker (OID 1.2.840.113635.100.6.11.1) and the intermediate Apple's WWDR marker
  (1.2.840.113635.100.6.2.1);
- the JWS signature verifies with the leaf's P-256 key;
- every certificate was valid at the transaction's `signedDate` (covered by that signature), as
  Apple's library checks it offline: a year's subscription restored months later is still signed
  by a leaf that may have rotated out since. A `signedDate` more than 5 minutes ahead of our clock
  is refused; without one, the check uses now. Whether the subscription is still running
  (`expiresDate`) is always judged against now, by the caller.

Only then is the payload read. The business rules (bundle id, product, expiry, revocation) are
the caller's (`coachw.billing.entitlements`). There is no switch that skips any of this:
unsigned JSON or a chain to any other root is refused.

Nothing here logs the JWS or transaction ids.
"""

from __future__ import annotations

import base64
import binascii
import json
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import jwt
from cryptography import x509
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.serialization import Encoding

MAX_JWS_CHARS = 16 * 1024
MAX_SIGNED_AHEAD = timedelta(minutes=5)
_DER = Encoding.DER
LEAF_MARKER = x509.ObjectIdentifier("1.2.840.113635.100.6.11.1")
INTERMEDIATE_MARKER = x509.ObjectIdentifier("1.2.840.113635.100.6.2.1")

# Apple Root CA - G3 (https://www.apple.com/certificateauthority/), valid 2014-04-30 to
# 2039-04-30. SHA-256 fingerprint 63:34:3A:BF:B8:9A:6A:03:EB:B5:7E:9B:3F:5F:A7:BE:7C:4F:5C:75:
# 6F:30:17:B3:A8:C4:88:C3:65:3E:91:79 (checked in tests).
APPLE_ROOT_CA_G3_PEM = b"""-----BEGIN CERTIFICATE-----
MIICQzCCAcmgAwIBAgIILcX8iNLFS5UwCgYIKoZIzj0EAwMwZzEbMBkGA1UEAwwS
QXBwbGUgUm9vdCBDQSAtIEczMSYwJAYDVQQLDB1BcHBsZSBDZXJ0aWZpY2F0aW9u
IEF1dGhvcml0eTETMBEGA1UECgwKQXBwbGUgSW5jLjELMAkGA1UEBhMCVVMwHhcN
MTQwNDMwMTgxOTA2WhcNMzkwNDMwMTgxOTA2WjBnMRswGQYDVQQDDBJBcHBsZSBS
b290IENBIC0gRzMxJjAkBgNVBAsMHUFwcGxlIENlcnRpZmljYXRpb24gQXV0aG9y
aXR5MRMwEQYDVQQKDApBcHBsZSBJbmMuMQswCQYDVQQGEwJVUzB2MBAGByqGSM49
AgEGBSuBBAAiA2IABJjpLz1AcqTtkyJygRMc3RCV8cWjTnHcFBbZDuWmBSp3ZHtf
TjjTuxxEtX/1H7YyYl3J6YRbTzBPEVoA/VhYDKX1DyxNB0cTddqXl5dvMVztK517
IDvYuVTZXpmkOlEKMaNCMEAwHQYDVR0OBBYEFLuw3qFYM4iapIqZ3r6966/ayySr
MA8GA1UdEwEB/wQFMAMBAf8wDgYDVR0PAQH/BAQDAgEGMAoGCCqGSM49BAMDA2gA
MGUCMQCD6cHEFl4aXTQY2e3v9GwOAEZLuN+yRhHFD/3meoyhpmvOwgPUnPWTxnS4
at+qIxUCMG1mihDK1A3UT82NQz60imOlM27jbdoXt2QfyFMm+YhidDkLF1vLUagM
6BgD56KyKA==
-----END CERTIFICATE-----
"""


class TransactionInvalid(Exception):
    """Not a transaction the App Store signed (bad signature, chain, root or format)."""


@dataclass(frozen=True, slots=True)
class SignedTransaction:
    """The fields of a JWSTransactionDecodedPayload this server uses."""

    bundle_id: str
    product_id: str
    original_transaction_id: str
    transaction_id: str
    expires_at: datetime | None
    revoked_at: datetime | None
    signed_at: datetime | None
    environment: str
    app_account_token: str | None

    @classmethod
    def from_payload(cls, payload: dict[str, Any]) -> SignedTransaction:
        def text(name: str, required: bool = True) -> str | None:
            value = payload.get(name)
            if value is None and not required:
                return None
            if not isinstance(value, str) or not value or len(value) > 256:
                raise TransactionInvalid(f"bad {name}")
            return value

        def millis(name: str) -> datetime | None:
            value = payload.get(name)
            if value is None:
                return None
            if isinstance(value, bool) or not isinstance(value, int | float):
                raise TransactionInvalid(f"bad {name}")
            try:
                return datetime.fromtimestamp(value / 1000, UTC)
            except (OverflowError, OSError, ValueError):
                raise TransactionInvalid(f"bad {name}") from None

        return cls(
            bundle_id=text("bundleId") or "",
            product_id=text("productId") or "",
            original_transaction_id=text("originalTransactionId") or "",
            transaction_id=text("transactionId") or "",
            expires_at=millis("expiresDate"),
            revoked_at=millis("revocationDate"),
            signed_at=millis("signedDate"),
            environment=text("environment", required=False) or "",
            app_account_token=text("appAccountToken", required=False),
        )


def _b64url_json(part: str) -> dict[str, Any]:
    try:
        raw = base64.urlsafe_b64decode(part + "=" * (-len(part) % 4))
        value = json.loads(raw)
    except (binascii.Error, ValueError):
        raise TransactionInvalid("malformed JWS") from None
    if not isinstance(value, dict):
        raise TransactionInvalid("malformed JWS")
    return value


def _cert(entry: Any) -> x509.Certificate:
    if not isinstance(entry, str) or len(entry) > 8192:
        raise TransactionInvalid("bad x5c entry")
    try:
        return x509.load_der_x509_certificate(base64.b64decode(entry, validate=True))
    except (binascii.Error, ValueError):
        raise TransactionInvalid("bad x5c entry") from None


def _valid_at(cert: x509.Certificate, now: datetime) -> None:
    if not cert.not_valid_before_utc <= now <= cert.not_valid_after_utc:
        raise TransactionInvalid("certificate outside its validity period")


def _issued_by(cert: x509.Certificate, issuer: x509.Certificate) -> None:
    try:
        cert.verify_directly_issued_by(issuer)
    except (ValueError, TypeError, InvalidSignature):
        raise TransactionInvalid("certificate chain does not verify") from None


def _is_ca(cert: x509.Certificate) -> bool:
    try:
        return bool(cert.extensions.get_extension_for_class(x509.BasicConstraints).value.ca)
    except x509.ExtensionNotFound:
        return False


def _has(cert: x509.Certificate, oid: x509.ObjectIdentifier) -> bool:
    try:
        cert.extensions.get_extension_for_oid(oid)
    except x509.ExtensionNotFound:
        return False
    return True


class StoreKitVerifier:
    """Verifies StoreKit 2 JWS against a pinned root (Apple Root CA - G3 unless a test passes
    another one)."""

    def __init__(
        self,
        root_pem: bytes = APPLE_ROOT_CA_G3_PEM,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._root = x509.load_pem_x509_certificate(root_pem)
        self._root_der = self._root.public_bytes(_DER)
        self._clock = clock

    def verify(self, jws: str) -> SignedTransaction:
        if not isinstance(jws, str) or not jws or len(jws) > MAX_JWS_CHARS:
            raise TransactionInvalid("malformed JWS")
        parts = jws.split(".")
        if len(parts) != 3 or not all(parts):
            raise TransactionInvalid("malformed JWS")
        header = _b64url_json(parts[0])
        if header.get("alg") != "ES256":
            raise TransactionInvalid("unexpected algorithm")
        chain = header.get("x5c")
        if not isinstance(chain, list) or len(chain) != 3:
            raise TransactionInvalid("expected a three certificate x5c chain")
        leaf, intermediate, root = (_cert(c) for c in chain)

        if root.public_bytes(_DER) != self._root_der:
            raise TransactionInvalid("chain does not end at the pinned Apple root")
        _issued_by(intermediate, root)
        _issued_by(leaf, intermediate)
        if not _is_ca(intermediate) or _is_ca(leaf):
            raise TransactionInvalid("unexpected certificate roles")
        if not _has(intermediate, INTERMEDIATE_MARKER) or not _has(leaf, LEAF_MARKER):
            raise TransactionInvalid("not an App Store signing certificate")
        key = leaf.public_key()
        if not isinstance(key, ec.EllipticCurvePublicKey) or key.curve.name != "secp256r1":
            raise TransactionInvalid("leaf key is not P-256")

        try:
            payload = jwt.decode(
                jws,
                key,
                algorithms=["ES256"],
                options={"verify_aud": False, "verify_iss": False, "verify_exp": False},
            )
        except jwt.PyJWTError:
            raise TransactionInvalid("signature does not verify") from None
        txn = SignedTransaction.from_payload(payload)

        now = self._clock()
        effective = txn.signed_at or now
        if effective > now + MAX_SIGNED_AHEAD:
            raise TransactionInvalid("signedDate is in the future")
        for cert in (leaf, intermediate, root):
            _valid_at(cert, effective)
        return txn
