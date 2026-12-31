import { render } from "preact";
import { act } from "preact/test-utils";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { App } from "../src/App";
import { createPosterCache, setPosterCache } from "../src/lib/autoPoster";
import { pageOf, yearFromSearch } from "../src/route";

let root: HTMLElement;

beforeEach(() => {
  // jsdom has no canvas; the map already skips drawing when getContext returns null.
  vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockReturnValue(null);
  // jsdom cannot paint posters: a cache that fails at once, so no paint outlives its test
  setPosterCache(createPosterCache(() => Promise.reject(new Error("no canvas in jsdom")), { schedule: (t) => t() }));
  root = document.createElement("div");
  document.body.appendChild(root);
  window.sessionStorage.clear();
  window.localStorage.clear();
  delete window.__COACHW_AUTH__;
  delete window.__COACHW_BOOT_DATA__;
});
afterEach(() => {
  render(null, root);
  root.remove();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
  setPosterCache(null);
  window.history.replaceState(null, "", "/");
});

async function mount(path: string) {
  window.history.replaceState(null, "", path);
  await act(async () => {
    render(<App />, root);
  });
  await act(async () => {
    await new Promise((r) => setTimeout(r, 20));
  });
}

describe("pages", () => {
  it("routes paths", () => {
    expect(pageOf("/u/Demo")).toEqual({ kind: "public", handle: "demo" });
    expect(pageOf("/u/a")).toEqual({ kind: "public", handle: "" });
    expect(pageOf("/app/dashboard")).toEqual({ kind: "app" });
    expect(pageOf("/")).toEqual({ kind: "unknown" });
    expect(yearFromSearch("?year=2025")).toBe(2025);
    expect(yearFromSearch("?year=abc")).toBe("all");
  });

  it("shows the same quiet page for a private or missing handle", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => new Response("{}", { status: 404 })));
    await mount("/u/nobody");
    expect(root.textContent).toContain("该跑步主页未公开或不存在");
  });

  it("does not even ask the API for an impossible handle", async () => {
    const fn = vi.fn();
    vi.stubGlobal("fetch", fn);
    await mount("/u/%%%");
    expect(fn).not.toHaveBeenCalled();
    expect(root.textContent).toContain("该跑步主页未公开或不存在");
  });

  it("guides instead of failing when the app page has no credentials", async () => {
    const fn = vi.fn();
    vi.stubGlobal("fetch", fn);
    await mount("/app/dashboard");
    expect(fn).not.toHaveBeenCalled();
    expect(root.textContent).toContain("请在 Coach W App 内打开");
  });

  it("shows an empty state for an athlete without runs", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify({ profile: { handle: "x1", display_name: "" }, years: [], runs: [] }), { status: 200 })));
    await mount("/u/x1");
    expect(root.textContent).toContain("你的第一条荧光轨迹正在路上");
    expect(root.textContent).toContain("这里会为你点亮");
  });

  it("shows the story and the posters at once, with no generate button", async () => {
    const { dashboardOf, makeRuns } = await import("../scripts/fixture.mjs");
    vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify(dashboardOf(makeRuns(112), "all")), { status: 200 })));
    await mount("/u/demo");
    const text = root.textContent ?? "";
    expect(text).toContain("个全马");
    expect(text).toContain("半马达成 🏅");
    expect(root.querySelectorAll("[data-testid=auto-poster]").length).toBe(3);
    expect(text).toContain("一键分享 / 保存海报");
    expect([...root.querySelectorAll("button")].some((b) => /生成/.test(b.textContent ?? ""))).toBe(false);
  });

  it("never shows another year's numbers after a year switch fails", async () => {
    const ok = { profile: { handle: "x1", display_name: "" }, year: "all", years: [2026, 2025], summary: { run_count: 1, active_days: 1, total_distance_m: 5000, total_distance_km: 5, total_duration_s: 1500, avg_pace_s_per_km: 300, avg_heart_rate: null, total_elevation_gain_m: null, longest_run: null, hottest_month: null }, heatmap: [], monthly: [], runs: [] };
    let next = 503;
    vi.stubGlobal("fetch", vi.fn(async (url: string) => (url.includes("year=all") ? new Response(JSON.stringify(ok), { status: 200 }) : new Response("{}", { status: next }))));
    await mount("/u/x1");
    expect(root.textContent).toContain("一键分享 / 保存海报");

    const click = async (label: string) => {
      const button = [...root.querySelectorAll("button")].find((b) => b.textContent === label)!;
      await act(async () => button.click());
      await act(async () => {
        await new Promise((r) => setTimeout(r, 20));
      });
    };

    await click("2025");
    expect(root.textContent).toContain("服务器开小差了");
    expect(root.textContent).not.toContain("我的跑步海报");
    expect(root.textContent).not.toContain("总距离");
    expect(root.querySelector("button.chip.on")?.textContent).toBe("2025");

    next = 404;
    await click("2026");
    expect(root.textContent).toContain("该跑步主页未公开或不存在");
    expect(root.textContent).not.toContain("我的跑步海报");

    await click("全部");
    expect(root.textContent).toContain("总计高光");
  });

  it("gives each poster its own object URL and revokes it when the card goes away", async () => {
    const { dashboardOf, makeRuns } = await import("../scripts/fixture.mjs");
    setPosterCache(createPosterCache(async () => new Blob(["png"], { type: "image/png" }), { schedule: (t) => t() }));
    const made: string[] = [];
    const revoked: string[] = [];
    const orig = { create: URL.createObjectURL, revoke: URL.revokeObjectURL };
    URL.createObjectURL = () => {
      made.push(`blob:poster-${made.length + 1}`);
      return made[made.length - 1];
    };
    URL.revokeObjectURL = (u: string) => void revoked.push(u);
    try {
      vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify(dashboardOf(makeRuns(112), "all")), { status: 200 })));
      await mount("/u/demo");
      await act(async () => {
        await new Promise((r) => setTimeout(r, 50));
      });
      const srcs = [...root.querySelectorAll<HTMLImageElement>("[data-testid=poster-img]")].map((i) => i.getAttribute("src"));
      expect(srcs.length).toBe(3);
      for (const src of srcs) expect(made).toContain(src);
      // the URLs on screen are alive
      for (const src of srcs) expect(revoked).not.toContain(src);
      await act(async () => render(null, root));
      expect([...revoked].sort()).toEqual([...made].sort());
    } finally {
      URL.createObjectURL = orig.create;
      URL.revokeObjectURL = orig.revoke;
    }
  });
});

