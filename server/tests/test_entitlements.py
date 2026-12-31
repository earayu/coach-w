"""Free / invite / Pro voice minutes, StoreKit 2 subscriptions and the persisted daily ledger
(COCH-45). Apple and the App Store are simulated; every run is synthetic."""

import base64
import hashlib
import json
import uuid
from datetime import date, datetime, timedelta

import psycopg
import pytest
from fastapi.testclient import TestClient
from livekit import api
from storekit_fake import BUNDLE, MONTHLY, YEARLY, FakeAppStore
from test_auth import FakeApple, apple_token

from coachw.api.app import create_app
from coachw.api.config import ApiSettings
from coachw.api.voice_usage import VoiceUsageStore, VoiceUsageWriter
from coachw.auth.apple import AppleKeys
from coachw.billing.entitlements import BillingSettings
from coachw.billing.storekit import StoreKitVerifier

LK_KEY, LK_SECRET = "testkey", "testsecret-testsecret-testsecret-0"
ALICE = "alice-invite-01"  # 30 min/day
BOB = "bob-invite-0002"  # 30 min/day
CAROL = "carol-invite-03"  # 300 min/day: more than Pro
OWNER = str(uuid.uuid4())

ENV = {
    "LIVEKIT_API_KEY": LK_KEY,
    "LIVEKIT_API_SECRET": LK_SECRET,
    "LIVEKIT_URL": "ws://livekit:7880",
    "COACHW_INVITES": f"{ALICE}:n-alice:30,{BOB}:n-bob:30,{CAROL}:n-carol:300",
    # long enough that max_session_s shows the whole daily allowance
    "COACHW_SESSION_MAX_MINUTES": "400",
    "RUNNING_PAGE_ALLOWED_ATHLETE_IDS": OWNER,
    "JWT_SECRET": "x" * 48,
    "APPLE_BUNDLE_ID": BUNDLE,
}


class Clock:
    def __init__(self) -> None:
        self.now = datetime.now().timestamp() // 86400 * 86400 + 4 * 3600  # noon in Shanghai

    def __call__(self) -> float:
        return self.now


class Coaches:
    async def __call__(self, room: str) -> bool:
        return True


@pytest.fixture(scope="module")
def appstore() -> FakeAppStore:
    return FakeAppStore.create()


@pytest.fixture
def clock() -> Clock:
    return Clock()


def make_app(database, clock, appstore, **env):
    return create_app(
        ApiSettings.from_env({**ENV, **env}),
        clock=clock,
        has_coach=Coaches(),
        database=database,
        apple_keys=AppleKeys(FakeApple()),
        storekit=StoreKitVerifier(root_pem=appstore.root_pem),
    )


@pytest.fixture
def client(database, clock, appstore) -> TestClient:
    return TestClient(make_app(database, clock, appstore))


def sign_in(client, sub="000123.runner-a", **body) -> dict:
    r = client.post("/v1/auth/apple", json={"identity_token": apple_token(sub), **body})
    assert r.status_code == 200, r.text
    return r.json()


def bearer(session: dict) -> dict:
    return {"Authorization": f"Bearer {session['access_token']}"}


def invite(code=ALICE, athlete=OWNER) -> dict:
    return {"X-Invite-Code": code, "X-Athlete-Id": athlete}


def entitlement(client, headers) -> dict:
    r = client.get("/v1/me/entitlement", headers=headers)
    assert r.status_code == 200, r.text
    return r.json()


def buy(client, session, jws, status=200) -> dict:
    r = client.post(
        "/v1/me/subscription/apple", headers=bearer(session), json={"signed_transaction": jws}
    )
    assert r.status_code == status, r.text
    assert jws not in r.text
    return r.json()


def session_minutes(client, headers=None, body=None) -> float:
    r = client.post("/v1/session", headers=headers or {}, json=body or {})
    assert r.status_code == 200, r.text
    return r.json()["max_session_s"] / 60


