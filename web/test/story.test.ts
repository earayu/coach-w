import { describe, expect, it } from "vitest";
import { dashboardOf, makeRuns } from "../scripts/fixture.mjs";
import { normalize } from "../src/lib/api";
import { formatTotalKm } from "../src/lib/format";
import {
  distanceHeadline,
  EMPTY_STORY,
  habitOf,
  highlights,
  longestStreak,
  marathons,
  milestoneOf,
  runBadge,
  runQuote,
  startHour,
  subline,
  yearQuote,
} from "../src/lib/story";
import type { Dashboard, Run } from "../src/lib/types";

const runs = makeRuns(112) as Run[];
const all = dashboardOf(runs, "all") as Dashboard;
const y2026 = dashboardOf(runs, 2026) as Dashboard;

function run(over: Partial<Run> = {}): Run {
  return {
    id: "r1",
    local_date: "2026-05-03",
    start_local: "2026-05-03T12:10:00+08:00",
    distance_m: 5000,
    duration_s: 1600,
    avg_pace_s_per_km: 320,
    avg_heart_rate: 150,
    elevation_gain_m: 10,
    is_indoor: false,
    summary_polyline: null,
    ...over,
  };
}

const oneRun = dashboardOf([run()], 2026) as Dashboard;
const empty = normalize({ year: 2026 });

describe("distance headline", () => {
  it.each([
    [0, EMPTY_STORY.title],
    [12.3, "每一公里都在重塑自己，你已经迈出了最难的起步"],
    [42.195, "相当于跑完 1.0 个全程马拉松，脚步已经有了惯性"],
    [86.4, "相当于跑完 2.0 个全程马拉松，脚步已经有了惯性"],
    [751.7, "752 km —— 相当于连续跑完 17.8 个全马，把坚持写进了日常"],
  ])("%s km", (km, line) => {
    expect(distanceHeadline(km, 2026)).toBe(line);
  });

  it("says city to city past 1000 km, and only says 'this year' for a year", () => {
    expect(distanceHeadline(1204, 2026)).toContain("这一年");
    expect(distanceHeadline(1204, "all")).not.toContain("一年");
    expect(distanceHeadline(1204, "all")).toContain("千公里跑者");
  });

  it("counts marathons from the real total", () => {
    expect(marathons(751.7)).toBe("17.8");
    expect(marathons(-3)).toBe("0.0");
  });

  it("is never NaN for missing numbers", () => {
    expect(distanceHeadline(Number.NaN)).toBe(EMPTY_STORY.title);
  });
});

describe("milestones", () => {
  it.each([
    [9999, null, null],
    [10000, "ten", "十公里俱乐部"],
    [21097, "ten", "十公里俱乐部"],
    [21097.5, "half", "半马达成"],
    [21110, "half", "半马达成"],
    [42195, "full", "全马征服者"],
  ])("%s m", (m, kind, badge) => {
    expect(milestoneOf(m)).toBe(kind);
    expect(runBadge({ distance_m: m })).toBe(badge);
  });
});

describe("habits and streaks", () => {
  const at = (h: number) => run({ start_local: `2026-05-03T${String(h).padStart(2, "0")}:00:00+08:00` });

  it("reads the local hour", () => {
    expect(startHour(at(6))).toBe(6);
    expect(startHour({ start_local: "" })).toBeNull();
  });

  it("finds morning and night runners, and stays quiet otherwise", () => {
    expect(habitOf([at(5), at(6), at(8), at(18)])).toBe("morning");
    expect(habitOf([at(21), at(22), at(23), at(12)])).toBe("night");
    expect(habitOf([at(12), at(13), at(15), at(6)])).toBeNull();
    expect(habitOf([at(6), at(6)])).toBeNull(); // too few runs to call it a habit
  });

  it("counts consecutive days", () => {
    const days = ["2026-01-30", "2026-01-31", "2026-02-01", "2026-02-03"].map((date) => ({ date, count: 1 }));
    expect(longestStreak(days)).toBe(3);
    expect(longestStreak([])).toBe(0);
  });
});

describe("highlights", () => {
  it("has none for a runner without runs", () => {
    expect(highlights(empty)).toEqual([]);
    expect(subline(empty)).toBe(EMPTY_STORY.body);
  });

  it("does not invent anything for a single 5 km run", () => {
    expect(highlights(oneRun)).toEqual([]);
    expect(subline(oneRun)).toBe("2026 年，你迈出了第一步");
    expect(distanceHeadline(oneRun.summary.total_distance_km, 2026)).toContain("最难的起步");
  });

  it("puts a half marathon first and keeps to three", () => {
    const h = highlights(all);
    expect(h.length).toBeGreaterThanOrEqual(2);
    expect(h.length).toBeLessThanOrEqual(3);
    expect(h[0]).toEqual({ kind: "milestone", text: "半马达成 🏅" });
  });

  it("names the real hottest month with its real distance", () => {
    const month = highlights(y2026).find((h) => h.kind === "month")!;
    const hot = y2026.summary.hottest_month!;
    expect(month.text).toContain(`${Number(hot.month.slice(5))} 月`);
    expect(month.text).toContain(`${formatTotalKm(hot.distance_km)} km`);
    expect(highlights(all).find((h) => h.kind === "month")?.text).toMatch(/^\d{4}年\d{1,2}月/);
  });

  it("crowns a marathoner", () => {
    const d = dashboardOf([run({ distance_m: 42300 }), run({ id: "r2", local_date: "2026-05-04" })], 2026) as Dashboard;
    expect(highlights(d)[0].text).toBe("全马征服者 🏆");
  });
});

describe("poster quotes", () => {
  it("fits the year / all-time poster to the distance", () => {
    expect(yearQuote(empty)).toBe("第一条荧光轨迹，正在路上");
    expect(yearQuote(oneRun)).toBe("每一公里，都在重塑自己");
    expect(yearQuote(all)).toContain(`${marathons(all.summary.total_distance_km)} 个全马`);
  });

  it("fits a run poster to the run", () => {
    expect(runQuote(run({ distance_m: 42195 }))).toContain("42.195");
    expect(runQuote(run({ distance_m: 21110 }))).toContain("半程马拉松");
    expect(runQuote(run({ distance_m: 10200 }))).toContain("十公里");
    expect(runQuote(run({ is_indoor: true }))).toContain("室内");
    expect(runQuote(run({ start_local: "2026-05-03T06:00:00+08:00" }))).toContain("城市还没醒");
    expect(runQuote(run({ start_local: "2026-05-03T21:30:00+08:00" }))).toContain("夜色");
    expect(runQuote(run(), "longest")).toContain("最远");
    expect(runQuote(run(), "fastest")).toContain("最快");
  });

  it("keeps every quote short and free of Latin words", () => {
    const quotes = [
      yearQuote(empty),
      yearQuote(oneRun),
      yearQuote(all),
      yearQuote({ ...all, summary: { ...all.summary, total_distance_km: 1500 } }),
      ...runs.slice(0, 30).map((r) => runQuote(r)),
    ];
    for (const q of quotes) {
      expect([...q].length, q).toBeLessThanOrEqual(20);
      expect(q, q).not.toMatch(/[A-Za-z]/);
    }
  });
});
