import { beforeEach, describe, expect, it } from "vitest";
import { dashboardOf, makeRuns } from "../scripts/fixture.mjs";
import { bootData, clearDashCache, dashCache } from "../src/lib/dashCache";
import type { Dashboard } from "../src/lib/types";

const A = "3f2b8c1e-9a4d-4e7f-b6a1-0c5d2e8f9a7b";
const B = "11111111-2222-4333-8444-555555555555";
const runs = makeRuns(30);
const all = dashboardOf(runs, "all") as Dashboard;
const y2026 = dashboardOf(runs, 2026) as Dashboard;

beforeEach(() => {
  window.localStorage.clear();
  delete window.__COACHW_BOOT_DATA__;
});

describe("dashboard cache", () => {
  it("keeps each year per athlete and gives back the same data", () => {
    const c = dashCache(A);
    expect(c.read("all")).toBeNull();
    const raw = c.write("all", all);
    c.write(2026, y2026);
    expect(c.has("all")).toBe(true);
    expect(c.has(2025)).toBe(false);
    const hit = c.read("all")!;
    expect(hit.data).toEqual(all);
    expect(hit.raw).toBe(raw); // a fresh answer equal to this one is recognised without re-rendering
    expect(c.read(2026)!.data.year).toBe(2026);
  });

  it("removes other athletes' copies when someone else opens the page", () => {
    dashCache(A).write("all", all);
    const b = dashCache(B);
    expect(b.read("all")).toBeNull();
    expect(Object.keys(window.localStorage).some((k) => k.includes(A))).toBe(false);
  });

  it("keeps a signed-in account apart from the athlete and from another account", () => {
    dashCache("u:user-a").write("all", all);
    expect(dashCache("u:user-a").read("all")!.data).toEqual(all);
    expect(dashCache("u:user-b").read("all")).toBeNull();
    expect(Object.keys(window.localStorage).some((k) => k.includes("user-a"))).toBe(false);
    dashCache(A).write("all", all);
    expect(dashCache("u:user-a").read("all")).toBeNull();
  });

  it("forgets every copy on sign-out", () => {
    dashCache(A).write("all", all);
    dashCache(A).write(2026, y2026);
    window.localStorage.setItem("unrelated", "1");
    clearDashCache();
    expect(dashCache(A).read("all")).toBeNull();
    expect(window.localStorage.getItem("unrelated")).toBe("1");
  });

  it("drops entries that are too old or broken", () => {
    let now = 1_000;
    const c = dashCache(A, window, () => now);
    c.write("all", all);
    now += 31 * 86_400_000;
    expect(c.read("all")).toBeNull();
    window.localStorage.setItem(`coachw.dash.v1.${A}.2026`, "{not json");
    expect(c.read(2026)).toBeNull();
    window.localStorage.setItem(`coachw.dash.v1.${A}.2025`, JSON.stringify({ savedAt: now, data: { hello: 1 } }));
    expect(c.read(2025)).toBeNull();
  });

  it("forgets one year on request", () => {
    const c = dashCache(A);
    c.write("all", all);
    c.remove("all");
    expect(c.read("all")).toBeNull();
  });

  it("survives a full storage by keeping only the newest entry", () => {
    const c = dashCache(A);
    c.write(2026, y2026);
    const real = Storage.prototype.setItem;
    let fails = 1;
    Storage.prototype.setItem = function (this: Storage, k: string, v: string) {
      if (fails-- > 0) throw new DOMException("full", "QuotaExceededError");
      return real.call(this, k, v);
    };
    try {
      c.write("all", all);
    } finally {
      Storage.prototype.setItem = real;
    }
    expect(c.read("all")).not.toBeNull();
    expect(c.read(2026)).toBeNull();
  });
});

describe("boot data", () => {
  it("accepts the app's injected all-years dashboard", () => {
    window.__COACHW_BOOT_DATA__ = JSON.parse(JSON.stringify(all));
    expect(bootData()).toEqual(all);
  });

  it("ignores anything that is not a dashboard", () => {
    expect(bootData()).toBeNull();
    window.__COACHW_BOOT_DATA__ = { runs: "nope" };
    expect(bootData()).toBeNull();
    window.__COACHW_BOOT_DATA__ = "x";
    expect(bootData()).toBeNull();
  });
});
