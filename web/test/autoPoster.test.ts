import { afterEach, describe, expect, it, vi } from "vitest";
import { dashboardOf, makeRuns } from "../scripts/fixture.mjs";
import { createPosterCache, galleryCards, posterKey, type Schedule } from "../src/lib/autoPoster";
import type { PosterSpec } from "../src/lib/poster";
import type { Dashboard, Run } from "../src/lib/types";

const runs = makeRuns(112) as Run[];
const all = dashboardOf(runs, "all") as Dashboard;
const y2025 = dashboardOf(runs, 2025) as Dashboard;

/** A schedule that runs tasks only when the test says so, to watch the queue. */
function manualSchedule() {
  const tasks: (() => void)[] = [];
  const schedule: Schedule = (t) => void tasks.push(t);
  const tick = () => new Promise((r) => setTimeout(r, 0));
  const flush = async () => {
    await tick(); // jobs reach the schedule a microtask after they are asked for
    while (tasks.length) {
      tasks.shift()!();
      await tick();
    }
  };
  return { schedule, tasks, flush };
}

function setup(limit = 9) {
  const render = vi.fn(async (spec: PosterSpec) => new Blob([posterKey(spec)], { type: "image/png" }));
  const revoke = vi.fn();
  let n = 0;
  const s = manualSchedule();
  const cache = createPosterCache(render, { schedule: s.schedule, limit, objectUrl: () => `blob:${++n}`, revoke });
  return { cache, render, revoke, ...s };
}

afterEach(() => vi.restoreAllMocks());

describe("gallery cards", () => {
  it("shows the year, the latest run and the peak without being asked", () => {
    const cards = galleryCards(all, null, "https://coach.example.com/u/demo");
    expect(cards.map((c) => c.id)).toEqual(["year", "run", "peak"]);
    expect(cards[0].title).toBe("总计高光");
    expect(cards[1].title).toBe("最近一次");
    const latest = [...all.runs].sort((a, b) => (a.start_local < b.start_local ? 1 : -1))[0];
    expect(cards[1].spec.kind === "run" && cards[1].spec.run.id).toBe(latest.id);
    // every poster carries its warm line and the share link
    for (const c of cards) {
      expect(c.spec.quote).toBeTruthy();
      expect(c.spec.shareUrl).toBe("https://coach.example.com/u/demo");
    }
  });

  it("uses the fastest run as the peak when the latest is also the farthest", () => {
    // the fixture's newest run is its half marathon, which is also the farthest
    const cards = galleryCards(all, null);
    expect(all.summary.longest_run!.id).toBe(cards[1].spec.kind === "run" ? cards[1].spec.run.id : "");
    expect(cards[1].spec.badge).toBe("半马达成");
    expect(cards[2].title).toBe("最快的一次");
  });

  it("swaps card ② for the picked run and shows the farthest as the peak", () => {
    const picked = all.runs.find((r) => r.id !== all.summary.longest_run!.id && r.distance_m < 10000)!;
    const cards = galleryCards(all, picked);
    expect(cards[1].title).toBe("选中的这一次");
    expect(cards[1].spec.kind === "run" && cards[1].spec.run.id).toBe(picked.id);
    expect(cards[1].spec.badge).toBeUndefined();
    expect(cards[2].title).toBe("最远的一次");
  });

  it("titles a year and shows nothing without runs", () => {
    expect(galleryCards(y2025, null)[0].title).toBe("2025 年度高光");
    expect(galleryCards(dashboardOf([], 2026) as Dashboard, null)).toEqual([]);
  });
});

describe("poster cache", () => {
  it("paints in idle time, one poster per slot, and shares concurrent asks", async () => {
    const { cache, render, tasks, flush } = setup();
    const cards = galleryCards(all, null);
    const asks = cards.map((c) => cache.get(c.spec));
    const again = cache.get(cards[0].spec);
    expect(again).toBe(asks[0]);
    await new Promise((r) => setTimeout(r, 0));
    expect(render).not.toHaveBeenCalled(); // nothing on the critical path
    expect(tasks.length).toBe(1); // queued one at a time
    await flush();
    const done = await Promise.all(asks);
    expect(render).toHaveBeenCalledTimes(3);
    expect(done.map((d) => d.url)).toEqual(["blob:1", "blob:2", "blob:3"]);
    expect(cache.peek(cards[2].spec)?.url).toBe("blob:3");
  });

  it("repaints only the posters that changed when a run is picked", async () => {
    const { cache, render, flush } = setup();
    const before = galleryCards(all, null);
    before.forEach((c) => void cache.get(c.spec));
    await flush();
    expect(render).toHaveBeenCalledTimes(3);

    const picked = all.runs.find((r) => r.id !== all.summary.longest_run!.id)!;
    const after = galleryCards(all, picked);
    expect(cache.peek(after[0].spec)).toBeDefined(); // the year poster is reused as is
    after.forEach((c) => void cache.get(c.spec));
    await flush();
    // the picked run and the new peak (farthest) are new; the year poster is not repainted
    expect(render).toHaveBeenCalledTimes(5);
  });

  it("keys posters by what they show", () => {
    const [year] = galleryCards(all, null);
    expect(posterKey(year.spec)).toBe(posterKey({ ...year.spec }));
    expect(posterKey(year.spec)).not.toBe(posterKey({ ...year.spec, shareUrl: "https://x/u/y" }));
    expect(posterKey(year.spec)).not.toBe(posterKey(galleryCards(y2025, null)[0].spec));
  });

  it("frees the oldest PNGs past its limit", async () => {
    const { cache, revoke, flush } = setup(2);
    const specs = galleryCards(all, null).map((c) => c.spec);
    specs.forEach((s) => void cache.get(s));
    await flush();
    expect(cache.size).toBe(2);
    expect(revoke).toHaveBeenCalledWith("blob:1");
    expect(cache.peek(specs[0])).toBeUndefined();
  });

  it("lets a failed paint fail alone and be retried", async () => {
    let fail = true;
    const s = manualSchedule();
    const cache = createPosterCache(
      async () => {
        if (fail) throw new Error("no canvas");
        return new Blob(["x"]);
      },
      { schedule: s.schedule, objectUrl: () => "blob:ok", revoke: () => {} },
    );
    const [a, b] = galleryCards(all, null).map((c) => c.spec);
    const first = cache.get(a);
    const second = cache.get(b);
    await s.flush();
    await expect(first).rejects.toThrow("no canvas");
    await expect(second).rejects.toThrow("no canvas");
    fail = false;
    const retry = cache.get(a);
    await s.flush();
    expect((await retry).url).toBe("blob:ok");
  });
});