def webhook(client, event: str, room: str, identity: str) -> None:
    body = json.dumps(
        {"event": event, "room": {"name": room}, "participant": {"identity": identity}}
    )
    auth = (
        api.AccessToken(LK_KEY, LK_SECRET)
        .with_sha256(base64.b64encode(hashlib.sha256(body.encode()).digest()).decode())
        .to_jwt()
    )
    r = client.post(
        "/livekit/webhook",
        content=body,
        headers={"Authorization": auth, "Content-Type": "application/webhook+json"},
    )
    assert r.status_code == 204


def rows(database, sql: str, params=()) -> list[dict]:
    with database.connection() as conn:
        return conn.execute(sql, params).fetchall()


# --- the contract ---


def test_a_new_account_gets_the_free_daily_minutes(client):
    me = sign_in(client)
    assert entitlement(client, bearer(me)) == {
        "plan": "free",
        "is_pro": False,
        "daily_voice_minutes": 15,
        "used_voice_minutes": 0.0,
        "remaining_voice_minutes": 15.0,
        "product_id": None,
        "expires_at": None,
    }
    assert session_minutes(client, bearer(me)) == 15


def test_invites_keep_their_own_minutes_and_gets_never_write(client, database):
    newcomer = str(uuid.uuid4())
    assert entitlement(client, invite(ALICE, newcomer))["daily_voice_minutes"] == 30
    assert rows(database, "SELECT id FROM users") == []
    # a seed athlete who signs in keeps the invite's allowance, not the free one
    client.post(
        "/v1/running-page/workouts",
        json={"invite_code": ALICE, "athlete_id": OWNER, "workouts": []},
    )
    claimed = sign_in(client, invite_code=ALICE, athlete_id=OWNER)
    assert entitlement(client, bearer(claimed))["daily_voice_minutes"] == 30


def test_entitlement_needs_who_is_asking(client):
    assert client.get("/v1/me/entitlement").status_code == 401
    assert client.get("/v1/me/entitlement", headers=invite("nope-nope-nope")).status_code == 401
    bad = {"Authorization": "Bearer nope", **invite()}
    assert client.get("/v1/me/entitlement", headers=bad).status_code == 401
    client.post(
        "/v1/running-page/workouts",
        json={"invite_code": ALICE, "athlete_id": OWNER, "workouts": []},
    )
    # someone else's athlete id under another invite
    assert client.get("/v1/me/entitlement", headers=invite(BOB)).status_code == 403


def test_settings_from_env():
    s = BillingSettings.from_env({})
    assert (s.free_daily_minutes, s.pro_daily_minutes) == (15, 180)
    assert s.pro_product_ids == {MONTHLY, YEARLY} and s.allow_sandbox
    s = BillingSettings.from_env(
        {
            "COACHW_FREE_DAILY_MINUTES": "10",
            "COACHW_PRO_DAILY_MINUTES": "120",
            "APPLE_PRO_PRODUCT_IDS": " a.b , c.d ",
            "APPLE_STOREKIT_ALLOW_SANDBOX": "0",
        }
    )
    assert (s.free_daily_minutes, s.pro_daily_minutes) == (10, 120)
    assert s.pro_product_ids == {"a.b", "c.d"} and not s.allow_sandbox
    # the COCH-39 name still works when the new one is unset
    assert BillingSettings.from_env({"COACHW_ACCOUNT_DAILY_MINUTES": "20"}).free_daily_minutes == 20
    with pytest.raises(ValueError, match="COACHW_PRO_DAILY_MINUTES"):
        BillingSettings.from_env({"COACHW_PRO_DAILY_MINUTES": "0"})


# --- Pro through StoreKit 2 ---


def test_buying_pro_raises_the_daily_minutes(client, appstore, database):
    me = sign_in(client)
    pro = buy(client, me, appstore.sign(product=YEARLY))
    assert pro["plan"] == "pro" and pro["is_pro"] is True
    assert pro["daily_voice_minutes"] == 180 and pro["remaining_voice_minutes"] == 180.0
    assert pro["product_id"] == YEARLY and datetime.fromisoformat(pro["expires_at"])
    assert entitlement(client, bearer(me)) == pro
    assert session_minutes(client, bearer(me)) == 180
    assert "2000000000000001" not in json.dumps(pro)  # transaction ids stay on the server
    [row] = rows(database, "SELECT plan, product_id FROM user_entitlements")
    assert row == {"plan": "pro", "product_id": YEARLY}


