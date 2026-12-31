"""The fallback profile and whole-workout behaviour driven end to end through CoachBrain."""

import json

from test_brain import Session

from coachw.protocol import CuePriority, WorkoutState

ALERTS = (CuePriority.EMERGENCY, CuePriority.CORRECTION)


def alerts(s: Session) -> list[str]:
    return [d.cue.event.kind for d in s.deliveries if d.cue.priority in ALERTS]


def facts(s: Session, kind: str) -> str:
    return next(d.cue.event.facts for d in s.deliveries if d.cue.event.kind == kind)


def test_fallback_marks_time_and_energy_without_distance():
    s = Session(activity="yoga")
    s.run.run(25 * 60, speed=None, hr=120, cadence=None, kcal_per_s=0.1)
    kinds = s.kinds()
    assert s.brain.profile.name == "fallback"
    assert [k for k in kinds if k.startswith("time:")] == ["time:1", "time:2"]
    assert "20 分钟" in facts(s, "time:2") and "120 千卡" in facts(s, "time:2")
    assert not [k for k in kinds if k.startswith("split:")]
    assert alerts(s) == []
    assert s.brain.get_metrics()["spoken"]["能量"] == "150 千卡"


def test_dropped_activities_get_the_fallback():
    # walking / hiking / other (COCH-24) and cycling (COCH-25) are no longer offered; an older
    # app may still send them
    for activity in ("cycling", "walking", "hiking", "other"):
        s = Session(activity=activity)
        s.run.run(60, speed=1.3, hr=110)
        assert s.brain.profile.name == "fallback"
        assert alerts(s) == []


def test_fallback_without_heart_rate_raises_nothing():
    s = Session(activity="yoga")
    s.run.run(30 * 60, speed=None, hr=None, cadence=None)
    assert alerts(s) == []


def test_fallback_heart_rate_emergency():
    s = Session(activity="yoga")
    s.run.run(60, speed=None, hr=120)
    s.run.run(30, speed=None, hr=190)
    assert alerts(s) == ["hr_emergency"]


def test_end_of_run_is_one_sentence_summary_with_whole_workout_numbers():
    s = Session()
    s.run.run(12 * 60, speed=1000 / 330, hr=150, kcal_per_s=0.2)
    # the watch keeps sending its last readings in the final frame
    s.run.run(3, state=WorkoutState.ENDED, kcal_per_s=0)
    text = facts(s, "end")
    assert text.startswith("跑步结束了")
    assert "平均心率150" in text and "平均配速每公里 5 分 30 秒" in text
    assert "消耗 144 千卡" in text and "最快的是第" in text
    assert "一句话总结" in text


def test_gps_coordinates_never_reach_the_model():
    s = Session()
    s.run.run(60, speed=3.0, hr=130)
    s.run.send(speed_mps=3.0, hr_bpm=130, lat=39.9042, lon=116.4074, alt_m=845.0)
    results = [
        s.brain.get_metrics(),
        s.brain.get_progress(),
        s.brain.end_workout_summary(),
        {"status": s.brain.status_summary()},
    ]
    text = json.dumps(results, ensure_ascii=False)
    assert "39.9" not in text and "116.4" not in text
    assert "lat" not in results[0] and "lon" not in results[0]
    assert results[0]["spoken"]["海拔"] == "845 米"
