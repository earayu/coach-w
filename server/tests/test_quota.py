from datetime import datetime
from zoneinfo import ZoneInfo

from coachw.api.quota import MinuteLedger, SessionState

TZ = ZoneInfo("Asia/Shanghai")
T0 = datetime(2026, 11, 21, 8, 0, tzinfo=TZ).timestamp()


def ledger() -> MinuteLedger:
    return MinuteLedger(TZ)


def test_reservation_counts_until_join_window_closes():
    q = ledger()
    q.reserve("k", "r1", "a", 600, T0, join_window_s=300)
    assert q.used_s("k", T0 + 10) == 600
    assert q.used_s("k", T0 + 301) == 0


def test_settles_to_actual_time_in_room():
    q = ledger()
    q.reserve("k", "r1", "a", 600, T0, join_window_s=300)
    q.joined("r1", "a", T0 + 5)
    assert q.used_s("k", T0 + 100) == 600  # still in the room: full cap reserved
    q.left("r1", "a", T0 + 125)
    assert q.used_s("k", T0 + 1000) == 120


def test_rejoin_accumulates():
    q = ledger()
    q.reserve("k", "r1", "a", 600, T0, join_window_s=300)
    q.joined("r1", "a", T0)
    q.left("r1", "a", T0 + 60)
    q.joined("r1", "a", T0 + 100)
    q.left("r1", "a", T0 + 130)
    assert q.used_s("k", T0 + 200) == 90


def test_ignores_other_participants_and_rooms():
    q = ledger()
    q.reserve("k", "r1", "a", 600, T0, join_window_s=300)
    q.joined("r1", "agent-xyz", T0)
    q.joined("other-room", "a", T0)
    q.left("r1", "agent-xyz", T0 + 10)
    assert q.used_s("k", T0 + 301) == 0


def test_keys_are_separate():
    q = ledger()
    q.reserve("k1", "r1", "a", 600, T0, join_window_s=300)
    q.reserve("k2", "r2", "b", 300, T0, join_window_s=300)
    assert q.used_s("k1", T0) == 600
    assert q.used_s("k2", T0) == 300


def test_new_day_starts_from_zero_in_quota_timezone():
    q = ledger()
    late = datetime(2026, 11, 21, 23, 30, tzinfo=TZ).timestamp()
    q.reserve("k", "r1", "a", 600, late, join_window_s=300)
    q.joined("r1", "a", late)
    q.left("r1", "a", late + 600)
    assert q.used_s("k", late + 601) == 600
    next_morning = datetime(2026, 11, 22, 0, 30, tzinfo=TZ).timestamp()
    assert q.used_s("k", next_morning) == 0


def test_reuse_after_leave_holds_reservation_during_rejoin_window():
    q = ledger()
    q.reserve("k", "r1", "a", 600, T0, join_window_s=300)
    assert q.state_of("r1") is SessionState.RESERVED
    q.joined("r1", "a", T0)
    assert q.state_of("r1") is SessionState.ACTIVE
    q.left("r1", "a", T0 + 60)
    assert q.state_of("r1") is SessionState.SETTLED
    assert q.used_s("k", T0 + 65) == 60

    # Athlete reuses the live room: reservation must hold again while rejoining so parallel
    # requests on the same invite cannot overspend.
    assert q.reuse("r1", "k", "a", T0 + 65, join_window_s=300)
    assert q.state_of("r1") is SessionState.REJOINING
    assert q.used_s("k", T0 + 100) == 600

    # If the rejoin window expires without joining, usage settles back to actual time spent.
    assert q.used_s("k", T0 + 400) == 60


def test_supersede_clears_rejoining_reservation_for_retry():
    q = ledger()
    q.reserve("k", "r1", "a", 600, T0, join_window_s=300)
    q.joined("r1", "a", T0)
    q.left("r1", "a", T0 + 60)
    assert q.reuse("r1", "k", "a", T0 + 65, join_window_s=300)
    assert q.state_of("r1") is SessionState.REJOINING
    q.supersede("k", "a")
    assert q.state_of("r1") is SessionState.SETTLED
    assert q.used_s("k", T0 + 70) == 60