def test_pro_never_lowers_an_invites_allowance(client, appstore):
    client.post(
        "/v1/running-page/workouts",
        json={"invite_code": CAROL, "athlete_id": OWNER, "workouts": []},
    )
    seed = sign_in(client, invite_code=CAROL, athlete_id=OWNER)
    assert buy(client, seed, appstore.sign())["daily_voice_minutes"] == 300
    # the installed app on the same invite sees the same Pro allowance
    assert entitlement(client, invite(CAROL))["daily_voice_minutes"] == 300


def test_an_invites_pro_counts_for_the_old_app_too(client, appstore):
    client.post(
        "/v1/running-page/workouts",
        json={"invite_code": ALICE, "athlete_id": OWNER, "workouts": []},
    )
    seed = sign_in(client, invite_code=ALICE, athlete_id=OWNER)
    buy(client, seed, appstore.sign())
    assert entitlement(client, invite())["daily_voice_minutes"] == 180
    assert session_minutes(client, body={"invite_code": ALICE, "athlete_id": OWNER}) == 180


@pytest.mark.parametrize(
    "changes, detail",
    [
        ({"bundle": "com.someone.else"}, "another app"),
        ({"product": "com.earayu.coachw.tip.small"}, "not a Pro"),
        ({"expires_in_s": -3 * 86400}, "expired"),
        ({"expires_in_s": None}, "expired"),
    ],
)
def test_transactions_that_do_not_unlock_pro(client, appstore, database, changes, detail):
    me = sign_in(client)
    r = client.post(
        "/v1/me/subscription/apple",
        headers=bearer(me),
        json={"signed_transaction": appstore.sign(**changes)},
    )
    assert r.status_code == 422 and detail in r.json()["detail"]
    assert entitlement(client, bearer(me))["plan"] == "free"
    assert rows(database, "SELECT * FROM user_entitlements") == []


def test_forged_and_unsigned_transactions_are_422(client, appstore):
    me = sign_in(client)
    other_store = FakeAppStore.create()  # a chain that does not end at the pinned root
    for jws in (other_store.sign(), "eyJhbGciOiJub25lIn0.e30.", "not-a-jws"):
        r = client.post(
            "/v1/me/subscription/apple", headers=bearer(me), json={"signed_transaction": jws}
        )
        assert r.status_code == 422 and jws not in r.text
    assert client.post("/v1/me/subscription/apple", headers=bearer(me), json={}).status_code == 422


def test_only_a_signed_in_account_can_hold_a_subscription(client, appstore):
    body = {"signed_transaction": appstore.sign(), "invite_code": ALICE, "athlete_id": OWNER}
    r = client.post("/v1/me/subscription/apple", headers=invite(), json=body)
    assert r.status_code == 401
    bad = client.post(
        "/v1/me/subscription/apple", headers={"Authorization": "Bearer nope"}, json=body
    )
    assert bad.status_code == 401


def test_sandbox_can_be_refused(database, clock, appstore):
    c = TestClient(make_app(database, clock, appstore, APPLE_STOREKIT_ALLOW_SANDBOX="0"))
    me = sign_in(c)
    buy(c, me, appstore.sign(environment="Sandbox"), status=422)
    buy(c, me, appstore.sign(environment="Production"))


def test_sandbox_is_accepted_by_default(client, appstore):
    me = sign_in(client)
    assert buy(client, me, appstore.sign(environment="Sandbox"))["is_pro"]


def test_app_account_token_must_be_this_account(client, appstore):
    me = sign_in(client)
    buy(client, me, appstore.sign(app_account_token=str(uuid.uuid4())), status=403)
    athlete = me["user"]["athlete_id"]
    assert buy(client, me, appstore.sign(app_account_token=athlete.upper()))["is_pro"]


