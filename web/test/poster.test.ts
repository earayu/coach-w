// @vitest-environment node
import { createCanvas } from "@napi-rs/canvas";
import { describe, expect, it } from "vitest";
import { dashboardOf, makeRuns } from "../scripts/fixture.mjs";
import { normalize } from "../src/lib/api";
import { paintPoster, PAGE_H, PAGE_W, posterFileName, type PosterSpec } from "../src/lib/poster";
import type { Dashboard } from "../src/lib/types";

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
