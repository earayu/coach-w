// Warm, restrained Chinese copy written from the runner's real numbers (COCH-34): the page
// headline, the subtitle, 2–3 highlight capsules, a one-line quote for every poster and a
// milestone badge for a single run. Pure functions: every number comes from the dashboard, nothing
// is made up, and a highlight only appears when the data really shows it.

import { formatMonth, formatTotalKm } from "./format";
import type { Dashboard, HeatDay, Run } from "./types";

export const MARATHON_KM = 42.195;
export const HALF_MARATHON_KM = 21.0975;

export const EMPTY_STORY = {
  title: "你的第一条荧光轨迹正在路上",
  body: "跑完第一步，这里会为你点亮。",
};

/** How many full marathons `km` is, one decimal: 751.7 → "17.8". */
export function marathons(km: number): string {
  return (Math.max(0, km) / MARATHON_KM).toFixed(1);
}

type Scope = "all" | number;

/** The page's big emotional line for a total distance. */
export function distanceHeadline(km: number, scope: Scope = "all"): string {
  if (!Number.isFinite(km) || km <= 0) return EMPTY_STORY.title;
  if (km < MARATHON_KM) return "每一公里都在重塑自己，你已经迈出了最难的起步";
  if (km < 200) return `相当于跑完 ${marathons(km)} 个全程马拉松，脚步已经有了惯性`;
  if (km < 1000) return `${formatTotalKm(km)} km —— 相当于连续跑完 ${marathons(km)} 个全马，把坚持写进了日常`;
  return scope === "all"
    ? "千公里跑者！你用双脚丈量出一座城市到另一座城市的距离"
    : "千公里跑者！这一年，你用双脚丈量出一座城市到另一座城市的距离";
}

/** The quieter line under the headline. */
export function subline(d: Dashboard): string {
  const days = d.summary.active_days;
  if (!d.summary.run_count) return EMPTY_STORY.body;
  if (d.year === "all") return days > 1 ? `一路跑来，有 ${days} 个日子你选择了出门` : "第一天出门奔跑，故事从这里开始";
  return days > 1 ? `${d.year} 年，你在 ${days} 个日子里出门奔跑` : `${d.year} 年，你迈出了第一步`;
}

/** Local hour of a run from "2026-05-03T06:41:00+08:00", or null. */
export function startHour(run: Pick<Run, "start_local">): number | null {
  const m = /T(\d{2}):/.exec(run.start_local ?? "");
  if (!m) return null;
  const h = Number(m[1]);
  return h >= 0 && h < 24 ? h : null;
}

export type Milestone = "full" | "half" | "ten";

export function milestoneOf(distanceM: number | null | undefined): Milestone | null {
  const km = (distanceM ?? 0) / 1000;
  if (km >= MARATHON_KM) return "full";
  if (km >= HALF_MARATHON_KM) return "half";
  if (km >= 10) return "ten";
  return null;
}

const MILESTONE_TEXT: Record<Milestone, { label: string; emoji: string }> = {
  full: { label: "全马征服者", emoji: "🏆" },
  half: { label: "半马达成", emoji: "🏅" },
  ten: { label: "十公里俱乐部", emoji: "" },
};

/** A single run's badge, text only (posters have no emoji font): "半马达成". */
export function runBadge(run: Pick<Run, "distance_m">): string | null {
  const m = milestoneOf(run.distance_m);
  return m ? MILESTONE_TEXT[m].label : null;
}

export type Habit = "morning" | "night";

/** Morning (05–08 h) or night (20–23 h) runner, when at least 40% of 3+ runs say so. */
export function habitOf(runs: Pick<Run, "start_local">[]): Habit | null {
  const hours = runs.map(startHour).filter((h): h is number => h !== null);
  if (hours.length < 3) return null;
  const morning = hours.filter((h) => h >= 5 && h <= 8).length / hours.length;
  const night = hours.filter((h) => h >= 20).length / hours.length;
  if (morning >= 0.4 && morning >= night) return "morning";
  if (night >= 0.4) return "night";
  return null;
}

