import { render } from "preact";
import { act } from "preact/test-utils";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { App } from "../src/App";
import { pageOf, yearFromSearch } from "../src/route";

let root: HTMLElement;

beforeEach(() => {
  // jsdom has no canvas; the map already skips drawing when getContext returns null.
  vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockReturnValue(null);
  root = document.createElement("div");
  document.body.appendChild(root);
  window.sessionStorage.clear();
  delete window.__COACHW_AUTH__;
});
afterEach(() => {
  render(null, root);
  root.remove();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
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
});
