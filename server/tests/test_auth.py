"""Sign in with Apple, sessions, dual-mode auth and account deletion (COCH-39).

Apple is simulated with a locally generated RSA key pair served as the JWKS; every run and
memory is synthetic.
"""

import base64
import hashlib
import hmac
import json
import threading
import time
import uuid
from datetime import UTC, datetime, timedelta

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
from livekit import api

from coachw.api.app import create_app
from coachw.api.config import ApiSettings, AuthSettings
from coachw.auth.accounts import AccountStore, NewRefresh
from coachw.auth.apple import (
    APPLE_ISSUER,
    AppleKeys,
    AppleKeysUnavailable,
    AppleTokenInvalid,
    AppleVerifier,
)
from coachw.auth.session_tokens import AccessTokenInvalid, SessionTokens
from coachw.session import SessionMeta
from coachw.workouts.store import AccountGone, WorkoutStore

BUNDLE = "com.earayu.coachw"
KID = "test-kid-1"
SECRET = "x" * 48
LK_KEY, LK_SECRET = "testkey", "testsecret-testsecret-testsecret-0"
ALICE = "alice-invite-01"
BOB = "bob-invite-0002"
OWNER = str(uuid.uuid4())  # the seed athlete with 112 runs, on Alice's invite
NEIGHBOUR = str(uuid.uuid4())  # another seed athlete, on Bob's invite

ENV = {
    "LIVEKIT_API_KEY": LK_KEY,
    "LIVEKIT_API_SECRET": LK_SECRET,
    "LIVEKIT_URL": "ws://livekit:7880",
    "COACHW_INVITES": f"{ALICE}:invite-name-alice:30,{BOB}:invite-name-bob:30",
    "COACHW_SESSION_MAX_MINUTES": "60",
    "RUNNING_PAGE_ALLOWED_ATHLETE_IDS": f"{OWNER},{NEIGHBOUR}",
    "JWT_SECRET": SECRET,
    "APPLE_BUNDLE_ID": BUNDLE,
    "COACHW_ACCOUNT_DAILY_MINUTES": "20",
}

APPLE_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
OTHER_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)


def jwks(key=APPLE_KEY, kid=KID) -> dict:
    entry = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(key.public_key()))
    entry.update(kid=kid, use="sig", alg="RS256")
    return {"keys": [entry]}


def apple_token(
    sub="000123.apple-user-a",
    *,
    aud=BUNDLE,
    iss=APPLE_ISSUER,
    exp_in=600,
    key=APPLE_KEY,
    kid=KID,
    **extra,
) -> str:
    now = int(time.time())
    claims = {"iss": iss, "aud": aud, "sub": sub, "iat": now, "exp": now + exp_in, **extra}
    return jwt.encode(claims, key, algorithm="RS256", headers={"kid": kid})


class FakeApple:
    """Apple's JWKS endpoint: counts fetches, can go down."""

    def __init__(self, keys=None) -> None:
        self.keys = keys or jwks()
        self.fetches = 0
        self.down = False

    def __call__(self) -> dict:
        self.fetches += 1
        if self.down:
            raise OSError("unreachable")
        return self.keys


class Clock:
    def __init__(self) -> None:
        self.now = time.time() // 86400 * 86400 + 4 * 3600  # noon in Asia/Shanghai

    def __call__(self) -> float:
        return self.now


# --- Apple identity token verification (no database) ---


@pytest.fixture
def verifier() -> AppleVerifier:
    return AppleVerifier(AppleKeys(FakeApple()), BUNDLE)


def test_a_valid_apple_token_verifies(verifier):
    identity = verifier.verify(apple_token(email="abc@privaterelay.appleid.com"))
    assert identity.sub == "000123.apple-user-a"
    assert identity.email == "abc@privaterelay.appleid.com"


@pytest.mark.parametrize(
    "token",
    [
        pytest.param(apple_token(exp_in=-3600), id="expired"),
        pytest.param(apple_token(aud="com.someone.else"), id="wrong-aud"),
        pytest.param(apple_token(iss="https://evil.example.com"), id="wrong-iss"),
        pytest.param(apple_token(key=OTHER_KEY), id="signed-by-another-key"),
        pytest.param("not-a-jwt", id="garbage"),
    ],
)
def test_bad_apple_tokens_are_rejected(verifier, token):
    with pytest.raises(AppleTokenInvalid):
        verifier.verify(token)


