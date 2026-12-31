"""The coach's long-term memories and history in PostgreSQL (COCH-28). Synthetic data only."""

import asyncio
import json
import threading
from contextlib import contextmanager, suppress
from datetime import UTC, date, timedelta

import psycopg
import pytest
from runners import add_run, add_user

from coachw.agent import coach as coach_module
from coachw.agent.coach import CoachAgent
from coachw.agent.runner_context import RunnerContext
from coachw.coach.brain import CoachBrain
from coachw.profiles.base import Athlete
from coachw.runner.card import MAX_CHARS, TITLE
from coachw.runner.history import RunnerHistory
from coachw.runner.memories import MAX_ACTIVE, MemoryStore

TODAY = date(2026, 12, 31)


# -- migration and CRUD ---------------------------------------------------------------------------


def test_the_memories_table_checks_kind_and_length(database):
    user = add_user(database)
    with pytest.raises(psycopg.errors.CheckViolation), database.connection() as conn:
        conn.execute(
            "INSERT INTO coach_memories (user_id, kind, content) VALUES (%s, 'mood', 'x')", (user,)
        )
    with pytest.raises(psycopg.errors.CheckViolation), database.connection() as conn:
        conn.execute(
            "INSERT INTO coach_memories (user_id, kind, content) VALUES (%s, 'goal', %s)",
            (user, "长" * 201),
        )
    with database.connection() as conn:
        indexes = conn.execute(
            "SELECT indexname FROM pg_indexes WHERE tablename = 'coach_memories'"
        ).fetchall()
    assert "coach_memories_user" in {r["indexname"] for r in indexes}


def test_memories_go_with_their_user(database):
    user = add_user(database)
    MemoryStore(database).remember(user, "goal", "三月跑完半马")
    with database.connection() as conn:
        conn.execute("DELETE FROM users WHERE id = %s", (user,))
        assert conn.execute("SELECT count(*) AS n FROM coach_memories").fetchone()["n"] == 0


def test_remember_creates_and_lists_injuries_first(database):
    store, user = MemoryStore(database), add_user(database)
    assert store.active(user) == []
    outcome, goal = store.remember(user, "goal", "  三月跑完 半马 ")
    assert outcome == "created" and goal.content == "三月跑完 半马"
    store.remember(user, "preference", "别叫我加油")
    store.remember(user, "injury", "左膝有旧伤")
    assert [m.kind for m in store.active(user)] == ["injury", "goal", "preference"]


def test_remember_does_not_store_the_same_thing_twice(database):
    store, user = MemoryStore(database), add_user(database)
    _, first = store.remember(user, "injury", "左膝有旧伤，下坡容易疼")
    # said again, or a shorter way of saying it: nothing new
    assert store.remember(user, "injury", "左膝有旧伤，下坡容易疼！")[0] == "unchanged"
    assert store.remember(user, "injury", "左膝有旧伤")[0] == "unchanged"
    # more detail replaces the old wording in place
    outcome, updated = store.remember(user, "injury", "左膝有旧伤，下坡容易疼，跑完要冰敷")
    assert outcome == "updated" and updated.id == first.id
    assert [m.content for m in store.active(user)] == ["左膝有旧伤，下坡容易疼，跑完要冰敷"]
    # the same words as another kind are a different memory
    assert store.remember(user, "note", "左膝有旧伤")[0] == "created"


class PauseAfterReading:
    """The test database, but each writer waits (up to `wait_s`) for the other right after it
    read the athlete's memories: the worst moment for two first writes to meet."""

    def __init__(self, db, writers: int, wait_s: float = 0.5) -> None:
        self.db, self.meet, self.wait_s = db, threading.Barrier(writers), wait_s

    @contextmanager
    def connection(self):
        with self.db.connection() as conn:
            yield self.Conn(conn, self)

    class Conn:
        def __init__(self, conn, outer) -> None:
            self.conn, self.outer = conn, outer

        def transaction(self):
            return self.conn.transaction()

        def execute(self, sql, params=None):
            cur = self.conn.execute(sql, params)
            if "FROM coach_memories" in sql and "FOR UPDATE" in sql:
                # a broken barrier: the other writer is held back by the lock, as it should be
                with suppress(threading.BrokenBarrierError):
                    self.outer.meet.wait(self.outer.wait_s)
            return cur


