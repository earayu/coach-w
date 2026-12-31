"""The runner profile card, from synthetic summaries (COCH-28)."""

from datetime import date, timedelta

from coachw.runner.card import (
    MAX_CHARS,
    NEW_RUNNER,
    TITLE,
    heart_rate_zones,
    profile_card,
    say_day,
)
from coachw.runner.history import Run, RunnerSummary
from coachw.runner.memories import Memory

TODAY = date(2026, 12, 31)


def run(days_ago: int, km: float, minutes: float, hr: float | None = None, today=TODAY) -> Run:
    return Run(today - timedelta(days=days_ago), km * 1000, minutes * 60, hr)


def summary(runs: list[Run], memories=(), **kw) -> RunnerSummary:
    return RunnerSummary(
        recent=runs, last=runs[:5], total_runs=len(runs), memories=list(memories), **kw
    )


def test_a_new_runner_gets_a_card_that_says_so():
    card = profile_card(RunnerSummary(), TODAY)
    assert card == TITLE + NEW_RUNNER
    with_goal = profile_card(RunnerSummary(memories=[Memory(1, "goal", "年底前跑完10公里")]), TODAY)
    assert with_goal == TITLE + NEW_RUNNER + "\n目标：年底前跑完10公里"
    assert not any(ch.isdigit() for ch in NEW_RUNNER)


def test_a_card_with_history():
    runs = [run(1, 5, 30, 150), run(3, 8, 50, 148), run(10, 12, 78, 145), run(40, 21.1, 130)]
    card = profile_card(
        summary(runs, [Memory(1, "injury", "左膝有旧伤")], longest_m=21100, best_5k_pace_s=360),
        TODAY,
    )
    lines = card.split("\n")
    assert lines[0] == f"{TITLE}共4次跑步。近7天2次13.0公里，近30天3次25.0公里，距上次跑步1天。"
    assert lines[1] == "伤病：左膝有旧伤"
    assert "平时跑步心率145-148" in card and "节奏跑" not in card
    # no 10 km pace on record: a Riegel prediction, labelled as one
    assert "5公里参考配速6分00秒，10公里推算配速6分15秒" in card
    assert lines[-1].startswith("最近：12/30 5.0公里 配速6分00秒 心率150；")
    assert "11/21 21.1公里 配速6分10秒。" in lines[-1]  # no heart rate, none said


def test_today_and_long_breaks():
    assert "今天已跑过" in profile_card(summary([run(0, 5, 30)]), TODAY)
    old = run(100, 5, 30)
    card = profile_card(RunnerSummary(last=[old], total_runs=1), TODAY)
    assert "近7天没跑，近30天没跑，距上次跑步100天" in card


def test_dates_cross_the_year():
    new_year = date(2027, 1, 2)
    assert say_day(date(2026, 12, 30), new_year) == "2026/12/30"
    assert say_day(date(2027, 1, 1), new_year) == "1/1"
    runs = [run(1, 5, 30, today=new_year), run(4, 6, 36, today=new_year)]
    card = profile_card(summary(runs), new_year)
    # both runs are this week although one was last year
    assert "近7天2次11.0公里" in card and "最近：1/1 5.0公里" in card and "2026/12/29" in card


def test_heart_rate_zones_need_three_runs_with_a_heart_rate():
    assert heart_rate_zones([run(1, 5, 30, 150), run(2, 5, 30, 152), run(3, 5, 30)]) is None
    three = [run(1, 5, 30, 150), run(2, 5, 30, 152), run(3, 5, 30, 160)]
    # middle half of [150, 152, 160]: indexes 0..1; the hardest is 8 above the median
    assert heart_rate_zones(three) == "平时跑步心率150-152，节奏跑参考152-160"


def test_the_tempo_reference_needs_a_clearly_harder_run():
    just_under = [run(1, 5, 30, 150), run(2, 5, 30, 152), run(3, 5, 30, 159)]
    assert heart_rate_zones(just_under) == "平时跑步心率150-152"
    many = [run(i, 5, 30, hr) for i, hr in enumerate([140, 142, 144, 146, 148, 150, 170])]
    assert heart_rate_zones(many) == "平时跑步心率142-148，节奏跑参考162-170"


def test_the_card_never_passes_300_characters():
    runs = [run(i, 10.5 + i, 60 + i, 150 + i) for i in range(5)]
    memories = [
        Memory(i, "note", f"第{i}条：" + "跑前要做二十分钟的动态拉伸" * 3) for i in range(6)
    ]
    card = profile_card(
        summary(runs, memories, longest_m=42195, best_5k_pace_s=300, best_10k_pace_s=315), TODAY
    )
    assert len(card) <= MAX_CHARS
    assert card.startswith(TITLE + "共5次跑步。")
    # a card that fits loses nothing
    short = profile_card(summary(runs[:2]), TODAY)
    assert len(short) < MAX_CHARS and short.count("公里 配速") == 2


def test_older_runs_are_dropped_before_the_memories():
    runs = [run(i, 10, 60, 150) for i in range(5)]
    memories = [Memory(i, "goal", "目标" * 30) for i in range(3)]
    card = profile_card(summary(runs, memories), TODAY)
    assert len(card) <= MAX_CHARS
    assert card.count("目标：") == 3
    assert card.count("公里 配速") < 5