def test_a_tampered_payload_fails_the_signature(verifier):
    head, payload, sig = apple_token().split(".")
    claims = json.loads(base64.urlsafe_b64decode(payload + "=="))
    claims["sub"] = "000999.someone-else"
    forged = base64.urlsafe_b64encode(json.dumps(claims).encode()).rstrip(b"=").decode()
    with pytest.raises(AppleTokenInvalid):
        verifier.verify(f"{head}.{forged}.{sig}")


def test_unsigned_and_symmetric_tokens_are_rejected(verifier):
    claims = jwt.decode(apple_token(), options={"verify_signature": False})
    unsigned = jwt.encode(claims, None, algorithm="none", headers={"kid": KID})
    with pytest.raises(AppleTokenInvalid):
        verifier.verify(unsigned)
    # HS256 "signed" with the public key: the classic algorithm confusion attack, built by hand
    # because PyJWT itself refuses to sign with a public key
    from cryptography.hazmat.primitives import serialization

    pem = APPLE_KEY.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
    )

    def b64(raw: bytes) -> str:
        return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()

    signing = b64(json.dumps({"alg": "HS256", "kid": KID}).encode()) + "."
    signing += b64(json.dumps(claims).encode())
    sig = hmac.new(pem, signing.encode(), hashlib.sha256).digest()
    with pytest.raises(AppleTokenInvalid):
        verifier.verify(f"{signing}.{b64(sig)}")


def test_missing_claims_are_rejected(verifier):
    now = int(time.time())
    token = jwt.encode(
        {"iss": APPLE_ISSUER, "aud": BUNDLE, "iat": now, "exp": now + 60},  # no sub
        APPLE_KEY,
        algorithm="RS256",
        headers={"kid": KID},
    )
    with pytest.raises(AppleTokenInvalid):
        verifier.verify(token)


def test_the_nonce_must_match_when_sent(verifier):
    raw = "a-random-nonce"
    token = apple_token(nonce=hashlib.sha256(raw.encode()).hexdigest())
    assert verifier.verify(token, raw).sub
    with pytest.raises(AppleTokenInvalid):
        verifier.verify(token, "another-nonce")
    with pytest.raises(AppleTokenInvalid):
        verifier.verify(apple_token(), raw)  # nonce expected but absent


def test_keys_are_cached_and_unknown_kids_refresh_at_most_once_a_minute():
    apple, clock = FakeApple(), Clock()
    verifier = AppleVerifier(AppleKeys(apple, clock=clock), BUNDLE)
    for _ in range(3):
        verifier.verify(apple_token())
    assert apple.fetches == 1
    for _ in range(5):  # forged kids cannot make us hammer Apple
        with pytest.raises(AppleTokenInvalid):
            verifier.verify(apple_token(kid="nope"))
    assert apple.fetches == 1
    # Apple rotates: a new kid is picked up on the next allowed refresh
    apple.keys = {"keys": jwks()["keys"] + jwks(OTHER_KEY, "kid-2")["keys"]}
    clock.now += 61
    assert verifier.verify(apple_token(key=OTHER_KEY, kid="kid-2")).sub
    assert apple.fetches == 2
    # after the hour the keys are refetched
    clock.now += 3600
    verifier.verify(apple_token())
    assert apple.fetches == 3


def test_apple_down_uses_cached_keys_and_without_any_is_unavailable():
    apple, clock = FakeApple(), Clock()
    verifier = AppleVerifier(AppleKeys(apple, clock=clock), BUNDLE)
    verifier.verify(apple_token())
    apple.down = True
    clock.now += 7200
    assert verifier.verify(apple_token()).sub  # stale but still Apple's keys

    cold = FakeApple()
    cold.down = True
    with pytest.raises(AppleKeysUnavailable):
        AppleVerifier(AppleKeys(cold), BUNDLE).verify(apple_token())


