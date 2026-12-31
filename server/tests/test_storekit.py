"""StoreKit 2 signed transaction verification (COCH-45). No database, no network."""

import base64
import hashlib
import json
from datetime import UTC, datetime, timedelta

import jwt
import pytest
from cryptography import x509
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.serialization import Encoding
from storekit_fake import BUNDLE, MONTHLY, FakeAppStore

from coachw.billing.storekit import (
    APPLE_ROOT_CA_G3_PEM,
    StoreKitVerifier,
    TransactionInvalid,
)

G3_SHA256 = "63343abfb89a6a03ebb57e9b3f5fa7be7c4f5c756f3017b3a8c488c3653e9179"


@pytest.fixture(scope="module")
def store() -> FakeAppStore:
    return FakeAppStore.create()


@pytest.fixture
def verifier(store) -> StoreKitVerifier:
    return StoreKitVerifier(root_pem=store.root_pem)


def test_the_pinned_root_is_apple_root_ca_g3():
    cert = x509.load_pem_x509_certificate(APPLE_ROOT_CA_G3_PEM)
    assert hashlib.sha256(cert.public_bytes(Encoding.DER)).hexdigest() == G3_SHA256
    assert "Apple Root CA - G3" in cert.subject.rfc4514_string()


def test_a_signed_transaction_verifies(store, verifier):
    txn = verifier.verify(store.sign(original="2000000000000042", app_account_token=None))
    assert txn.bundle_id == BUNDLE and txn.product_id == MONTHLY
    assert txn.original_transaction_id == "2000000000000042"
    assert txn.expires_at is not None and txn.revoked_at is None
    assert txn.environment == "Production"


def test_production_trusts_only_apple_root(store):
    # the default verifier is pinned to Apple Root CA - G3: a self-made chain never passes
    with pytest.raises(TransactionInvalid, match="pinned Apple root"):
        StoreKitVerifier().verify(store.sign())


def test_another_root_is_refused(store):
    other = FakeAppStore.create()
    with pytest.raises(TransactionInvalid, match="pinned Apple root"):
        StoreKitVerifier(root_pem=store.root_pem).verify(other.sign())


def test_a_copied_root_with_a_forged_intermediate_is_refused(store, verifier):
    # the real root in x5c, but an intermediate the attacker signed: the chain breaks
    forged = FakeAppStore.create()
    x5c = forged.x5c()
    x5c[2] = store.x5c()[2]
    with pytest.raises(TransactionInvalid, match="chain does not verify"):
        verifier.verify(forged.sign(x5c=x5c))


def test_a_tampered_payload_fails_the_signature(store, verifier):
    head, payload, sig = store.sign(product=MONTHLY).split(".")
    claims = json.loads(base64.urlsafe_b64decode(payload + "=="))
    claims["productId"] = "com.earayu.coachw.pro.lifetime"
    claims["expiresDate"] = 99999999999999
    forged = base64.urlsafe_b64encode(json.dumps(claims).encode()).rstrip(b"=").decode()
    with pytest.raises(TransactionInvalid, match="signature"):
        verifier.verify(f"{head}.{forged}.{sig}")


def test_signed_by_a_key_outside_the_chain_is_refused(store, verifier):
    stranger = ec.generate_private_key(ec.SECP256R1())
    with pytest.raises(TransactionInvalid, match="signature"):
        verifier.verify(store.sign(key=stranger))


@pytest.mark.parametrize(
    "build, match",
    [
        pytest.param(lambda: FakeAppStore.create(leaf_marker=False), "App Store", id="no-leaf-oid"),
        pytest.param(
            lambda: FakeAppStore.create(intermediate_marker=False), "App Store", id="no-wwdr-oid"
        ),
        pytest.param(lambda: FakeAppStore.create(leaf_expired=True), "validity", id="expired"),
    ],
)
def test_certificates_must_be_apples_kind_and_current(build, match):
    s = build()
    with pytest.raises(TransactionInvalid, match=match):
        StoreKitVerifier(root_pem=s.root_pem).verify(s.sign())


def test_unsigned_and_malformed_inputs_are_refused(store, verifier):
    payload = {"bundleId": BUNDLE, "productId": MONTHLY, "originalTransactionId": "1"}
    unsigned = jwt.encode(payload, None, algorithm="none", headers={"x5c": store.x5c()})
    hs = jwt.encode(payload, "secret" * 8, algorithm="HS256", headers={"x5c": store.x5c()})
    for bad in (
        unsigned,
        hs,
        json.dumps(payload),
        "a.b.c",
        "",
        "x" * 20000,
        store.sign(x5c=store.x5c()[:2]),
        store.sign(x5c=["not base64!", *store.x5c()[1:]]),
    ):
        with pytest.raises(TransactionInvalid):
            verifier.verify(bad)


def test_payload_fields_are_type_checked(store, verifier):
    with pytest.raises(TransactionInvalid, match="bundleId"):
        verifier.verify(store.sign(bundle=""))
    with pytest.raises(TransactionInvalid, match="expiresDate"):
        verifier.verify(store.sign(expires_in_s=None, expiresDate="tomorrow"))


# --- certificate validity is judged at signedDate, the subscription at now ---


def rotated_store() -> FakeAppStore:
    """A leaf that signed transactions last year and has expired since."""
    now = datetime.now(UTC)
    return FakeAppStore.create(leaf_valid=(now - timedelta(days=400), now - timedelta(days=10)))


def test_a_year_subscription_restored_after_the_leaf_rotated_verifies():
    s = rotated_store()
    signed = datetime.now(UTC) - timedelta(days=200)
    txn = StoreKitVerifier(root_pem=s.root_pem).verify(
        s.sign(signed_at=signed, expires_in_s=165 * 86400)
    )
    assert txn.expires_at is not None and txn.expires_at > datetime.now(UTC)
    assert abs((txn.signed_at - signed).total_seconds()) < 1


def test_signed_outside_the_leaf_validity_is_refused():
    s = rotated_store()
    v = StoreKitVerifier(root_pem=s.root_pem)
    with pytest.raises(TransactionInvalid, match="validity"):
        v.verify(s.sign(signed_at=datetime.now(UTC) - timedelta(days=5)))  # after it expired
    with pytest.raises(TransactionInvalid, match="validity"):
        v.verify(s.sign(signed_at=datetime.now(UTC) - timedelta(days=500)))  # before it began


def test_a_signed_date_in_the_future_is_refused(store, verifier):
    with pytest.raises(TransactionInvalid, match="future"):
        verifier.verify(store.sign(signed_at=datetime.now(UTC) + timedelta(hours=1)))
    # small clock skew is fine
    verifier.verify(store.sign(signed_at=datetime.now(UTC) + timedelta(minutes=2)))


def test_without_signed_date_the_chain_is_checked_now():
    s = rotated_store()
    payload_free = s.sign(signed_at=datetime.now(UTC) - timedelta(days=200))
    head, payload, _ = payload_free.split(".")
    claims = json.loads(base64.urlsafe_b64decode(payload + "=="))
    claims.pop("signedDate")
    token = jwt.encode(claims, s.leaf_key, algorithm="ES256", headers={"x5c": s.x5c()})
    with pytest.raises(TransactionInvalid, match="validity"):
        StoreKitVerifier(root_pem=s.root_pem).verify(token)