def test_one_subscription_unlocks_one_account(client, appstore, database):
    first, second = sign_in(client, "000123.first"), sign_in(client, "000123.second")
    jws = appstore.sign(original="2000000000000777")
    buy(client, first, jws)
    r = client.post(
        "/v1/me/subscription/apple", headers=bearer(second), json={"signed_transaction": jws}
    )
    assert r.status_code == 409
    assert entitlement(client, bearer(second))["plan"] == "free"
    # the first account presenting it again (restore on a new phone) is fine
    buy(client, first, appstore.sign(original="2000000000000777"))
    # once the first account is deleted the subscription is free to move
    assert client.delete("/v1/me", headers=bearer(first)).status_code == 204
    assert buy(client, second, jws)["is_pro"]
    assert len(rows(database, "SELECT * FROM user_entitlements")) == 1


def test_an_old_renewal_never_shortens_pro(client, appstore):
    me = sign_in(client)
    longer = buy(client, me, appstore.sign(product=YEARLY, expires_in_s=300 * 86400))
    shorter = buy(client, me, appstore.sign(product=MONTHLY, expires_in_s=20 * 86400))
    assert shorter["expires_at"] == longer["expires_at"] and shorter["product_id"] == YEARLY


def test_a_refund_ends_pro(client, appstore):
    me = sign_in(client)
    buy(client, me, appstore.sign(original="2000000000000888"))
    r = client.post(
        "/v1/me/subscription/apple",
        headers=bearer(me),
        json={"signed_transaction": appstore.sign(original="2000000000000888", revoked=True)},
    )
    assert r.status_code == 422 and "revoked" in r.json()["detail"]
    assert entitlement(client, bearer(me))["plan"] == "free"
    assert session_minutes(client, bearer(me)) == 15


def test_pro_ends_when_it_expires(client, appstore, clock):
    client.post(
        "/v1/running-page/workouts",
        json={"invite_code": ALICE, "athlete_id": OWNER, "workouts": []},
    )
    seed = sign_in(client, invite_code=ALICE, athlete_id=OWNER)
    pro = buy(client, seed, appstore.sign(expires_in_s=3 * 86400))
    assert entitlement(client, invite())["daily_voice_minutes"] == 180
    clock.now = datetime.fromisoformat(pro["expires_at"]).timestamp() + 1
    # (the access token has long expired too: ask the way the installed app does)
    after = entitlement(client, invite())
    assert after["plan"] == "free" and after["daily_voice_minutes"] == 30


def test_deleting_the_account_removes_entitlement_and_its_voice_ledger(
    client, appstore, database, clock
):
    me = sign_in(client)
    buy(client, me, appstore.sign())
    s = client.post("/v1/session", headers=bearer(me), json={}).json()
    athlete = me["user"]["athlete_id"]
    webhook(client, "participant_joined", s["room"], athlete)
    clock.now += 60
    webhook(client, "participant_left", s["room"], athlete)
    client.app.state.voice_usage.flush()
    assert len(rows(database, "SELECT * FROM voice_usage_daily")) == 1
    assert client.delete("/v1/me", headers=bearer(me)).status_code == 204
    assert rows(database, "SELECT * FROM user_entitlements") == []
    assert rows(database, "SELECT * FROM voice_usage_daily") == []


# --- the day's usage survives a restart ---


def test_used_minutes_survive_a_restart(database, clock, appstore):
    before = TestClient(make_app(database, clock, appstore))
    body = {"invite_code": ALICE, "athlete_id": OWNER}
    s = before.post("/v1/session", json=body).json()
    assert entitlement(before, invite())["used_voice_minutes"] == 30  # reserved while unused
    webhook(before, "participant_joined", s["room"], OWNER)
    clock.now += 6 * 60
    webhook(before, "participant_left", s["room"], OWNER)
    before.app.state.voice_usage.flush()
    assert entitlement(before, invite())["used_voice_minutes"] == 6

    [row] = rows(database, "SELECT quota_key, used_seconds FROM voice_usage_daily")
    assert row["used_seconds"] == 360
    assert ALICE not in row["quota_key"]  # the invite code is a secret: only its digest

    after = TestClient(make_app(database, clock, appstore))  # a deploy restarts the API
    me = entitlement(after, invite())
    assert me["used_voice_minutes"] == 6 and me["remaining_voice_minutes"] == 24
    assert session_minutes(after, body=body) == 24