/** The longest run of consecutive calendar days with a run. */
export function longestStreak(days: Pick<HeatDay, "date" | "count">[]): number {
  const dayNumbers = [
    ...new Set(
      days
        .filter((d) => d.count > 0)
        .map((d) => {
          const [y, m, dd] = d.date.slice(0, 10).split("-").map(Number);
          return Date.UTC(y, m - 1, dd) / 86_400_000;
        }),
    ),
  ].sort((a, b) => a - b);
  let best = 0;
  let cur = 0;
  for (let i = 0; i < dayNumbers.length; i++) {
    cur = i > 0 && dayNumbers[i] === dayNumbers[i - 1] + 1 ? cur + 1 : 1;
    best = Math.max(best, cur);
  }
  return best;
}

export interface Highlight {
  kind: "milestone" | "month" | "habit" | "streak" | "days";
  text: string;
}

/** Up to `max` true highlights, most striking first. */
export function highlights(d: Dashboard, max = 3): Highlight[] {
  const s = d.summary;
  if (!s.run_count) return [];
  const out: Highlight[] = [];

  const m = milestoneOf(s.longest_run?.distance_m);
  if (m) {
    const t = MILESTONE_TEXT[m];
    out.push({ kind: "milestone", text: t.emoji ? `${t.label} ${t.emoji}` : t.label });
  }

  const hot = s.hottest_month;
  if (hot && d.monthly.length >= 2 && hot.distance_km >= 10) {
    const month = d.year === "all" ? formatMonth(hot.month) : `${Number(hot.month.slice(5, 7))} 月`;
    const km = formatTotalKm(hot.distance_km);
    out.push({ kind: "month", text: hot.distance_km >= 30 ? `${month}火力全开，单月狂飙 ${km} km` : `${month}最投入，跑了 ${km} km` });
  }

  const habit = habitOf(d.runs);
  if (habit === "morning") out.push({ kind: "habit", text: "晨光开跑派 🌅" });
  if (habit === "night") out.push({ kind: "habit", text: "夜色里的自律者 🌙" });

  const streak = longestStreak(d.heatmap);
  if (streak >= 3) out.push({ kind: "streak", text: `连续 ${streak} 天出门奔跑` });

  if (s.active_days >= 2) out.push({ kind: "days", text: `${s.active_days} 个日子在路上` });

  return out.slice(0, max);
}

/** The short line at the bottom of a year / all-time poster. */
export function yearQuote(d: Dashboard): string {
  const km = d.summary.total_distance_km;
  if (!d.summary.run_count || !(km > 0)) return "第一条荧光轨迹，正在路上";
  if (km < MARATHON_KM) return "每一公里，都在重塑自己";
  if (km < 200) return `相当于 ${marathons(km)} 个全马，脚步有了惯性`;
  if (km < 1000) return `相当于 ${marathons(km)} 个全马，坚持写进了日常`;
  return "千公里，丈量过一座城到另一座城";
}

export type RunRole = "latest" | "selected" | "longest" | "fastest";

/** The short line at the bottom of a single-run poster. */
export function runQuote(run: Run, role: RunRole = "latest"): string {
  if (role === "longest") return "目前最远的一次，记住这种感觉";
  if (role === "fastest") return "目前最快的一次，身体记得这份轻盈";
  const m = milestoneOf(run.distance_m);
  if (m === "full") return "42.195 公里，每一步都算数";
  if (m === "half") return "半程马拉松，和自己的约定兑现了";
  if (m === "ten") return "十公里，是坚持给的底气";
  if (run.is_indoor) return "室内的每一步，也一样算数";
  const h = startHour(run);
  if (h !== null && h >= 5 && h <= 8) return "城市还没醒，你已经在路上";
  if (h !== null && (h >= 20 || h < 5)) return "夜色很安静，脚步很坚定";
  return "又一次出发，身体会记住这一程";
}
