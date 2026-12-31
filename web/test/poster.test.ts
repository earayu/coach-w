// @vitest-environment node
import { createCanvas } from "@napi-rs/canvas";
import { describe, expect, it } from "vitest";
import { dashboardOf, makeRuns } from "../scripts/fixture.mjs";
import { normalize } from "../src/lib/api";
import { drawRunPoster, drawYearPoster, paintPoster, PAGE_H, PAGE_W, posterFileName, type PosterSpec } from "../src/lib/poster";
import type { Run } from "../src/lib/types";
import type { Dashboard } from "../src/lib/types";
import { galleryCards } from "../src/lib/autoPoster";
import { runBadge, runQuote, yearQuote } from "../src/lib/story";

const PNG = [137, 80, 78, 71, 13, 10, 26, 10];

function render(spec: PosterSpec, scale = 3) {
  const canvas = paintPoster(createCanvas(1, 1), spec, scale);
  const png = canvas.toBuffer("image/png");
  return { png, width: png.readUInt32BE(16), height: png.readUInt32BE(20) };
}

const runs = makeRuns(112);
const all = dashboardOf(runs, "all") as Dashboard;
const year = dashboardOf(runs, 2026) as Dashboard;

describe("posters", () => {
  it.each([
    ["all-time", { kind: "year", dashboard: all, shareUrl: "https://coach.example.com/u/demo" }],
    ["one year", { kind: "year", dashboard: year }],
    ["outdoor run", { kind: "run", run: runs.find((r) => !r.is_indoor)!, profile: all.profile }],
    ["indoor run", { kind: "run", run: runs.find((r) => r.is_indoor)!, profile: all.profile }],
    ["no runs", { kind: "year", dashboard: normalize({ year: 2026 }) }],
    ["year with its quote", { kind: "year", dashboard: year, quote: yearQuote(year) }],
    ["half marathon with badge and quote", { kind: "run", run: runs[0], profile: all.profile, quote: runQuote(runs[0]), badge: runBadge(runs[0])! }],
  ] as [string, PosterSpec][])("%s exports a non-empty 1080×1920 PNG", (_, spec) => {
    const { png, width, height } = render(spec);
    expect([...png.subarray(0, 8)]).toEqual(PNG);
    expect(width).toBe(PAGE_W * 3);
    expect(height).toBe(PAGE_H * 3);
    expect(png.length).toBeGreaterThan(10_000);
  });

  it("renders at 2x too", () => {
    const { width, height } = render({ kind: "year", dashboard: year }, 2);
    expect([width, height]).toEqual([720, 1280]);
  });

  it("names files without personal data", () => {
    expect(posterFileName({ kind: "year", dashboard: all })).toBe("coachw-all-time.png");
    expect(posterFileName({ kind: "run", run: runs[0], profile: all.profile })).toBe(`coachw-run-${runs[0].local_date}.png`);
  });
});

interface Drawn {
  text: string;
  left: number;
  right: number;
  y: number;
}

/** Draw on a real canvas while recording where every piece of text lands. */
function layout(draw: (ctx: CanvasRenderingContext2D) => void): Drawn[] {
  const ctx = createCanvas(PAGE_W, PAGE_H).getContext("2d") as unknown as CanvasRenderingContext2D;
  const drawn: Drawn[] = [];
  const fill = ctx.fillText.bind(ctx);
  ctx.fillText = (t: string, x: number, y: number, maxWidth?: number) => {
    const w = Math.min(ctx.measureText(t).width, maxWidth ?? Infinity);
    const left = ctx.textAlign === "center" ? x - w / 2 : ctx.textAlign === "right" || ctx.textAlign === "end" ? x - w : x;
    drawn.push({ text: t, left, right: left + w, y });
    fill(t, x, y, maxWidth);
  };
  draw(ctx);
  return drawn;
}

function expectNoCollisions(drawn: Drawn[]) {
  for (const d of drawn) {
    expect(d.left, d.text).toBeGreaterThanOrEqual(20);
    expect(d.right, d.text).toBeLessThanOrEqual(PAGE_W - 20);
  }
  for (let i = 0; i < drawn.length; i++) {
    for (let j = i + 1; j < drawn.length; j++) {
      const a = drawn[i];
      const b = drawn[j];
      if (Math.abs(a.y - b.y) > 4) continue;
      const overlap = Math.min(a.right, b.right) - Math.max(a.left, b.left);
      expect(overlap, `"${a.text}" and "${b.text}" collide`).toBeLessThanOrEqual(0);
    }
  }
}

const longName = "一个名字特别特别特别特别特别特别长的半程马拉松跑者阿杰";
// Latin glyphs measure the same with or without a CJK font installed (CI has none).
const longLatinName = "Alexandria-Maximiliana Featherstonehaugh-Worthington the Third";
const halfMarathon: Run = {
  ...runs.find((r) => !r.is_indoor)!,
  distance_m: 21110,
  duration_s: 10166, // 2:49:26
  avg_pace_s_per_km: 482,
  avg_heart_rate: 162,
  elevation_gain_m: 1234,
};

describe("poster layout", () => {
  it("keeps a 2:49:26 half marathon and a long nickname apart and inside the page", () => {
    const drawn = layout((ctx) => drawRunPoster(ctx, halfMarathon, { handle: "x", display_name: longName }, { shareUrl: "https://coach.example.com/u/a-very-long-handle-x" }));
    expect(drawn.some((d) => d.text === "2:49:26")).toBe(true);
    expectNoCollisions(drawn);
  });

  it("ellipsizes a nickname wider than the content area", () => {
    const drawn = layout((ctx) => drawRunPoster(ctx, halfMarathon, { handle: "x", display_name: longLatinName }, { shareUrl: "https://coach.example.com/u/x" }));
    expect(drawn.some((d) => d.text.startsWith("Alexandria") && d.text.includes("…"))).toBe(true);
    expectNoCollisions(drawn);
  });

  it("keeps the quote and the badge clear of every number", () => {
    const opts = { shareUrl: "https://coach.example.com/u/a-very-long-handle-x" };
    for (const name of [longName, longLatinName]) {
      const profile = { handle: "x", display_name: name };
      const run = layout((ctx) => drawRunPoster(ctx, halfMarathon, profile, { ...opts, quote: runQuote(halfMarathon), badge: runBadge(halfMarathon)! }));
      expect(run.some((d) => d.text === "半马达成")).toBe(true);
      expect(run.some((d) => d.text === runQuote(halfMarathon))).toBe(true);
      expectNoCollisions(run);
      const d = { ...all, profile };
      const yearDrawn = layout((ctx) => drawYearPoster(ctx, d, { ...opts, quote: yearQuote(d) }));
      expect(yearDrawn.some((t) => t.text === yearQuote(d))).toBe(true);
      expectNoCollisions(yearDrawn);
    }
  });

  it("draws every auto-generated gallery poster without collisions", () => {
    for (const c of galleryCards(all, null, "https://coach.example.com/u/demo")) {
      const s = c.spec;
      const drawn = layout((ctx) =>
        s.kind === "year" ? drawYearPoster(ctx, s.dashboard, s) : drawRunPoster(ctx, s.run, s.profile, s),
      );
      expectNoCollisions(drawn);
    }
  });

  it("keeps the year poster numbers apart with a long nickname", () => {
    for (const name of [longName, longLatinName]) {
      const d = { ...all, profile: { handle: "x", display_name: name } };
      expectNoCollisions(layout((ctx) => drawYearPoster(ctx, d)));
    }
  });
});