def test_room_finished_settles_active_session_and_is_terminal():
    q = ledger()
    q.reserve("k", "r1", "a", 600, T0, join_window_s=300)
    q.joined("r1", "a", T0)
    # participant_left webhook lost; room_finished must settle active time and close the room
    q.room_finished("r1", T0 + 90)
    assert q.state_of("r1") is SessionState.CLOSED
    assert q.used_s("k", T0 + 100) == 90

    # Closed is terminal: late joins, leaves, or reuse cannot resurrect it.
    assert not q.reuse("r1", "k", "a", T0 + 110, join_window_s=300)
    q.joined("r1", "a", T0 + 120)
    q.left("r1", "a", T0 + 200)
    assert q.state_of("r1") is SessionState.CLOSED
    assert q.used_s("k", T0 + 210) == 90


def test_active_session_counts_live_usage_past_reserved_cap():
    q = ledger()
    q.reserve("k", "r1", "a", 60, T0, join_window_s=300)
    q.joined("r1", "a", T0)
    assert q.used_s("k", T0 + 30) == 60
    assert q.used_s("k", T0 + 110) == 110


# --- settled time is handed to the database and restored after a restart (COCH-45) ---


class Settlements:
    def __init__(self) -> None:
        self.rows: list[tuple[str, object, float]] = []

    def __call__(self, key, day, seconds) -> None:
        self.rows.append((key, day, seconds))

    def total(self, key: str) -> float:
        """The latest day total handed over for `key`."""
        return max((s for k, _, s in self.rows if k == key), default=0.0)


def test_each_settlement_hands_over_the_days_total():
    saved = Settlements()
    q = MinuteLedger(TZ, saved)
    q.reserve("k", "r1", "a", 600, T0, join_window_s=300)
    assert saved.rows == []  # a reservation is only a promise
    q.joined("r1", "a", T0)
    q.left("r1", "a", T0 + 60)
    q.joined("r1", "a", T0 + 100)
    q.left("r1", "a", T0 + 130)
    q.room_finished("r1", T0 + 140)  # nothing new to settle
    day = q.day(T0)
    # totals, not increments: writing one twice cannot double the day
    assert saved.rows == [("k", day, 60.0), ("k", day, 90.0)]
    assert q.used_s("k", T0 + 200) == 90


def test_room_finished_settles_an_active_participant():
    saved = Settlements()
    q = MinuteLedger(TZ, saved)
    q.reserve("k", "r1", "a", 600, T0, join_window_s=300)
    q.joined("r1", "a", T0)
    q.room_finished("r1", T0 + 45)
    assert saved.total("k") == 45 and q.used_s("k", T0 + 50) == 45


def test_restored_usage_counts_after_a_restart():
    saved = Settlements()
    before = MinuteLedger(TZ, saved)
    before.reserve("k", "r1", "a", 600, T0, join_window_s=300)
    before.joined("r1", "a", T0)
    before.left("r1", "a", T0 + 500)

    day = before.day(T0)
    after = MinuteLedger(TZ)  # a new process: only the database remembers
    after.restore({("k", day): saved.total("k")})
    assert after.used_s("k", T0 + 600) == 500
    # a live session adds on top of the restored base
    after.reserve("k", "r2", "a", 300, T0 + 600, join_window_s=300)
    assert after.used_s("k", T0 + 610) == 800
    assert after.used_s("other", T0 + 610) == 0


def test_restored_usage_of_yesterday_does_not_count_today():
    q = MinuteLedger(TZ)
    q.restore({("k", q.day(T0)): 900.0})
    next_day = datetime(2026, 11, 22, 8, 0, tzinfo=TZ).timestamp()
    assert q.used_s("k", T0) == 900
    assert q.used_s("k", next_day) == 0


def test_totals_include_what_was_restored_at_start():
    saved = Settlements()
    q = MinuteLedger(TZ, saved)
    q.restore({("k", q.day(T0)): 600.0})
    q.reserve("k", "r1", "a", 300, T0, join_window_s=300)
    q.joined("r1", "a", T0)
    q.left("r1", "a", T0 + 60)
    assert saved.rows == [("k", q.day(T0), 660.0)]


def test_a_session_running_past_midnight_settles_onto_its_days_total():
    saved = Settlements()
    q = MinuteLedger(TZ, saved)
    late = datetime(2026, 11, 21, 23, 50, tzinfo=TZ).timestamp()
    day = q.day(late)
    q.restore({("k", day): 1200.0})
    q.reserve("k", "r1", "a", 1800, late, join_window_s=300)
    q.joined("r1", "a", late)
    assert q.used_s("k", late + 20 * 60) == 0  # a new day for new sessions
    q.left("r1", "a", late + 20 * 60)
    assert saved.rows == [("k", day, 1200.0 + 1200.0)]
