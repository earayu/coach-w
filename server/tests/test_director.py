from synth import Clock, Runner

from coachw.coach.director import GOAL_KEY, Director
from coachw.coach.metrics_state import MetricsState
from coachw.profiles.running import RUNNING
from coachw.protocol import CuePriority, Haptic, WorkoutState


class Harness:
    def __init__(self, profile=RUNNING, targets=None):
        self.clock = Clock()
        self.state = MetricsState(clock=self.clock, split_m=profile.split_m)
        self.director = Director(profile)
        self.targets = targets or {}
        self.kinds: list[str] = []
        self.events = []
        self.run = Runner(self.state.update, self.clock, on_tick=self.tick)

    def tick(self):
        events = self.director.evaluate(self.state, self.targets)
        self.events += events
        self.kinds += [e.kind for e in events]


def test_start_once_and_phase_change_after_warmup():
    h = Harness()
    h.run.run(30)
    assert h.kinds == ["start"]
    h.run.run(600)
    assert "phase:main" in h.kinds
    assert h.kinds.count("phase:main") == 1
    assert h.director.phase.name == "main"
    start = h.events[0]
    assert start.priority is CuePriority.MILESTONE and start.haptic is Haptic.START


def test_every_split_is_announced_with_its_numbers():
    h = Harness()
    h.run.run(700, speed=1000 / 300, hr=150)  # 2333 m
    splits = [e for e in h.events if e.kind.startswith("split:")]
    assert [e.kind for e in splits] == ["split:1", "split:2"]
    assert "第 1 公里" in splits[0].facts and "5 分" in splits[0].facts
    assert "平均心率 150" in splits[0].facts
    assert splits[0].watch_text == "第 1 公里"


def test_goal_milestones():
    h = Harness(targets={GOAL_KEY: 3000})
    h.run.run(1000, speed=3.2)  # 3200 m
    for kind in ("half", "last_split", "goal"):
        assert h.kinds.count(kind) == 1
    assert h.kinds.index("half") < h.kinds.index("last_split") < h.kinds.index("goal")
    assert "phase:cooldown" in h.kinds  # 90 % of the goal


def test_no_goal_milestones_without_goal():
    h = Harness()
    h.run.run(1000, speed=3.2)
    assert not {"half", "last_split", "goal", "phase:cooldown"} & set(h.kinds)


def test_end_is_announced_once():
    h = Harness()
    h.run.run(60)
    h.run.run(3, state=WorkoutState.ENDED)
    assert h.kinds.count("end") == 1
    end = next(e for e in h.events if e.kind == "end")
    assert "用时 1 分" in end.facts and end.haptic is Haptic.STOP


def test_paused_workout_has_no_milestones():
    h = Harness()
    h.run.run(10)
    h.run.run(700, state=WorkoutState.PAUSED)
    assert h.kinds == ["start"]


def test_data_lost_once_per_outage():
    h = Harness()
    h.run.run(60)
    h.clock.advance(31)
    h.tick()
    h.tick()
    assert h.kinds.count("data_lost") == 1
    h.run.run(5)
    h.clock.advance(31)
    h.tick()
    assert h.kinds.count("data_lost") == 2


def test_no_timed_small_talk_on_a_long_steady_run():
    # COCH-28: the coach speaks for an insight, a milestone, safety or the athlete, never a timer
    h = Harness()
    h.run.run(20 * 60, speed=1000 / 330)
    assert not any(e.priority is CuePriority.COMPANION for e in h.events)
    assert set(h.kinds) <= {"start", "phase:main"} | {f"split:{n}" for n in range(1, 5)}


def test_no_start_announcement_when_joining_mid_workout():
    h = Harness()
    h.run.elapsed, h.run.distance = 900, 2500
    h.run.run(600, speed=1000 / 300)
    assert "start" not in h.kinds
    assert not any(k.startswith("phase:") for k in h.kinds)
    assert [k for k in h.kinds if k.startswith("split:")] == ["split:4"]


def test_a_paused_watch_going_quiet_is_not_data_loss():
    # the watch sends no heartbeat while paused: silence then is the pause, not a broken link
    h = Harness()
    h.run.run(60)
    h.run.run(1, state=WorkoutState.PAUSED)
    h.clock.advance(120)
    h.tick()
    assert "data_lost" not in h.kinds
