"""The runner profile card: at most 300 Chinese characters about the athlete, written into the
coach's instructions when a session starts (COCH-28).

Every number in it is computed here from the athlete's own runs; the coach may repeat them but
never invents its own (AGENTS.md product rule 2). Without any run the card says so instead.
"""

from __future__ import annotations

from datetime import date, timedelta

from coachw.runner.history import Run, RunnerSummary

MAX_CHARS = 300
TITLE = "【跑者画像】"
KIND_LABELS = {"injury": "伤病", "goal": "目标", "preference": "偏好", "note": "备注"}
# Heart-rate habits need a few runs with a heart rate to mean anything.
MIN_HR_RUNS = 3
# A hardest run this much above the usual one is a real effort, worth a tempo reference.
TEMPO_GAP_BPM = 8
# Riegel's exponent: 10 km pace from a 5 km one when no 10 km run exists.
RIEGEL = 1.06

NEW_RUNNER = (
    "新跑者：还没有任何跑步记录。先问问他平时跑多少、有没有伤病和目标，"
    "强度从能完整说话的轻松跑开始。"
)


def say_pace(seconds: float) -> str:
    total = round(seconds)
    return f"{total // 60}分{total % 60:02d}秒"


def say_km(metres: float) -> str:
    return f"{metres / 1000:.1f}公里"


def say_day(day: date, today: date) -> str:
    return (
        f"{day.month}/{day.day}" if day.year == today.year else f"{day.year}/{day.month}/{day.day}"
    )


def _volume(recent: list[Run], today: date, days: int) -> str:
    since = today - timedelta(days=days - 1)
    runs = [r for r in recent if r.local_date >= since]
    if not runs:
        return f"近{days}天没跑"
    return f"近{days}天{len(runs)}次{say_km(sum(r.distance_m for r in runs))}"


def _rest(last: Run, today: date) -> str:
    days = (today - last.local_date).days
    return "今天已跑过" if days <= 0 else f"距上次跑步{days}天"


def _run_line(run: Run, today: date) -> str:
    text = f"{say_day(run.local_date, today)} {say_km(run.distance_m)} 配速{say_pace(run.pace_s)}"
    if run.avg_heart_rate is not None:
        text += f" 心率{run.avg_heart_rate:.0f}"
    return text


def _bests(s: RunnerSummary) -> str | None:
    parts = []
    if s.longest_m:
        parts.append(f"历史最长{say_km(s.longest_m)}")
    if s.best_5k_pace_s:
        parts.append(f"5公里参考配速{say_pace(s.best_5k_pace_s)}")
        if s.best_10k_pace_s:
            parts.append(f"10公里参考配速{say_pace(s.best_10k_pace_s)}")
        else:
            predicted = s.best_5k_pace_s * 2 ** (RIEGEL - 1)
            parts.append(f"10公里推算配速{say_pace(predicted)}")
    return "，".join(parts) if parts else None


def heart_rate_zones(recent: list[Run]) -> str | None:
    """Usual easy-run heart rate (middle half of the athlete's own runs) and, when they have run
    clearly harder, a tempo reference (95-100% of their hardest run's average)."""
    hrs = sorted(r.avg_heart_rate for r in recent if r.avg_heart_rate is not None)
    if len(hrs) < MIN_HR_RUNS:
        return None
    n = len(hrs)
    low, high = hrs[(n - 1) // 4], hrs[(3 * (n - 1)) // 4]
    median = hrs[(n - 1) // 2]
    text = f"平时跑步心率{low:.0f}-{high:.0f}"
    if hrs[-1] - median >= TEMPO_GAP_BPM:
        text += f"，节奏跑参考{hrs[-1] * 0.95:.0f}-{hrs[-1]:.0f}"
    return text


def _memories(s: RunnerSummary) -> list[str]:
    return [f"{KIND_LABELS.get(m.kind, m.kind)}：{m.content}" for m in s.memories]


def profile_card(s: RunnerSummary, today: date) -> str:
    """The card, never longer than MAX_CHARS. Less important lines go first when it is too long:
    older recent runs, then references, then heart rate; memories are cut last."""
    memories = _memories(s)
    if not s.last:
        lines = [NEW_RUNNER, *memories]
        return _fit([TITLE + lines[0], *lines[1:]], keep=1)

    volume = "，".join(
        [_volume(s.recent, today, 7), _volume(s.recent, today, 30), _rest(s.last[0], today)]
    )
    lines = [f"{TITLE}共{s.total_runs}次跑步。{volume}。"]
    lines += memories
    keep = len(lines)
    if zones := heart_rate_zones(s.recent):
        lines.append(zones + "。")
    if bests := _bests(s):
        lines.append(bests + "。")
    runs = [_run_line(r, today) for r in s.last]
    lines.append("最近：" + "；".join(runs) + "。")
    return _fit(lines, keep=keep, runs=runs)


def _fit(lines: list[str], *, keep: int, runs: list[str] | None = None) -> str:
    def text() -> str:
        return "\n".join(lines)

    runs = list(runs or ())
    while len(text()) > MAX_CHARS and len(runs) > 1:
        runs.pop()
        lines[-1] = "最近：" + "；".join(runs) + "。"
    # then whole lines from the end, never the first `keep` (title, volume, memories)
    while len(text()) > MAX_CHARS and len(lines) > keep:
        lines.pop()
    out = text()
    return out if len(out) <= MAX_CHARS else out[: MAX_CHARS - 1] + "…"
