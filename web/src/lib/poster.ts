// Share posters, drawn on a canvas from decoded routes and numbers only (no images, no fonts
// fetched, so the canvas is never tainted). Laid out on a 360×640 logical page and rendered at
// `scale` (3 → 1080×1920, a phone-screen-sized PNG for Moments / Xiaohongshu).

import { heatLevel, HEAT_COLORS, yearGrid } from "./calendar";
import { COLORS, drawGrid, drawRoutesInRect, roundRectPath, type Ctx } from "./draw";
import { areasOf, routesOf } from "./geo";
import {
  formatDate,
  formatDuration,
  formatElevation,
  formatHeartRate,
  formatHours,
  formatMonth,
  formatPace,
  formatTotalKm,
  formatWeekday,
  runTitle,
} from "./format";
import type { Dashboard, Profile, Run } from "./types";

export const PAGE_W = 360;
export const PAGE_H = 640;

const FONT =
  '-apple-system, BlinkMacSystemFont, "SF Pro Display", "PingFang SC", "Hiragino Sans GB", "Noto Sans CJK SC", "Microsoft YaHei", "Helvetica Neue", Arial, sans-serif';

function font(ctx: Ctx, weight: number, size: number): void {
  ctx.font = `${weight} ${size}px ${FONT}`;
}

function text(
  ctx: Ctx,
  s: string,
  x: number,
  y: number,
  color: string,
  align: CanvasTextAlign = "left",
  maxWidth?: number,
): void {
  ctx.fillStyle = color;
  ctx.textAlign = align;
  ctx.textBaseline = "alphabetic";
  const fitted = maxWidth === undefined ? s : ellipsize(ctx, s, maxWidth);
  ctx.fillText(fitted, x, y);
}

/** `s` cut with "…" to fit `maxWidth` in the current font (long nicknames). */
export function ellipsize(ctx: Ctx, s: string, maxWidth: number): string {
  if (ctx.measureText(s).width <= maxWidth) return s;
  const chars = [...s];
  let lo = 0;
  let hi = chars.length;
  while (lo < hi) {
    const mid = Math.ceil((lo + hi) / 2);
    if (ctx.measureText(chars.slice(0, mid).join("") + "…").width <= maxWidth) lo = mid;
    else hi = mid - 1;
  }
  return chars.slice(0, lo).join("") + "…";
}

const CONTENT_W = PAGE_W - 48;

function background(ctx: Ctx): void {
  const g = ctx.createLinearGradient(0, 0, 0, PAGE_H);
  g.addColorStop(0, "#0b1017");
  g.addColorStop(0.55, COLORS.bg);
  g.addColorStop(1, "#050608");
  ctx.fillStyle = g;
  ctx.fillRect(0, 0, PAGE_W, PAGE_H);
  drawGrid(ctx, PAGE_W, PAGE_H, 24);
  const glow = ctx.createRadialGradient(PAGE_W * 0.8, 60, 0, PAGE_W * 0.8, 60, 260);
  glow.addColorStop(0, "rgba(198, 255, 61, 0.10)");
  glow.addColorStop(1, "rgba(198, 255, 61, 0)");
  ctx.fillStyle = glow;
  ctx.fillRect(0, 0, PAGE_W, PAGE_H);
}

function brand(ctx: Ctx, y: number): void {
  // the W mark
  ctx.save();
  ctx.strokeStyle = COLORS.lime;
  ctx.lineWidth = 2.4;
  ctx.lineCap = "round";
  ctx.lineJoin = "round";
  ctx.beginPath();
  ctx.moveTo(24, y - 11);
  ctx.lineTo(28, y);
  ctx.lineTo(32, y - 7);
  ctx.lineTo(36, y);
  ctx.lineTo(40, y - 11);
  ctx.stroke();
  ctx.restore();
  font(ctx, 800, 13);
  text(ctx, "COACH W", 48, y, COLORS.text);
}