def test_a_new_athletes_first_memories_written_at_once_are_one(database):
    # two tool calls for a runner with no memories yet race; the user row lock keeps one
    user = add_user(database)
    store = MemoryStore(PauseAfterReading(database, writers=2))
    outcomes: list[str] = []

    def say() -> None:
        outcomes.append(store.remember(user, "goal", "三月跑完半马")[0])

    threads = [threading.Thread(target=say) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(outcomes) == ["created", "unchanged"]
    assert [m.content for m in MemoryStore(database).active(user)] == ["三月跑完半马"]


def test_remember_keeps_each_athlete_apart(database):
    store = MemoryStore(database)
    alice, bob = add_user(database), add_user(database)
    store.remember(alice, "goal", "破三")
    assert store.remember(bob, "goal", "破三")[0] == "created"
    assert len(store.active(alice)) == 1 and len(store.active(bob)) == 1


def test_remember_rejects_bad_input(database):
    store, user = MemoryStore(database), add_user(database)
    with pytest.raises(ValueError, match="kind"):
        store.remember(user, "mood", "开心")
    with pytest.raises(ValueError, match="empty"):
        store.remember(user, "goal", " ！ ")


def test_forget_and_the_oldest_go_inactive(database):
    store, user = MemoryStore(database), add_user(database)
    store.remember(user, "injury", "左膝有旧伤")
    store.remember(user, "goal", "三月跑完半马")
    assert store.forget(user, "膝") == 1
    assert store.forget(user, "膝") == 0
    assert [m.kind for m in store.active(user)] == ["goal"]
    for i in range(MAX_ACTIVE):
        store.remember(user, "note", f"第{i}条备注")
    active = store.active(user)
    assert len(active) == MAX_ACTIVE and "goal" not in {m.kind for m in active}


# -- get_history from PostgreSQL ------------------------------------------------------------------


def test_lookup_last_runs_against_the_ones_before(database):
    user = add_user(database)
    for i in range(6):
        add_run(database, user, TODAY - timedelta(days=2 * i), 5 + i, 30 + 6 * i, hr=150 + i)
    out = RunnerHistory(database).lookup(user, TODAY, limit=3)
    assert out["source"] == "server" and out["window"] == {"last_runs": 3}
    assert [r["date"] for r in out["runs"]] == ["2026-12-31", "2026-12-29", "2026-12-27"]
    assert out["runs"][0] == {
        "date": "2026-12-31",
        "distance_km": 5.0,
        "duration_s": 1800,
        "pace_per_km": "6'00\"",
        "avg_hr": 150,
    }
    assert out["totals"] == {
        "runs": 3,
        "distance_km": 18.0,
        "avg_pace_per_km": "6'00\"",
        "avg_hr": 151,
    }
    assert out["previous_totals"]["runs"] == 3 and out["previous_totals"]["distance_km"] == 27.0


def test_lookup_days_compares_with_the_window_before(database):
    user = add_user(database)
    add_run(database, user, TODAY, 10, 55)
    add_run(database, user, TODAY - timedelta(days=6), 6, 36)  # still this week
    add_run(database, user, TODAY - timedelta(days=7), 8, 48)  # the week before
    add_run(database, user, TODAY - timedelta(days=20), 21, 120)  # outside both
    out = RunnerHistory(database).lookup(user, TODAY, days=7)
    assert out["window"] == {"days": 7, "since": "2026-12-25"}
    assert out["totals"]["runs"] == 2 and out["totals"]["distance_km"] == 16.0
    assert out["previous_totals"] == {"runs": 1, "distance_km": 8.0, "avg_pace_per_km": "6'00\""}
    # no previous window, no comparison
    assert "previous_totals" not in RunnerHistory(database).lookup(user, TODAY, days=30)


def test_lookup_without_runs_and_unreadable_runs(database):
    user = add_user(database)
    assert RunnerHistory(database).lookup(user, TODAY)["runs"] == []
    add_run(database, user, TODAY, 0, 30)  # no distance: not a run the coach can read
    assert RunnerHistory(database).lookup(user, TODAY)["note"] == "no runs yet"


def test_lookup_reads_only_the_athletes_own_runs(database):
    alice, bob = add_user(database), add_user(database, "invite-b")
    add_run(database, bob, TODAY, 42.2, 200)
    assert RunnerHistory(database).lookup(alice, TODAY)["runs"] == []


# -- the card from the database -------------------------------------------------------------------


def test_the_card_is_built_in_one_read_from_runs_and_memories(database):
    user = add_user(database)
    MemoryStore(database).remember(user, "goal", "三月跑完半马")
    MemoryStore(database).remember(user, "injury", "左膝有旧伤")
    add_run(database, user, date(2025, 1, 5), 12, 72, hr=148)  # longest, last year
    for day, km, minutes, hr in [(29, 5, 30, 150), (27, 6, 37.5, 146), (24, 10, 58, 158)]:
        add_run(database, user, date(2026, 12, day), km, minutes, hr=hr)

    summary = RunnerHistory(database).summary(user, TODAY)
    assert summary.total_runs == 4 and summary.longest_m == 12000
    assert summary.best_5k_pace_s == pytest.approx(348) and summary.best_10k_pace_s == 348
    assert [m.kind for m in summary.memories] == ["injury", "goal"]
    assert len(summary.recent) == 3 and len(summary.last) == 4

    card = asyncio.run(RunnerContext(database, user, UTC, lambda tz: TODAY).card())
    assert card.startswith(TITLE + "共4次跑步。近7天2次11.0公里，近30天3次21.0公里")
    assert "距上次跑步2天" in card and "伤病：左膝有旧伤" in card and "目标：三月跑完半马" in card
    assert "历史最长12.0公里" in card and "2025/1/5 12.0公里" in card
    assert len(card) <= MAX_CHARS


# -- the coach's tools on the database ------------------------------------------------------------


def coach(database, user):
    runner = RunnerContext(database, user, UTC, lambda tz: TODAY)
    agent = CoachAgent(
        CoachBrain(Athlete(athlete_id="a")),
        runs=runner.runs,
        remember=runner.remember,
        forget=runner.forget,
    )
    return agent


def test_get_history_reads_the_database_before_the_phone(database):
    user = add_user(database)
    add_run(database, user, TODAY, 5, 30, hr=150)

    async def phone(activity, limit):
        raise AssertionError("the phone is only asked without a database")

    runner = RunnerContext(database, user, UTC, lambda tz: TODAY)
    agent = CoachAgent(CoachBrain(Athlete(athlete_id="a")), workout_history=phone, runs=runner.runs)
    out = json.loads(asyncio.run(agent.get_history(None, days=7, limit=99)))
    assert out["source"] == "server" and out["runs"][0]["pace_per_km"] == "6'00\""


@pytest.mark.parametrize("failure", ["slow", "broken"])
def test_get_history_asks_the_phone_when_the_database_fails(failure, monkeypatch):
    monkeypatch.setattr(coach_module, "HISTORY_TIMEOUT_S", 0.05)
    asked = []

    async def runs(days, limit):
        if failure == "slow":
            await asyncio.sleep(1)
        raise psycopg.OperationalError("server closed the connection")

    async def phone(activity, limit):
        asked.append((activity, limit))
        return {"available": True, "source": "phone", "workouts": []}

    agent = CoachAgent(CoachBrain(Athlete(athlete_id="a")), workout_history=phone, runs=runs)
    out = json.loads(asyncio.run(agent.get_history(None, limit=3)))
    assert out["source"] == "phone" and asked == [("running", 3)]
    # with no phone either, the coach is told there is no history rather than an error
    alone = CoachAgent(CoachBrain(Athlete(athlete_id="a")), runs=runs)
    assert json.loads(asyncio.run(alone.get_history(None)))["available"] is False


def test_remember_and_forget_preference_tools(database):
    user = add_user(database)
    agent = coach(database, user)
    said = json.loads(asyncio.run(agent.remember_preference(None, "injury", "右脚踝扭伤过")))
    assert said["ok"] and said["outcome"] == "created"
    again = json.loads(asyncio.run(agent.remember_preference(None, "injury", "右脚踝扭伤过")))
    assert again["outcome"] == "unchanged" and again["id"] == said["id"]
    bad = json.loads(asyncio.run(agent.remember_preference(None, "mood", "开心")))
    assert bad["ok"] is False and "kind" in bad["reason"]
    assert json.loads(asyncio.run(agent.forget_preference(None, "脚踝")))["forgotten"] == 1
    assert MemoryStore(database).active(user) == []


def test_without_a_database_the_tools_say_so():
    agent = CoachAgent(CoachBrain(Athlete(athlete_id="a")))
    assert json.loads(asyncio.run(agent.remember_preference(None, "goal", "破三")))["ok"] is False
    assert json.loads(asyncio.run(agent.get_history(None)))["available"] is False