describe("instant open in the app", () => {
  const ATHLETE = "3f2b8c1e-9a4d-4e7f-b6a1-0c5d2e8f9a7b";
  const signIn = () => (window.__COACHW_AUTH__ = { inviteCode: "invite-x", athleteId: ATHLETE });
  const dash = (km: number, year: "all" | number = "all") => ({
    profile: { handle: "x1", display_name: "" },
    year,
    years: [2026],
    summary: { run_count: 3, active_days: 3, total_distance_m: km * 1000, total_distance_km: km, total_duration_s: 9000, avg_pace_s_per_km: 300, avg_heart_rate: null, total_elevation_gain_m: null, longest_run: null, hottest_month: null },
    heatmap: [],
    monthly: [],
    runs: [],
  });
  const pending = () => {
    let resolve!: (r: Response) => void;
    const p = new Promise<Response>((r) => (resolve = r));
    return { p, resolve };
  };
  const heroKm = () => root.querySelector(".hero .num")?.textContent;
  const settle = () =>
    act(async () => {
      await new Promise((r) => setTimeout(r, 30));
    });

  it("paints the app-injected boot data before any request returns", async () => {
    signIn();
    window.__COACHW_BOOT_DATA__ = dash(123.4);
    const req = pending();
    vi.stubGlobal("fetch", vi.fn(() => req.p));
    await mount("/app/dashboard");
    expect(heroKm()).toBe("123");
    expect(root.querySelector(".page.is-loading")).toBeNull();
    req.resolve(new Response(JSON.stringify(dash(130.2)), { status: 200 }));
    await settle();
    expect(heroKm()).toBe("130"); // quietly refreshed
  });

  it("shows the local copy at once, then the fresh numbers; the next open starts from them", async () => {
    signIn();
    const first = vi.fn(async () => new Response(JSON.stringify(dash(88.8)), { status: 200 }));
    vi.stubGlobal("fetch", first);
    await mount("/app/dashboard");
    expect(heroKm()).toBe("88.8");
    render(null, root);

    const req = pending();
    vi.stubGlobal("fetch", vi.fn(() => req.p));
    await mount("/app/dashboard");
    expect(heroKm()).toBe("88.8"); // 0 ms from localStorage while the request is in flight
    req.resolve(new Response(JSON.stringify(dash(99.1)), { status: 200 }));
    await settle();
    expect(heroKm()).toBe("99.1");
  });

  it("keeps the local copy quietly when offline, and drops it when the credentials are refused", async () => {
    signIn();
    vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify(dash(50.5)), { status: 200 })));
    await mount("/app/dashboard");
    render(null, root);

    vi.stubGlobal("fetch", vi.fn(async () => Promise.reject(new TypeError("offline"))));
    await mount("/app/dashboard");
    expect(heroKm()).toBe("50.5");
    expect(root.textContent).not.toContain("网络不太好");
    render(null, root);

    vi.stubGlobal("fetch", vi.fn(async () => new Response("{}", { status: 401 })));
    await mount("/app/dashboard");
    expect(root.textContent).toContain("登录信息无效");
    expect(Object.keys(window.localStorage).filter((k) => k.endsWith(".all"))).toEqual([]);
  });

  it("fills the other years in the background so the first switch is instant", async () => {
    signIn();
    const fn = vi.fn(async (url: string) => new Response(JSON.stringify(url.includes("year=2026") ? dash(42.2, 2026) : dash(88.8)), { status: 200 }));
    vi.stubGlobal("fetch", fn);
    await mount("/app/dashboard");
    await act(async () => {
      await new Promise((r) => setTimeout(r, 1000));
    });
    expect(fn.mock.calls.some(([u]) => String(u).includes("year=2026"))).toBe(true);
    // switch: hold the network, the cached year shows at once
    vi.stubGlobal("fetch", vi.fn(() => new Promise<Response>(() => {})));
    const chip = [...root.querySelectorAll("button")].find((b) => b.textContent === "2026")!;
    await act(async () => chip.click());
    expect(heroKm()).toBe("42.2");
    expect(root.querySelector(".page.is-loading")).toBeNull();
  });

  it("shows a skeleton, not last year's posters, while an uncached year loads", async () => {
    signIn();
    // the background prefetch of 2026 never answers, so 2026 is not cached when it is picked
    vi.stubGlobal("fetch", vi.fn(async (url: string) => (url.includes("year=2026") ? new Promise<Response>(() => {}) : new Response(JSON.stringify(dash(88.8)), { status: 200 }))));
    await mount("/app/dashboard");
    expect(root.textContent).toContain("我的跑步海报");
    const chip = [...root.querySelectorAll("button")].find((b) => b.textContent === "2026")!;
    await act(async () => chip.click());
    await settle();
    expect(root.querySelector("button.chip.on")?.textContent).toBe("2026");
    expect(root.querySelector("[data-testid=year-pending]")).not.toBeNull();
    expect(root.textContent).not.toContain("我的跑步海报");
    expect(root.textContent).not.toContain("一键分享 / 保存海报");
    expect(root.querySelector("[data-testid=auto-poster]")).toBeNull();
    expect(root.querySelector(".story")).toBeNull();
    expect(heroKm()).toBeUndefined();
  });

  it("never lets a late background prefetch overwrite what the foreground fetched", async () => {
    signIn();
    const late = pending();
    let year2026 = 0;
    // the mock ignores the abort signal, so only the takeover check can stop the stale write
    vi.stubGlobal(
      "fetch",
      vi.fn((url: string) => {
        if (!url.includes("year=2026")) return Promise.resolve(new Response(JSON.stringify(dash(88.8)), { status: 200 }));
        year2026 += 1;
        return year2026 === 1 ? late.p : Promise.resolve(new Response(JSON.stringify(dash(50.5, 2026)), { status: 200 }));
      }),
    );
    await mount("/app/dashboard");
    await act(async () => {
      await new Promise((r) => setTimeout(r, 200));
    });
    expect(year2026).toBe(1); // the prefetch is in flight
    const chip = [...root.querySelectorAll("button")].find((b) => b.textContent === "2026")!;
    await act(async () => chip.click());
    await settle();
    expect(heroKm()).toBe("50.5");
    late.resolve(new Response(JSON.stringify(dash(10.1, 2026)), { status: 200 }));
    await settle();
    const key = Object.keys(window.localStorage).find((k) => k.endsWith(".2026"))!;
    expect(JSON.parse(window.localStorage.getItem(key)!).data.summary.total_distance_km).toBe(50.5);
    expect(heroKm()).toBe("50.5");
  });
});
