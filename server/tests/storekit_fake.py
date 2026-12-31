"""A stand-in App Store for the StoreKit 2 tests (COCH-45).

Builds a three-level chain shaped like Apple's (root CA -> intermediate CA with the WWDR marker ->
P-256 leaf with the receipt-signing marker) from locally generated keys, and signs transactions
with the leaf the way the App Store signs `Transaction.jwsRepresentation`. Nothing here is real.
"""

from __future__ import annotations

import base64
import time
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import jwt
from cryptography import x509
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.serialization import Encoding
from cryptography.x509.oid import NameOID

from coachw.billing.storekit import INTERMEDIATE_MARKER, LEAF_MARKER

BUNDLE = "com.earayu.coachw"
MONTHLY = "com.earayu.coachw.pro.monthly"
YEARLY = "com.earayu.coachw.pro.yearly"


def _name(cn: str) -> x509.Name:
    return x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, cn)])


def _cert(
    subject: str,
    key: ec.EllipticCurvePrivateKey,
    issuer: str,
    issuer_key: ec.EllipticCurvePrivateKey,
    *,
    ca: bool,
    marker: x509.ObjectIdentifier | None,
    not_before: datetime,
    not_after: datetime,
) -> x509.Certificate:
    builder = (
        x509.CertificateBuilder()
        .subject_name(_name(subject))
        .issuer_name(_name(issuer))
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(not_before)
        .not_valid_after(not_after)
        .add_extension(x509.BasicConstraints(ca=ca, path_length=None), critical=True)
    )
    if marker is not None:
        builder = builder.add_extension(x509.UnrecognizedExtension(marker, b"\x05\x00"), False)
    return builder.sign(issuer_key, hashes.SHA256())


@dataclass
class FakeAppStore:
    root_key: ec.EllipticCurvePrivateKey
    root: x509.Certificate
    intermediate: x509.Certificate
    leaf_key: ec.EllipticCurvePrivateKey
    leaf: x509.Certificate

    @classmethod
    def create(
        cls,
        *,
        leaf_marker: bool = True,
        intermediate_marker: bool = True,
        leaf_expired: bool = False,
        leaf_valid: tuple[datetime, datetime] | None = None,
        root_key: ec.EllipticCurvePrivateKey | None = None,
    ) -> FakeAppStore:
        now = datetime.now(UTC)
        start, end = now - timedelta(days=30), now + timedelta(days=365)
        if leaf_valid is not None:  # the CAs outlive any leaf they issued
            start = min(start, leaf_valid[0] - timedelta(days=1))
        root_key = root_key or ec.generate_private_key(ec.SECP384R1())
        inter_key = ec.generate_private_key(ec.SECP256R1())
        leaf_key = ec.generate_private_key(ec.SECP256R1())
        root = _cert(
            "Test Root CA",
            root_key,
            "Test Root CA",
            root_key,
            ca=True,
            marker=None,
            not_before=start,
            not_after=end,
        )
        intermediate = _cert(
            "Test WWDR CA",
            inter_key,
            "Test Root CA",
            root_key,
            ca=True,
            marker=INTERMEDIATE_MARKER if intermediate_marker else None,
            not_before=start,
            not_after=end,
        )
        leaf = _cert(
            "Test StoreKit Signing",
            leaf_key,
            "Test WWDR CA",
            inter_key,
            ca=False,
            marker=LEAF_MARKER if leaf_marker else None,
            not_before=leaf_valid[0] if leaf_valid else start,
            not_after=(
                leaf_valid[1] if leaf_valid else now - timedelta(days=1) if leaf_expired else end
            ),
        )
        store = cls(root_key, root, intermediate, leaf_key, leaf)
        store._inter_key = inter_key  # type: ignore[attr-defined]
        return store

    @property
    def root_pem(self) -> bytes:
        return self.root.public_bytes(Encoding.PEM)

    def x5c(self) -> list[str]:
        return [
            base64.b64encode(c.public_bytes(Encoding.DER)).decode()
            for c in (self.leaf, self.intermediate, self.root)
        ]

    def sign(
        self,
        *,
        product: str = MONTHLY,
        bundle: str = BUNDLE,
        original: str | None = None,
        expires_in_s: float | None = 30 * 86400,
        revoked: bool = False,
        environment: str = "Production",
        app_account_token: str | None = None,
        key: ec.EllipticCurvePrivateKey | None = None,
        x5c: list[str] | None = None,
        signed_at: datetime | None = None,
        **extra,
    ) -> str:
        now_ms = int(time.time() * 1000)
        signed_ms = int(signed_at.timestamp() * 1000) if signed_at else now_ms
        payload = {
            "transactionId": str(uuid.uuid4().int)[:16],
            "originalTransactionId": original or "2000000000000001",
            "bundleId": bundle,
            "productId": product,
            "purchaseDate": now_ms,
            "signedDate": signed_ms,
            "type": "Auto-Renewable Subscription",
            "environment": environment,
            **extra,
        }
        if expires_in_s is not None:
            payload["expiresDate"] = now_ms + int(expires_in_s * 1000)
        if revoked:
            payload["revocationDate"] = now_ms - 1000
        if app_account_token is not None:
            payload["appAccountToken"] = app_account_token
        return jwt.encode(
            payload,
            key or self.leaf_key,
            algorithm="ES256",
            headers={"x5c": x5c if x5c is not None else self.x5c()},
        )