# --- our session tokens and settings ---


def test_session_tokens_refuse_weak_secrets_and_check_expiry():
    with pytest.raises(ValueError):
        SessionTokens("short")
    clock = Clock()
    tokens = SessionTokens(SECRET, access_ttl_s=900, clock=clock)
    user = str(uuid.uuid4())
    issued = tokens.access(user)
    assert tokens.read_access(issued.token) == user
    with pytest.raises(AccessTokenInvalid):
        SessionTokens("y" * 48, clock=clock).read_access(issued.token)
    clock.now += 901
    with pytest.raises(AccessTokenInvalid):
        tokens.read_access(issued.token)


def test_auth_settings():
    assert not AuthSettings.from_env({}).enabled
    assert AuthSettings.from_env({}).apple_bundle_id == "com.earayu.coachw"
    with pytest.raises(ValueError, match="JWT_SECRET"):
        AuthSettings.from_env({"JWT_SECRET": "too-short"})
    assert AuthSettings.from_env({"JWT_SECRET": SECRET}).enabled


# --- the API, with PostgreSQL ---


class Coaches:
    async def __call__(self, room: str) -> bool:
        return True


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def apple() -> FakeApple:
    return FakeApple()


@pytest.fixture
def client(database, clock, apple) -> TestClient:
    app = create_app(
        ApiSettings.from_env(ENV),
        clock=clock,
        has_coach=Coaches(),
        database=database,
        apple_keys=AppleKeys(apple),
    )
    return TestClient(app)


