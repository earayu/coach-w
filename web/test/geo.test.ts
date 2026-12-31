import { describe, expect, it } from "vitest";
import { yearGrid, heatLevel, heatYears } from "../src/lib/calendar";
import { areasOf, fit, hitTest, routesOf, toScreen } from "../src/lib/geo";
import { encodePolyline } from "../src/lib/polyline";
import type { Run } from "../src/lib/types";

function run(id: string, pts: [number, number][] | null, indoor = false): Run {
  return {
    id,
    local_date: "2026-05-03",
    start_local: "2026-05-03T06:41:00+08:00",
    distance_m: 5000,
    duration_s: 1500,
    avg_pace_s_per_km: 300,
    avg_heart_rate: 150,
    elevation_gain_m: 10,
    is_indoor: indoor,
    summary_polyline: pts ? encodePolyline(pts) : null,
  };
}

describe("routes", () => {
  const home: [number, number][] = [
    [22.33, 114.17],
    [22.34, 114.18],
    [22.35, 114.17],
  ];
  const trip: [number, number][] = [
    [31.23, 121.47],
    [31.24, 121.48],
  ];

  it("skips indoor runs and runs without a route", () => {
    const routes = routesOf([run("a", home), run("b", null, true), run("c", null), run("d", [[1, 1]])]);
    expect(routes.map((r) => r.run.id)).toEqual(["a"]);
  });

  it("groups routes by city, biggest first", () => {
    const areas = areasOf(routesOf([run("t", trip), run("a", home), run("b", home)]));
    expect(areas.map((a) => a.routes.map((r) => r.run.id))).toEqual([["a", "b"], ["t"]]);
  });

  it("fits a box into the view and hits the nearest route", () => {
    const routes = routesOf([run("a", home)]);
    const v = fit(routes[0].box, 300, 200, 20);
    for (const p of routes[0].points) {
      const [x, y] = toScreen(p, v);
      expect(x).toBeGreaterThanOrEqual(19.9);
      expect(x).toBeLessThanOrEqual(280.1);
      expect(y).toBeGreaterThanOrEqual(19.9);
      expect(y).toBeLessThanOrEqual(180.1);
    }
    const onRoute = toScreen(routes[0].points[1], v);
    expect(hitTest(routes, v, [onRoute[0] + 3, onRoute[1]])?.run.id).toBe("a");
    expect(hitTest(routes, v, [0, 0])).toBeNull();
  });
});

describe("heatmap calendar", () => {
  it("lays a year out in Monday-first weeks", () => {
    const g = yearGrid(2026, [{ date: "2026-01-01", distance_km: 5.2, count: 1 }]);
    expect(g.cells).toHaveLength(365);
    expect(g.cells[0]).toMatchObject({ date: "2026-01-01", col: 0, row: 3, km: 5.2, count: 1 });
    expect(g.weeks).toBe(53);
    expect(g.monthStarts[0]).toEqual({ col: 0, month: 1 });
    expect(yearGrid(2024, []).cells).toHaveLength(366);
  });

  it("buckets distance and picks years", () => {
    expect([0, 2, 5, 8, 12, 21].map(heatLevel)).toEqual([0, 1, 2, 3, 4, 5]);
    const days = [
      { date: "2024-01-01", distance_km: 1, count: 1 },
      { date: "2026-01-01", distance_km: 1, count: 1 },
    ];
    expect(heatYears(days, "all")).toEqual([2026, 2024]);
    expect(heatYears(days, 2025)).toEqual([2025]);
  });
});