function footer(ctx: Ctx, shareUrl?: string): void {
  ctx.fillStyle = "rgba(255,255,255,0.08)";
  ctx.fillRect(24, PAGE_H - 52, PAGE_W - 48, 1);
  const url = shareUrl?.replace(/^https?:\/\//, "") ?? "";
  font(ctx, 500, 10);
  const urlW = url ? ctx.measureText(url).width : 0;
  font(ctx, 600, 10);
  // a long handle (up to 30 characters) leaves room only for the short brand, then gets cut
  const full = "Coach W · 实时语音跑步教练";
  const brandText = urlW + ctx.measureText(full).width + 12 <= CONTENT_W ? full : "Coach W";
  const brandW = ctx.measureText(brandText).width;
  text(ctx, brandText, 24, PAGE_H - 28, COLORS.muted);
  if (url) {
    font(ctx, 500, 10);
    text(ctx, url, PAGE_W - 24, PAGE_H - 28, COLORS.lime, "right", CONTENT_W - brandW - 12);
  }
}

/** A number with its unit and label, kept inside a column `width` wide. */
function stat(ctx: Ctx, x: number, y: number, value: string, label: string, unit = "", width = 100, size = 20): void {
  font(ctx, 600, 10);
  const unitW = unit ? ctx.measureText(unit).width + 3 : 0;
  font(ctx, 800, size);
  let s = size;
  while (s > 12 && ctx.measureText(value).width + unitW > width - 6) {
    s -= 1;
    font(ctx, 800, s);
  }
  text(ctx, value, x, y, COLORS.text, "left", width - 6 - unitW);
  if (unit) {
    const w = Math.min(ctx.measureText(value).width, width - 6 - unitW);
    font(ctx, 600, 10);
    text(ctx, unit, x + w + 3, y, COLORS.muted);
  }
  font(ctx, 500, 10);
  text(ctx, label, x, y + 16, COLORS.muted, "left", width - 6);
}

function owner(profile: Profile): string {
  return profile.display_name || (profile.handle ? `@${profile.handle}` : "我的跑步");
}

export interface PosterOptions {
  shareUrl?: string;
  /** One warm line from lib/story.ts, drawn above the footer. */
  quote?: string;
  /** A milestone badge for a single run ("半马达成"), drawn right of the title. */
  badge?: string;
}

/** The poster's one-line quote: a short lime bar, then the line, cut to the content width. */
function quoteLine(ctx: Ctx, quote: string | undefined, y: number): void {
  if (!quote) return;
  ctx.fillStyle = COLORS.lime;
  ctx.fillRect(24, y - 10, 3, 12);
  font(ctx, 600, 12);
  text(ctx, quote, 34, y, "rgba(243, 247, 250, 0.86)", "left", CONTENT_W - 10);
}

/** A rounded lime pill right-aligned at `right`, returning its left edge. */
function badgePill(ctx: Ctx, label: string, right: number, y: number): number {
  font(ctx, 700, 10);
  const w = Math.min(ctx.measureText(label).width + 16, 140);
  const x = right - w;
  ctx.save();
  roundRectPath(ctx, x, y - 13, w, 18, 9);
  ctx.fillStyle = "rgba(198, 255, 61, 0.14)";
  ctx.fill();
  ctx.strokeStyle = "rgba(198, 255, 61, 0.55)";
  ctx.lineWidth = 1;
  ctx.stroke();
  ctx.restore();
  text(ctx, label, x + w / 2, y, COLORS.lime, "center", w - 12);
  return x;
}

export function drawYearPoster(ctx: Ctx, d: Dashboard, opts: PosterOptions = {}): void {
  background(ctx);
  brand(ctx, 40);
  font(ctx, 600, 11);
  text(ctx, d.year === "all" ? "ALL TIME" : `${d.year} RUNNING`, PAGE_W - 24, 40, COLORS.muted, "right");

  font(ctx, 700, 15);
  text(ctx, owner(d.profile), 24, 76, COLORS.text, "left", CONTENT_W);
  font(ctx, 500, 11);
  text(ctx, d.year === "all" ? "全部跑步" : `${d.year} 年度跑步`, 24, 94, COLORS.muted);

  // routes of the main area
  const areas = areasOf(routesOf(d.runs));
  const mapRect = { x: 24, y: 108, w: PAGE_W - 48, h: 212, pad: 18 };
  ctx.save();
  roundRectPath(ctx, mapRect.x, mapRect.y, mapRect.w, mapRect.h, 14);
  ctx.fillStyle = "rgba(13, 18, 25, 0.85)";
  ctx.fill();
  ctx.strokeStyle = "rgba(255,255,255,0.06)";
  ctx.stroke();
  ctx.restore();
  if (areas.length) {
    drawRoutesInRect(ctx, areas[0].routes, areas[0].box, mapRect, { width: 1.1, glow: 4, alpha: 0.75 });
    font(ctx, 500, 9);
    text(ctx, `${areas[0].routes.length} 条路线`, mapRect.x + mapRect.w - 12, mapRect.y + mapRect.h - 12, COLORS.faint, "right");
  } else {
    font(ctx, 600, 12);
    text(ctx, "暂无室外轨迹", PAGE_W / 2, mapRect.y + mapRect.h / 2, COLORS.faint, "center");
  }

  // the big number
  const s = d.summary;
  font(ctx, 900, 64);
  const km = formatTotalKm(s.total_distance_km);
  text(ctx, km, 22, 392, COLORS.lime, "left", CONTENT_W - 40);
  const kmW = ctx.measureText(km).width;
  font(ctx, 800, 16);
  text(ctx, "KM", 22 + kmW + 6, 392, COLORS.text);

  const col = CONTENT_W / 3;
  stat(ctx, 24, 428, String(s.run_count), "跑步次数", "次", col);
  stat(ctx, 24 + col, 428, formatHours(s.total_duration_s), "总时长", "h", col);
  stat(ctx, 24 + col * 2, 428, formatPace(s.avg_pace_s_per_km), "平均配速", "/km", col);
  stat(ctx, 24, 472, String(s.active_days), "活跃天数", "天", col);
  stat(ctx, 24 + col, 472, formatHeartRate(s.avg_heart_rate), "平均心率", "bpm", col);
  stat(ctx, 24 + col * 2, 472, s.longest_run ? (s.longest_run.distance_m / 1000).toFixed(1) : "--", "最长单次", "km", col);
  quoteLine(ctx, opts.quote, 516);

  // heatmap for a year, monthly bars for all time
  const top = 536;
  if (d.year !== "all") {
    const grid = yearGrid(d.year, d.heatmap);
    const cell = (PAGE_W - 48) / grid.weeks;
    for (const c of grid.cells) {
      ctx.fillStyle = HEAT_COLORS[heatLevel(c.km)];
      ctx.fillRect(24 + c.col * cell, top + c.row * cell, cell - 1, cell - 1);
    }
  } else {
    const months = d.monthly.slice(-24);
    const max = Math.max(1, ...months.map((m) => m.distance_km));
    const bw = (PAGE_W - 48) / Math.max(months.length, 12);
    months.forEach((m, i) => {
      const h = Math.max(1.5, (m.distance_km / max) * 40);
      ctx.fillStyle = m.distance_km === max ? COLORS.lime : "rgba(198, 255, 61, 0.45)";
      ctx.fillRect(24 + i * bw, top + 42 - h, Math.max(1, bw - 2), h);
    });
    if (months.length) {
      font(ctx, 500, 8);
      text(ctx, formatMonth(months[0].month), 24, top + 54, COLORS.faint);
      text(ctx, formatMonth(months[months.length - 1].month), PAGE_W - 24, top + 54, COLORS.faint, "right");
    }
  }
  footer(ctx, opts.shareUrl);
}

export function drawRunPoster(ctx: Ctx, run: Run, profile: Profile, opts: PosterOptions = {}): void {
  background(ctx);
  brand(ctx, 40);
  font(ctx, 600, 11);
  text(ctx, formatDate(run.local_date), PAGE_W - 24, 40, COLORS.muted, "right");

  const titleRight = opts.badge ? badgePill(ctx, opts.badge, PAGE_W - 24, 76) - 8 : PAGE_W - 24;
  font(ctx, 700, 15);
  text(ctx, runTitle(run.start_local, run.is_indoor), 24, 76, COLORS.text, "left", titleRight - 24);
  font(ctx, 500, 11);
  const weekday = ` · ${formatWeekday(run.local_date)}`;
  const nameW = CONTENT_W - ctx.measureText(weekday).width;
  text(ctx, ellipsize(ctx, owner(profile), nameW) + weekday, 24, 94, COLORS.muted, "left", CONTENT_W);

  const rect = { x: 24, y: 108, w: CONTENT_W, h: 248, pad: 30 };
  const routes = routesOf([run]);
  if (routes.length) {
    drawRoutesInRect(ctx, routes, routes[0].box, rect, {
      color: COLORS.lime,
      width: 3.2,
      glow: 14,
      alpha: 1,
    });
  } else {
    // indoor run or no route left after the privacy trim: a pulse line instead
    ctx.save();
    ctx.strokeStyle = COLORS.cyan;
    ctx.lineWidth = 2.5;
    ctx.lineJoin = "round";
    ctx.globalAlpha = 0.9;
    ctx.beginPath();
    const midY = rect.y + rect.h / 2;
    const pts = [0, 0.3, 0.36, 0.42, 0.48, 0.54, 0.6, 1];
    const ys = [0, 0, -50, 46, -24, 12, 0, 0];
    pts.forEach((p, i) => {
      const x = rect.x + p * rect.w;
      if (i === 0) ctx.moveTo(x, midY + ys[i]);
      else ctx.lineTo(x, midY + ys[i]);
    });
    ctx.stroke();
    ctx.restore();
    font(ctx, 600, 12);
    text(ctx, run.is_indoor ? "室内跑 · 无路线" : "路线已隐藏", PAGE_W / 2, midY + 86, COLORS.muted, "center");
  }

  font(ctx, 900, 72);
  const km = (run.distance_m / 1000).toFixed(2);
  text(ctx, km, 22, 432, COLORS.lime);
  const kmW = ctx.measureText(km).width;
  font(ctx, 800, 16);
  text(ctx, "KM", 22 + kmW + 6, 432, COLORS.text);

  // 2×2: a 7-character H:MM:SS needs more than a quarter of the page (COCH-27 review)
  const col = CONTENT_W / 2;
  stat(ctx, 24, 476, formatPace(run.avg_pace_s_per_km), "配速", "/km", col, 22);
  stat(ctx, 24 + col, 476, formatDuration(run.duration_s), "时长", "", col, 22);
  stat(ctx, 24, 520, formatHeartRate(run.avg_heart_rate), "平均心率", "bpm", col, 22);
  stat(ctx, 24 + col, 520, formatElevation(run.elevation_gain_m), "爬升", "m", col, 22);
  quoteLine(ctx, opts.quote, 566);
  footer(ctx, opts.shareUrl);
}

export type PosterSpec =
  | ({ kind: "year"; dashboard: Dashboard } & PosterOptions)
  | ({ kind: "run"; run: Run; profile: Profile } & PosterOptions);

export interface CanvasLike {
  width: number;
  height: number;
  getContext(type: "2d"): unknown;
}

/** Draw a poster on `canvas` at `scale` (the canvas is resized to PAGE × scale). */
export function paintPoster<C extends CanvasLike>(canvas: C, spec: PosterSpec, scale = 3): C {
  canvas.width = PAGE_W * scale;
  canvas.height = PAGE_H * scale;
  const ctx = canvas.getContext("2d") as Ctx;
  ctx.setTransform(scale, 0, 0, scale, 0, 0);
  const opts: PosterOptions = { shareUrl: spec.shareUrl, quote: spec.quote, badge: spec.badge };
  if (spec.kind === "year") drawYearPoster(ctx, spec.dashboard, opts);
  else drawRunPoster(ctx, spec.run, spec.profile, opts);
  return canvas;
}

export function posterBlob(canvas: HTMLCanvasElement): Promise<Blob> {
  return new Promise((resolve, reject) => {
    canvas.toBlob((b) => (b && b.size > 0 ? resolve(b) : reject(new Error("empty PNG"))), "image/png");
  });
}

export function posterFileName(spec: PosterSpec): string {
  if (spec.kind === "run") return `coachw-run-${spec.run.local_date}.png`;
  return `coachw-${spec.dashboard.year === "all" ? "all-time" : spec.dashboard.year}.png`;
}