def run(n: int) -> dict:
    day = 1 + n % 28
    month = 1 + (n // 28) % 12
    return {
        "id": f"synthetic-run-{n}",
        "name": "Outdoor Run",
        "start": f"2026-{month:02d}-{day:02d} 06:00:00 +0800",
        "end": f"2026-{month:02d}-{day:02d} 06:30:00 +0800",
        "duration": 1800,
        "distance": {"qty": 5.0, "units": "km"},
    }


def seed(client, athlete=OWNER, code=ALICE, runs=112, first=0):
    """Upload runs the way the installed app does (invite code + athlete id), 50 per request."""
    batch = [run(first + i) for i in range(runs)]
    for i in range(0, len(batch), 50):
        r = client.post(
            "/v1/running-page/workouts",
            json={"invite_code": code, "athlete_id": athlete, "workouts": batch[i : i + 50]},
        )
        assert r.status_code == 200, r.text


def sign_in(client, sub="000123.apple-user-a", status=200, **body):
    r = client.post("/v1/auth/apple", json={"identity_token": apple_token(sub), **body})
    assert r.status_code == status, r.text
    return r.json()


def bearer(session: dict) -> dict:
    return {"Authorization": f"Bearer {session['access_token']}"}


def invite_headers(athlete=OWNER, code=ALICE) -> dict:
    return {"X-Invite-Code": code, "X-Athlete-Id": athlete}


def runs_in_dashboard(client, headers) -> int:
    r = client.get("/v1/me/dashboard", headers=headers)
    assert r.status_code == 200, r.text
    return len(r.json()["runs"])


def count(database, table: str, where: str = "TRUE", params=()) -> int:
    with database.connection() as conn:
        return conn.execute(f"SELECT count(*) AS n FROM {table} WHERE {where}", params).fetchone()[
            "n"
        ]


def add_memory(database, athlete: str, content: str) -> None:
    with database.connection() as conn:
        conn.execute(
            "INSERT INTO coach_memories (user_id, kind, content)"
            " SELECT id, 'goal', %s FROM users WHERE athlete_id = %s",
            (content, athlete),
        )


def test_a_new_runner_signs_up_without_an_invite(client, database):
    first = sign_in(client, display_name="  New   Runner ")
    assert first["created"] and not first["claimed"]
    assert first["token_type"] == "Bearer" and first["expires_in"] == 900
    user = first["user"]
    assert user["is_public"] is False and user["privacy_trim_m"] == 200
    assert user["handle"].startswith("runner-") and user["display_name"] == "New Runner"
    assert user["subscription_tier"] == "free"
    uuid.UUID(user["athlete_id"])  # a server-made athlete id
    assert "apple" not in json.dumps(first) and "000123" not in json.dumps(first)

    me = client.get("/v1/me/profile", headers=bearer(first))
    assert me.status_code == 200 and me.json()["handle"] == user["handle"]

    again = sign_in(client)  # same Apple ID: the same account, idempotent
    assert not again["created"] and again["user"]["athlete_id"] == user["athlete_id"]
    assert count(database, "users") == 1


def test_the_email_is_stored_privately(client, database):
    r = client.post(
        "/v1/auth/apple",
        json={"identity_token": apple_token(email="x1@privaterelay.appleid.com")},
    )
    assert r.status_code == 200 and "privaterelay" not in r.text
    assert count(database, "users", "email = %s", ("x1@privaterelay.appleid.com",)) == 1


def test_invalid_apple_tokens_get_401(client, database):
    for token in (apple_token(exp_in=-3600), apple_token(aud="other"), apple_token(key=OTHER_KEY)):
        r = client.post("/v1/auth/apple", json={"identity_token": token})
        assert r.status_code == 401 and token not in r.text
    assert count(database, "users") == 0


def test_a_seed_runner_claims_their_112_runs(client, database):
    seed(client)
    add_memory(database, OWNER, "sub-50 10k")
    assert runs_in_dashboard(client, invite_headers()) == 112

    session = sign_in(client, invite_code=ALICE, athlete_id=OWNER)
    assert session["claimed"] and not session["created"]
    assert session["user"]["athlete_id"] == OWNER
    assert runs_in_dashboard(client, bearer(session)) == 112
    assert count(database, "users") == 1 and count(database, "coach_memories") == 1

    # the installed build keeps working with its invite code until the new app replaces it
    assert runs_in_dashboard(client, invite_headers()) == 112
    # and signing in again later needs no claim
    assert sign_in(client)["user"]["athlete_id"] == OWNER


def test_cross_account_claims_are_refused(client, database):
    seed(client)
    seed(client, NEIGHBOUR, BOB, runs=3, first=500)

    # someone else's invite code
    sign_in(client, "000777.attacker", status=403, invite_code=BOB, athlete_id=OWNER)
    # an invite code that does not exist
    sign_in(client, "000777.attacker", status=403, invite_code="nope-nope-nope", athlete_id=OWNER)
    # a forged Apple token with a valid claim: nothing is bound
    r = client.post(
        "/v1/auth/apple",
        json={
            "identity_token": apple_token("000777.attacker", key=OTHER_KEY),
            "invite_code": ALICE,
            "athlete_id": OWNER,
        },
    )
    assert r.status_code == 401
    assert count(database, "users", "apple_sub IS NOT NULL") == 0

    # the owner claims; afterwards nobody else can, even with the right invite code
    sign_in(client, invite_code=ALICE, athlete_id=OWNER)
    sign_in(client, "000777.attacker", status=403, invite_code=ALICE, athlete_id=OWNER)
    # an Apple ID that already has an account cannot take over a second athlete
    sign_in(client, status=409, invite_code=BOB, athlete_id=NEIGHBOUR)
    assert count(database, "users", "apple_sub IS NOT NULL") == 1
    assert runs_in_dashboard(client, invite_headers(NEIGHBOUR, BOB)) == 3


def test_half_a_claim_is_rejected(client):
    sign_in(client, status=422, invite_code=ALICE)
    sign_in(client, status=422, invite_code=ALICE, athlete_id="not-a-uuid")


def test_an_apple_only_account_is_not_reachable_by_invite(client):
    session = sign_in(client)
    athlete = session["user"]["athlete_id"]
    r = client.get("/v1/me/profile", headers=invite_headers(athlete, ALICE))
    assert r.status_code == 403


def test_bearer_and_invite_work_side_by_side(client, database):
    seed(client)
    session = sign_in(client, invite_code=ALICE, athlete_id=OWNER)
    seed(client, NEIGHBOUR, BOB, runs=2, first=900)

    # profile via Bearer, read back via invite: the same row
    r = client.patch("/v1/me/profile", headers=bearer(session), json={"display_name": "Owner"})
    assert r.status_code == 200, r.text
    assert client.get("/v1/me/profile", headers=invite_headers()).json()["display_name"] == "Owner"

    # Bearer wins over headers: a neighbour's athlete id next to the token is ignored
    mixed = {**bearer(session), **invite_headers(NEIGHBOUR, BOB)}
    assert runs_in_dashboard(client, mixed) == 112
    assert runs_in_dashboard(client, invite_headers(NEIGHBOUR, BOB)) == 2

    # an invalid token is never swapped for the invite headers next to it
    bad = {"Authorization": "Bearer nope", **invite_headers()}
    assert client.get("/v1/me/profile", headers=bad).status_code == 401


def test_bearer_uploads_runs_to_the_account_only(client, database):
    session = sign_in(client, invite_code=ALICE, athlete_id=OWNER)
    r = client.post(
        "/v1/running-page/workouts",
        headers=bearer(session),
        # a body athlete id (even a neighbour's) is ignored next to a token
        json={"athlete_id": NEIGHBOUR, "invite_code": BOB, "workouts": [run(1), run(2)]},
    )
    assert r.status_code == 200, r.text
    assert r.json()["created"] == 2
    assert runs_in_dashboard(client, bearer(session)) == 2
    assert count(database, "users", "athlete_id = %s", (NEIGHBOUR,)) == 0

    # an account outside the running_page allowlist stores its runs but never publishes them
    other = sign_in(client, "000555.another")
    r = client.post("/v1/running-page/workouts", headers=bearer(other), json={"workouts": [run(3)]})
    assert r.status_code == 200, r.text
    assert r.json()["created"] == 1 and r.json()["sync_requested"] is False
    assert runs_in_dashboard(client, bearer(other)) == 1
    assert runs_in_dashboard(client, bearer(session)) == 2


def verify(token: str) -> api.access_token.Claims:
    return api.TokenVerifier(LK_KEY, LK_SECRET).verify(token)


def test_bearer_gets_a_coach_session(client, database):
    seed(client)
    claimed = sign_in(client, invite_code=ALICE, athlete_id=OWNER)
    r = client.post("/v1/session", headers=bearer(claimed), json={})
    assert r.status_code == 200, r.text
    meta = SessionMeta.from_json(verify(r.json()["token"]).metadata)
    assert meta.athlete_id == OWNER and meta.user_id  # the coach gets the runner's memory
    # the claimed account keeps its invite's daily minutes (30), shared with the old app
    assert r.json()["max_session_s"] == 30 * 60
    old_app = client.post("/v1/session", json={"invite_code": ALICE, "athlete_id": OWNER})
    assert old_app.status_code == 200 and old_app.json()["room"] == r.json()["room"]

    fresh = sign_in(client, "000555.another")
    r = client.post(
        "/v1/session", headers=bearer(fresh), json={"invite_code": BOB, "athlete_id": NEIGHBOUR}
    )
    assert r.status_code == 200, r.text
    meta = SessionMeta.from_json(verify(r.json()["token"]).metadata)
    assert meta.athlete_id == fresh["user"]["athlete_id"] and meta.user_id
    assert r.json()["max_session_s"] == 20 * 60  # COACHW_ACCOUNT_DAILY_MINUTES

    assert client.post("/v1/providers", headers=bearer(fresh), json={}).status_code == 200
    assert client.post("/v1/providers", json={}).status_code == 401
    assert client.post("/v1/providers", json={"invite_code": ALICE}).status_code == 200


def test_access_tokens_expire(client, clock):
    session = sign_in(client)
    clock.now += 901
    r = client.get("/v1/me/profile", headers=bearer(session))
    assert r.status_code == 401


def test_refresh_rotates_and_a_reused_token_ends_every_session(client):
    session = sign_in(client)
    r = client.post("/v1/auth/refresh", json={"refresh_token": session["refresh_token"]})
    assert r.status_code == 200, r.text
    second = r.json()
    assert second["refresh_token"] != session["refresh_token"]
    assert client.get("/v1/me/profile", headers=bearer(second)).status_code == 200

    # the old refresh token replayed: refused, and the family it belonged to is revoked
    replay = client.post("/v1/auth/refresh", json={"refresh_token": session["refresh_token"]})
    assert replay.status_code == 401
    r = client.post("/v1/auth/refresh", json={"refresh_token": second["refresh_token"]})
    assert r.status_code == 401


def test_logout_and_expiry_end_the_refresh_token(client, clock):
    session = sign_in(client)
    assert (
        client.post("/v1/auth/logout", json={"refresh_token": session["refresh_token"]}).status_code
        == 204
    )
    assert (
        client.post("/v1/auth/logout", json={"refresh_token": session["refresh_token"]}).status_code
        == 204
    )
    r = client.post("/v1/auth/refresh", json={"refresh_token": session["refresh_token"]})
    assert r.status_code == 401

    later = sign_in(client)
    clock.now += 61 * 86400
    r = client.post("/v1/auth/refresh", json={"refresh_token": later["refresh_token"]})
    assert r.status_code == 401
    assert client.post("/v1/auth/refresh", json={"refresh_token": "made-up"}).status_code == 401


def test_delete_me_removes_everything_of_the_account_only(client, database):
    seed(client)
    seed(client, NEIGHBOUR, BOB, runs=5, first=300)
    add_memory(database, OWNER, "owner goal")
    add_memory(database, NEIGHBOUR, "neighbour goal")
    session = sign_in(client, invite_code=ALICE, athlete_id=OWNER)
    r = client.patch(
        "/v1/me/profile", headers=bearer(session), json={"handle": "owner", "is_public": True}
    )
    assert r.status_code == 200
    neighbour = sign_in(client, "000888.neighbour", invite_code=BOB, athlete_id=NEIGHBOUR)
    assert client.get("/v1/u/owner/dashboard").status_code == 200

    # an invite code alone cannot delete an account
    assert client.delete("/v1/me", headers=invite_headers()).status_code == 401

    assert client.delete("/v1/me", headers=bearer(session)).status_code == 204
    assert client.get("/v1/u/owner/dashboard").status_code == 404
    assert count(database, "users", "athlete_id = %s", (OWNER,)) == 0
    owner_rows = "user_id NOT IN (SELECT id FROM users)"
    for table in ("workouts", "coach_memories", "refresh_tokens"):
        assert count(database, table, owner_rows) == 0
    assert count(database, "workouts") == 5
    assert count(database, "coach_memories") == 1
    assert count(database, "refresh_tokens") == 1

    # idempotent, and the deleted account's tokens are dead
    assert client.delete("/v1/me", headers=bearer(session)).status_code == 204
    assert client.get("/v1/me/profile", headers=bearer(session)).status_code == 401
    r = client.post("/v1/auth/refresh", json={"refresh_token": session["refresh_token"]})
    assert r.status_code == 401

    # the neighbour is untouched
    assert runs_in_dashboard(client, bearer(neighbour)) == 5
    assert runs_in_dashboard(client, invite_headers(NEIGHBOUR, BOB)) == 5


def test_delete_me_also_erases_the_voice_coachs_files(database, clock, apple, tmp_path):
    from coachw.agent.memory import AthleteMemory
    from coachw.agent.transcript import Transcript

    c = TestClient(
        create_app(
            ApiSettings.from_env(ENV | {"COACHW_TRANSCRIPT_DIR": str(tmp_path)}),
            clock=clock,
            has_coach=Coaches(),
            database=database,
            apple_keys=AppleKeys(apple),
        )
    )
    session = sign_in(c, invite_code=ALICE, athlete_id=OWNER)
    mine = Transcript(tmp_path, room="r-owner", athlete_id=OWNER)
    mine.add("user", "帮我记住我想跑半马")
    theirs = Transcript(tmp_path, room="r-neighbour", athlete_id=NEIGHBOUR)
    theirs.add("user", "今天轻松跑")
    AthleteMemory(tmp_path, OWNER).note_feedback("加个按钮")

    assert c.delete("/v1/me", headers=bearer(session)).status_code == 204
    assert not mine.path.exists()
    assert theirs.path.exists()
    assert OWNER not in "".join(
        p.read_text(encoding="utf-8") for p in (tmp_path / "feedback").glob("*.jsonl")
    )


def test_without_jwt_secret_sign_in_is_503_and_invites_still_work(database):
    env = {k: v for k, v in ENV.items() if k != "JWT_SECRET"}
    c = TestClient(create_app(ApiSettings.from_env(env), database=database))
    r = c.post("/v1/auth/apple", json={"identity_token": apple_token()})
    assert r.status_code == 503
    assert c.post("/v1/auth/refresh", json={"refresh_token": "x"}).status_code == 503
    assert c.delete("/v1/me", headers={"Authorization": "Bearer x"}).status_code == 503
    seed(c, runs=2)
    assert runs_in_dashboard(c, invite_headers()) == 2


# --- review fixes (COCH-40): races with deletion and parallel sign-ins ---

ALICE_NAME = "invite-name-alice"


def wait_for_lock_waiter(database, timeout_s: float = 5.0) -> None:
    """Block until some other session of this database is waiting on a row lock."""
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        with database.connection() as conn:
            n = conn.execute(
                "SELECT count(*) AS n FROM pg_stat_activity"
                " WHERE datname = current_database() AND wait_event_type = 'Lock'"
            ).fetchone()["n"]
        if n:
            return
        time.sleep(0.02)
    raise AssertionError("nobody started waiting on the lock")


def in_thread(fn, *args, **kwargs):
    """Run fn in a thread; returns (thread, box) where box gets 'result' or 'error'."""
    box: dict = {}

    def target():
        try:
            box["result"] = fn(*args, **kwargs)
        except Exception as e:  # handed back to the test
            box["error"] = e

    thread = threading.Thread(target=target)
    thread.start()
    return thread, box


def test_a_bearer_write_racing_delete_never_brings_the_account_back(client, database, monkeypatch):
    seed(client, runs=3)
    session = sign_in(client, invite_code=ALICE, athlete_id=OWNER)
    r = client.patch(
        "/v1/me/profile", headers=bearer(session), json={"handle": "owner", "is_public": True}
    )
    assert r.status_code == 200

    # The request was authenticated just before the account was deleted: freeze the lookup
    # so the write itself runs after DELETE /v1/me returned 204.
    stale = AccountStore(database).by_id(_user_id(database))
    assert stale is not None
    assert client.delete("/v1/me", headers=bearer(session)).status_code == 204
    monkeypatch.setattr(AccountStore, "by_id", lambda self, user_id: stale)

    r = client.patch("/v1/me/profile", headers=bearer(session), json={"display_name": "Back"})
    assert r.status_code == 401
    r = client.post(
        "/v1/running-page/workouts", headers=bearer(session), json={"workouts": [run(1)]}
    )
    assert r.status_code == 401
    assert client.get("/v1/me/dashboard", headers=bearer(session)).status_code == 401
    assert count(database, "users") == 0 and count(database, "workouts") == 0
    assert client.get("/v1/u/owner/dashboard").status_code == 404


def _user_id(database, athlete=OWNER) -> str:
    with database.connection() as conn:
        row = conn.execute("SELECT id FROM users WHERE athlete_id = %s", (athlete,)).fetchone()
    return str(row["id"])


def test_store_writes_by_user_id_never_create_a_row(database):
    store, accounts = WorkoutStore(database), AccountStore(database)
    signed = accounts.sign_in_with_apple("000123.x", claim=(OWNER, ALICE_NAME))
    user_id = signed.account.user_id
    assert accounts.delete(user_id)
    with pytest.raises(AccountGone):
        store.update_profile(OWNER, ALICE_NAME, {"is_public": True}, user_id=user_id)
    with pytest.raises(AccountGone):
        store.merge(OWNER, ALICE_NAME, [run(1)], user_id=user_id)
    with pytest.raises(AccountGone):
        store.profile(OWNER, ALICE_NAME, user_id=user_id)
    assert count(database, "users") == 0
    # the installed app's invite path may still create its row on first write, as before
    store.merge(OWNER, ALICE_NAME, [run(1)])
    assert count(database, "users") == 1


def test_signing_in_on_a_second_device_keeps_the_first_and_replay_detection(client):
    phone = sign_in(client)
    ipad = sign_in(client)  # a second sign-in of the same Apple ID
    r = client.post("/v1/auth/refresh", json={"refresh_token": phone["refresh_token"]})
    assert r.status_code == 200, r.text  # the first device was not signed out
    phone = r.json()

    # rotate the iPad, then sign in once more: the revoked iPad token must still be known
    r = client.post("/v1/auth/refresh", json={"refresh_token": ipad["refresh_token"]})
    assert r.status_code == 200
    ipad_new = r.json()
    third = sign_in(client)
    replay = client.post("/v1/auth/refresh", json={"refresh_token": ipad["refresh_token"]})
    assert replay.status_code == 401
    # the replay revoked the whole family, including the sessions issued after it
    for token in (ipad_new, phone, third):
        r = client.post("/v1/auth/refresh", json={"refresh_token": token["refresh_token"]})
        assert r.status_code == 401


def test_refresh_cleanup_uses_now_not_the_new_expiry(database):
    accounts = AccountStore(database)
    now = datetime.now(UTC)
    first = NewRefresh("hash-1", now + timedelta(days=60), now)
    user = accounts.sign_in_with_apple("000123.x", refresh=first).account.user_id
    accounts.revoke_refresh("hash-1", now)
    accounts.sign_in_with_apple(
        "000123.x", refresh=NewRefresh("hash-2", now + timedelta(days=60), now)
    )
    assert count(database, "refresh_tokens", "user_id = %s", (user,)) == 2
    # long-dead tokens do go: expired, or revoked more than 30 days ago
    later = now + timedelta(days=61)
    accounts.sign_in_with_apple(
        "000123.x", refresh=NewRefresh("hash-3", later + timedelta(days=60), later)
    )
    assert count(database, "refresh_tokens", "user_id = %s", (user,)) == 1


def test_parallel_first_sign_ins_of_one_apple_id_claiming_one_athlete(client, database):
    seed(client, runs=2)
    accounts = AccountStore(database)
    sub = "000123.apple-user-a"
    with database.connection() as blocker:
        # hold the athlete's row like the winning request does while it binds the Apple ID
        blocker.execute("SELECT id FROM users WHERE athlete_id = %s FOR UPDATE", (OWNER,))
        thread, box = in_thread(accounts.sign_in_with_apple, sub, claim=(OWNER, ALICE_NAME))
        wait_for_lock_waiter(database)
        blocker.execute("UPDATE users SET apple_sub = %s WHERE athlete_id = %s", (sub, OWNER))
    thread.join(10)
    assert "error" not in box, box.get("error")
    result = box["result"]
    assert result.account.athlete_id == OWNER and not result.created
    assert count(database, "users") == 1


def test_sign_in_racing_delete_stores_its_session_atomically(client, database):
    accounts = AccountStore(database)
    sub = "000123.apple-user-a"
    first = accounts.sign_in_with_apple(sub)
    old_user = first.account.user_id
    now = datetime.now(UTC)
    with database.connection() as deleter:
        deleter.execute("SELECT id FROM users WHERE id = %s FOR UPDATE", (old_user,))
        thread, box = in_thread(
            accounts.sign_in_with_apple,
            sub,
            refresh=NewRefresh("hash-race", now + timedelta(days=60), now),
        )
        wait_for_lock_waiter(database)
        deleter.execute("DELETE FROM users WHERE id = %s", (old_user,))
    thread.join(10)
    assert "error" not in box, box.get("error")  # no ForeignKeyViolation / 500
    result = box["result"]
    assert result.account.user_id != old_user and result.created
    assert (
        count(
            database,
            "refresh_tokens",
            "token_hash = %s AND user_id = %s",
            ("hash-race", result.account.user_id),
        )
        == 1
    )
    # over the API, a sign-in returns a refresh token that works
    session = sign_in(client)
    r = client.post("/v1/auth/refresh", json={"refresh_token": session["refresh_token"]})
    assert r.status_code == 200
