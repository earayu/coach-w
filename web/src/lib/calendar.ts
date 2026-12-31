// The contribution heatmap: one column per week (Monday first), one row per weekday.

import type { HeatDay } from "./types";

export const HEAT_COLORS = ["#141b24", "#1f4d2a", "#2f7a32", "#5fb233", "#9be03a", "#c6ff3d"];

/** 0 = no run; 1–5 by the day's distance. */
export function heatLevel(km: number): number {
  if (!km || km <= 0) return 0;
  if (km < 3) return 1;
  if (km < 6) return 2;
  if (km < 10) return 3;
  if (km < 16) return 4;
  return 5;
}

export interface Cell {
  date: string;
  col: number;
  row: number; // 0 = Monday
  km: number;
  count: number;
}

export interface YearGrid {
  year: number;
  weeks: number;
  cells: Cell[];
  monthStarts: { col: number; month: number }[];
}

function iso(d: Date): string {
  return d.toISOString().slice(0, 10);
}

export function yearGrid(year: number, days: HeatDay[]): YearGrid {
  const byDate = new Map(days.map((d) => [d.date, d]));
  const jan1 = new Date(Date.UTC(year, 0, 1));
  const offset = (jan1.getUTCDay() + 6) % 7; // Monday = 0
  const cells: Cell[] = [];
  const monthStarts: { col: number; month: number }[] = [];
  for (let d = new Date(jan1); d.getUTCFullYear() === year; d.setUTCDate(d.getUTCDate() + 1)) {
    const dayIndex = Math.round((d.getTime() - jan1.getTime()) / 86400000) + offset;
    const col = Math.floor(dayIndex / 7);
    const date = iso(d);
    if (d.getUTCDate() === 1) monthStarts.push({ col, month: d.getUTCMonth() + 1 });
    const hit = byDate.get(date);
    cells.push({ date, col, row: dayIndex % 7, km: hit?.distance_km ?? 0, count: hit?.count ?? 0 });
  }
  const weeks = cells[cells.length - 1].col + 1;
  return { year, weeks, cells, monthStarts };
}

/** Years shown for a heatmap: the chosen year, or (for "all") the most recent `limit` years. */
export function heatYears(days: HeatDay[], year: "all" | number, limit = 4): number[] {
  if (year !== "all") return [year];
  const years = [...new Set(days.map((d) => Number(d.date.slice(0, 4))))].sort((a, b) => b - a);
  return years.slice(0, limit);
}