def test_settlements_accumulate_across_restarts(database, clock, appstore):
    body = {"invite_code": BOB, "athlete_id": OWNER}
    for _ in range(3):
        c = TestClient(make_app(database, clock, appstore))
        s = c.post("/v1/session", json=body).json()
        webhook(c, "participant_joined", s["room"], OWNER)
        clock.now += 5 * 60
        webhook(c, "room_finished", s["room"], OWNER)
        c.app.state.voice_usage.flush()
    final = TestClient(make_app(database, clock, appstore))
    assert entitlement(final, invite(BOB))["used_voice_minutes"] == 15
    assert final.post("/v1/session", json=body).json()["max_session_s"] == 15 * 60


def test_yesterdays_usage_does_not_count(database, clock, appstore):
    c = TestClient(make_app(database, clock, appstore))
    body = {"invite_code": ALICE, "athlete_id": OWNER}
    s = c.post("/v1/session", json=body).json()
    webhook(c, "participant_joined", s["room"], OWNER)
    clock.now += 29 * 60
    webhook(c, "participant_left", s["room"], OWNER)
    c.app.state.voice_usage.flush()
    clock.now += timedelta(days=1).total_seconds()
    tomorrow = TestClient(make_app(database, clock, appstore))
    assert entitlement(tomorrow, invite())["used_voice_minutes"] == 0


# --- review fixes (COCH-48): no orphan rows, no silent zero, no lost seconds ---


def test_a_call_settling_after_the_account_was_deleted_writes_no_orphan_row(
    client, database, clock
):
    me = sign_in(client)
    s = client.post("/v1/session", headers=bearer(me), json={}).json()
    athlete = me["user"]["athlete_id"]
    webhook(client, "participant_joined", s["room"], athlete)
    clock.now += 5 * 60
    assert client.delete("/v1/me", headers=bearer(me)).status_code == 204  # mid-call
    webhook(client, "room_finished", s["room"], athlete)
    client.app.state.voice_usage.flush()
    assert rows(database, "SELECT * FROM users") == []
    assert rows(database, "SELECT * FROM voice_usage_daily") == []
    assert client.app.state.voice_usage.pending == {}  # dropped, not retried forever


def test_store_drops_account_keys_without_an_account_but_keeps_invites(database):
    store = VoiceUsageStore(database)
    day = date(2027, 1, 1)
    assert store.save(f"account:{uuid.uuid4()}", day, 60) is False
    assert store.save("account:not-a-uuid", day, 60) is False
    assert store.save("invite:abc", day, 60) is True
    assert store.load(day) == {("invite:abc", day): 60.0}
    # totals never go down, and saving one again changes nothing
    assert store.save("invite:abc", day, 30) is True
    assert store.save("invite:abc", day, 60) is True
    assert store.load(day) == {("invite:abc", day): 60.0}


def test_start_fails_when_todays_usage_cannot_be_read(database, clock, appstore, monkeypatch):
    def down(self, day):
        raise psycopg.OperationalError("database is starting up")

    monkeypatch.setattr(VoiceUsageStore, "load", down)
    with pytest.raises(psycopg.OperationalError):
        make_app(database, clock, appstore)


class FlakyStore(VoiceUsageStore):
    """Fails the first `failures` writes, like a database that blipped."""

    def __init__(self, db, failures: int) -> None:
        super().__init__(db)
        self.failures = failures
        self.calls = 0

    def save(self, quota_key, day, total_seconds):
        self.calls += 1
        if self.failures:
            self.failures -= 1
            raise psycopg.OperationalError("connection lost")
        return super().save(quota_key, day, total_seconds)


class AckLostStore(VoiceUsageStore):
    """Commits the first write, then loses the acknowledgement on the way back."""

    def __init__(self, db) -> None:
        super().__init__(db)
        self.lost = False

    def save(self, quota_key, day, total_seconds):
        saved = super().save(quota_key, day, total_seconds)
        if not self.lost:
            self.lost = True
            raise psycopg.OperationalError("server closed the connection unexpectedly")
        return saved


def test_a_failed_write_is_kept_and_retried_with_the_next_settlement(database):
    day = date(2027, 1, 1)
    writer = VoiceUsageWriter(FlakyStore(database, failures=1))
    writer.add("invite:k", day, 90.0)  # day totals, as the ledger hands them over
    assert writer.pending == {("invite:k", day): 90.0}
    assert VoiceUsageStore(database).load(day) == {}
    writer.add("invite:k", day, 120.0)  # the database is back: the latest total goes in once
    writer.flush()
    assert writer.pending == {}
    assert VoiceUsageStore(database).load(day) == {("invite:k", day): 120.0}
    writer.flush()  # nothing left to write twice
    assert VoiceUsageStore(database).load(day) == {("invite:k", day): 120.0}


def test_flush_and_close_retry_what_is_pending(database):
    day = date(2027, 1, 1)
    writer = VoiceUsageWriter(FlakyStore(database, failures=2))
    writer.add("invite:a", day, 10.0)  # fails
    writer.flush()  # fails again
    assert writer.pending == {("invite:a", day): 10.0}
    writer.flush()
    assert VoiceUsageStore(database).load(day) == {("invite:a", day): 10.0}

    closing = VoiceUsageWriter(FlakyStore(database, failures=1))
    closing.add("invite:b", day, 7.0)
    closing.close()
    assert VoiceUsageStore(database).load(day)[("invite:b", day)] == 7.0


def test_seconds_lost_to_a_blip_still_count_after_a_restart(database, clock, appstore):
    c = TestClient(make_app(database, clock, appstore))
    flaky = FlakyStore(database, failures=1)
    c.app.state.voice_usage._store = flaky
    body = {"invite_code": ALICE, "athlete_id": OWNER}
    for minutes in (4, 3):
        s = c.post("/v1/session", json=body).json()
        webhook(c, "participant_joined", s["room"], OWNER)
        clock.now += minutes * 60
        webhook(c, "room_finished", s["room"], OWNER)
    c.app.state.voice_usage.flush()
    assert flaky.calls >= 2
    restarted = TestClient(make_app(database, clock, appstore))
    assert entitlement(restarted, invite())["used_voice_minutes"] == 7


def test_a_commit_whose_acknowledgement_was_lost_is_not_counted_twice(database):
    day = date(2027, 1, 1)
    store = AckLostStore(database)
    writer = VoiceUsageWriter(store)
    writer.add("invite:k", day, 360.0)  # committed, but the client saw an error
    assert writer.pending == {("invite:k", day): 360.0}
    writer.flush()  # the retry writes the same total again
    assert writer.pending == {}
    assert VoiceUsageStore(database).load(day) == {("invite:k", day): 360.0}  # not 720


def test_a_lost_acknowledgement_through_the_api_is_not_counted_twice(database, clock, appstore):
    c = TestClient(make_app(database, clock, appstore))
    c.app.state.voice_usage._store = AckLostStore(database)
    body = {"invite_code": ALICE, "athlete_id": OWNER}
    s = c.post("/v1/session", json=body).json()
    webhook(c, "participant_joined", s["room"], OWNER)
    clock.now += 6 * 60
    webhook(c, "room_finished", s["room"], OWNER)
    c.app.state.voice_usage.flush()
    [row] = rows(database, "SELECT used_seconds FROM voice_usage_daily")
    assert row["used_seconds"] == 360.0
    restarted = TestClient(make_app(database, clock, appstore))
    assert entitlement(restarted, invite())["used_voice_minutes"] == 6
