import { render } from "preact";
import { act } from "preact/test-utils";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { App } from "../src/App";
import { installAuthBridge } from "../src/lib/auth";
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

  it("uses a refreshed access token at once, without reloading or dropping the page", async () => {
    const tok = (sub: string, n: number) => `${btoa(JSON.stringify({ alg: "HS256" }))}.${btoa(JSON.stringify({ sub, n })).replace(/=+$/, "")}.sig`;
    installAuthBridge();
    window.__COACHW_AUTH__ = { accessToken: tok("user-a", 1) };
    const calls: { url: string; auth: string }[] = [];
    vi.stubGlobal(
      "fetch",
      vi.fn((url: string, init: RequestInit) => {
        calls.push({ url, auth: (init.headers as Record<string, string>).Authorization });
        // only "all" answers: other years stay uncached, so picking one asks the server again
        if (!url.includes("year=all")) return new Promise<Response>(() => {});
        return Promise.resolve(new Response(JSON.stringify({ ...dash(42.0), years: [2026, 2025] }), { status: 200 }));
      }),
    );
    await mount("/app/dashboard");
    expect(heroKm()).toBe("42.0");
    expect(calls[0].auth).toBe(`Bearer ${tok("user-a", 1)}`);

    await act(async () => {
      expect(window.__COACHW_SET_AUTH__!({ accessToken: tok("user-a", 2) })).toBe(true);
    });
    await settle();
    expect(heroKm()).toBe("42.0"); // same person: the page stays as it is

    const chip = [...root.querySelectorAll("button")].find((b) => b.textContent === "2025")!;
    const before = calls.length;
    await act(async () => chip.click());
    await settle();
    const picked = calls.slice(before).filter((c) => c.url.includes("year=2025"));
    expect(picked.length).toBeGreaterThan(0);
    expect(picked.every((c) => c.auth === `Bearer ${tok("user-a", 2)}`)).toBe(true);
  });

  it("never shows one account's runs to the next one on this phone", async () => {
    const tok = (sub: string) => `${btoa(JSON.stringify({ alg: "HS256" }))}.${btoa(JSON.stringify({ sub })).replace(/=+$/, "")}.sig`;
    installAuthBridge();
    window.__COACHW_AUTH__ = { accessToken: tok("user-a") };
    vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify(dash(77.7)), { status: 200 })));
    await mount("/app/dashboard");
    expect(heroKm()).toBe("77.7");

    // another account signs in: nothing of the first one is shown while its page loads
    const req = pending();
    vi.stubGlobal("fetch", vi.fn(() => req.p));
    await act(async () => {
      window.__COACHW_SET_AUTH__!({ accessToken: tok("user-b") });
    });
    await settle();
    expect(heroKm()).not.toBe("77.7");
    req.resolve(new Response(JSON.stringify(dash(11.1)), { status: 200 }));
    await settle();
    expect(heroKm()).toBe("11.1");

    // sign-out: the page asks for credentials and the local copies are gone
    await act(async () => {
      window.__COACHW_SET_AUTH__!(null);
    });
    await settle();
    expect(heroKm()).toBeUndefined();
    expect(Object.keys(window.localStorage).filter((k) => k.startsWith("coachw.dash."))).toEqual([]);
  });

  it("recovers by itself when an expired token's 401 is followed by a refreshed token", async () => {
    const tok = (sub: string, n: number) => `${btoa(JSON.stringify({ alg: "HS256" }))}.${btoa(JSON.stringify({ sub, n })).replace(/=+$/, "")}.sig`;
    installAuthBridge();
    window.__COACHW_AUTH__ = { accessToken: tok("user-a", 1) };
    const fresh = `Bearer ${tok("user-a", 2)}`;
    const fetcher = vi.fn(async (_url: string, init: RequestInit) => {
      const auth = (init.headers as Record<string, string>).Authorization;
      return auth === fresh
        ? new Response(JSON.stringify(dash(33.3)), { status: 200 })
        : new Response(JSON.stringify({ detail: "expired" }), { status: 401 });
    });
    vi.stubGlobal("fetch", fetcher);
    await mount("/app/dashboard");
    expect(root.textContent).toContain("登录信息无效");

    await act(async () => {
      window.__COACHW_SET_AUTH__!({ accessToken: tok("user-a", 2) });
    });
    await settle();
    expect(heroKm()).toBe("33.3");
    expect(root.textContent).not.toContain("登录信息无效");

    // a healthy page: a further refresh neither remounts nor refetches
    const before = fetcher.mock.calls.length;
    await act(async () => {
      window.__COACHW_SET_AUTH__!({ accessToken: tok("user-a", 3) });
    });
    await settle();
    expect(fetcher.mock.calls.length).toBe(before);
    expect(heroKm()).toBe("33.3");
  });

  it("retries with the refreshed token when it arrives before the old request's 401", async () => {
    const tok = (sub: string, n: number) => `${btoa(JSON.stringify({ alg: "HS256" }))}.${btoa(JSON.stringify({ sub, n })).replace(/=+$/, "")}.sig`;
    installAuthBridge();
    window.__COACHW_AUTH__ = { accessToken: tok("user-a", 1) };
    const fresh = `Bearer ${tok("user-a", 2)}`;
    const stale = pending();
    const sent: string[] = [];
    const fetcher = vi.fn((_url: string, init: RequestInit) => {
      const auth = (init.headers as Record<string, string>).Authorization;
      sent.push(auth);
      return auth === fresh ? Promise.resolve(new Response(JSON.stringify(dash(44.4)), { status: 200 })) : stale.p;
    });
    vi.stubGlobal("fetch", fetcher);
    await mount("/app/dashboard"); // the first request, with the expired token, is in flight

    await act(async () => {
      window.__COACHW_SET_AUTH__!({ accessToken: tok("user-a", 2) });
    });
    await settle();
    stale.resolve(new Response(JSON.stringify({ detail: "expired" }), { status: 401 }));
    await settle();
    await settle(); // the 401, then the retry's answer
    expect(sent[1]).toBe(fresh); // retried at once with the refreshed token
    expect(heroKm()).toBe("44.4");
    expect(root.textContent).not.toContain("登录信息无效");

    // healthy now: a further refresh neither remounts nor refetches
    const before = fetcher.mock.calls.length;
    await act(async () => {
      window.__COACHW_SET_AUTH__!({ accessToken: tok("user-a", 3) });
    });
    await settle();
    expect(fetcher.mock.calls.length).toBe(before);
    expect(heroKm()).toBe("44.4");
  });

  it("gives credentials that name nobody a fresh page and never the injected boot data", async () => {
    // a token without `sub` and no athlete id: identity unknown
    const nobody = (n: number) => `${btoa(JSON.stringify({ alg: "HS256" }))}.${btoa(JSON.stringify({ n })).replace(/=+$/, "")}.sig`;
    installAuthBridge();
    window.__COACHW_AUTH__ = { accessToken: nobody(1) };
    window.__COACHW_BOOT_DATA__ = dash(99.9);
    vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify(dash(1.1)), { status: 200 })));
    await mount("/app/dashboard");
    expect(heroKm()).toBe("1.1");

    const req = pending();
    vi.stubGlobal("fetch", vi.fn(() => req.p));
    await act(async () => {
      window.__COACHW_SET_AUTH__!({ accessToken: nobody(2) });
    });
    await settle();
    // a new page for the new credentials: not the last one's runs, not the boot data
    expect(heroKm()).not.toBe("1.1");
    expect(heroKm()).not.toBe("99.9");
    req.resolve(new Response(JSON.stringify(dash(2.2)), { status: 200 }));
    await settle();
    expect(heroKm()).toBe("2.2");
  });
});

describe("privacy policy", () => {
  it("is its own page, in the phone's language and switchable", async () => {
    const { PRIVACY, initialLang } = await import("../src/components/PrivacyPage");
    expect(initialLang("", ["zh-CN", "en"])).toBe("zh");
    expect(initialLang("", ["en-AU"])).toBe("en");
    expect(initialLang("", ["ja-JP"])).toBe("zh");
    expect(initialLang("?lang=en", ["zh-CN"])).toBe("en");
    vi.spyOn(navigator, "languages", "get").mockReturnValue(["zh-CN"]);
    vi.stubGlobal("fetch", vi.fn());
    expect(pageOf("/privacy")).toEqual({ kind: "privacy" });
    expect(pageOf("/privacy/x")).toEqual({ kind: "unknown" });
    await mount("/privacy");
    expect(root.querySelector("h1")?.textContent).toBe("隐私政策");
    for (const words of ["HealthKit", "200 米", "注销", "默认不公开", "不保存录音"]) expect(root.textContent).toContain(words);
    expect(fetch).not.toHaveBeenCalled(); // a static page: nothing to ask the API
    const english = [...root.querySelectorAll("button")].find((b) => b.textContent === "English")!;
    await act(async () => english.click());
    expect(root.querySelector("h1")?.textContent).toBe("Privacy Policy");
    expect(root.textContent).toContain("200 m");
    expect(PRIVACY.zh.sections.length).toBe(PRIVACY.en.sections.length);
    for (const [i, s] of PRIVACY.zh.sections.entries()) expect(s.points.length).toBe(PRIVACY.en.sections[i].points.length);
    render(null, root);
    await mount("/privacy?lang=en");
    expect(root.querySelector("h1")?.textContent).toBe("Privacy Policy");
  });
});

describe("privacy policy: third-party AI (App Store 5.1.2(i), COCH-53)", () => {
  it("says what goes to which kind of provider, why, and how to say no", async () => {
    const { PRIVACY } = await import("../src/components/PrivacyPage");
    const zh = PRIVACY.zh.sections.map((s) => [s.title, ...s.points].join("\n")).join("\n");
    const en = PRIVACY.en.sections.map((s) => [s.title, ...s.points].join("\n")).join("\n");
    for (const words of ["第三方", "语音识别", "语音合成", "大语言模型", "明确同意", "配速、心率、距离", "第三方服务商仅将这些数据用于实时生成教练的语音回答", "不出售", "不用于广告或跨应用追踪", "训练模型", "「设置」里撤回同意", "免费使用"])
      expect(zh).toContain(words);
    for (const words of ["third-party", "speech recognition", "speech synthesis", "large language model", "explicitly agree", "pace, heart rate, distance", "third-party providers process this data only to produce the coach's live spoken replies", "never sell", "cross-app tracking", "train their models", "withdraw consent at any time in the app's Settings", "stay free"])
      expect(en).toContain(words);
    // product names, never the model or vendor underneath (App Store copy and spec 4.2.1)
    for (const text of [zh, en])
      for (const name of [/qwen/i, /dashscope/i, /aliyun/i, /alibaba/i, /通义/, /阿里/, /openai/i, /gpt/i, /claude/i, /gemini/i, /deepseek/i, /magpie/i, /livekit/i])
        expect(text).not.toMatch(name);
  });
});

describe("App Store pages and the way in (COCH-49)", () => {
  const click = async (label: string) => {
    const button = [...root.querySelectorAll("button")].find((b) => b.textContent === label)!;
    await act(async () => button.click());
  };

  it("routes only the exact static pages", () => {
    for (const kind of ["privacy", "terms", "support", "download"] as const) {
      expect(pageOf(`/${kind}`)).toEqual({ kind });
      expect(pageOf(`/${kind}/x`)).toEqual({ kind: "unknown" });
    }
    expect(pageOf("/downloads")).toEqual({ kind: "unknown" });
  });

  it("states the subscription terms 3.1.2 asks for, in both languages", async () => {
    const { TERMS } = await import("../src/components/TermsPage");
    vi.spyOn(navigator, "languages", "get").mockReturnValue(["zh-CN"]);
    vi.stubGlobal("fetch", vi.fn());
    await mount("/terms");
    expect(root.querySelector("h1")?.textContent).toBe("服务条款");
    for (const words of ["永久免费", "自动续期", "24 小时", "Apple ID", "订阅", "reportaproblem.apple.com", "注销账号", "恢复购买", "请先登录原 Coach W 账号"]) {
      expect(root.textContent).toContain(words);
    }
    const privacy = [...root.querySelectorAll("a")].find((a) => a.textContent === "隐私政策" && a.closest(".privacy-card"));
    expect(privacy?.getAttribute("href")).toBe("/privacy?lang=zh");
    expect(fetch).not.toHaveBeenCalled();
    await click("English");
    expect(root.querySelector("h1")?.textContent).toBe("Terms of Service");
    for (const words of ["auto-renew", "at least 24 hours before the end of the current period", "Payment is charged to your Apple ID", "Refunds"]) {
      expect(root.textContent).toContain(words);
    }
    expect(TERMS.zh.sections.length).toBe(TERMS.en.sections.length);
  });

  it("answers the five common questions and gives a way to reach us", async () => {
    const { SUPPORT } = await import("../src/components/SupportPage");
    const { SUPPORT_EMAIL } = await import("../src/lib/site");
    vi.spyOn(navigator, "languages", "get").mockReturnValue(["zh-CN"]);
    vi.stubGlobal("fetch", vi.fn());
    await mount("/support");
    expect(root.querySelector("h1")?.textContent).toBe("技术支持");
    expect(root.querySelectorAll(".faq").length).toBe(5);
    for (const words of ["Apple 健康", "200 米", "公开我的跑步主页", "换教练", "恢复购买", "注销账号", "请先登录原 Coach W 账号"]) expect(root.textContent).toContain(words);
    expect(root.querySelector<HTMLAnchorElement>(".contact-btn")?.href).toContain(`mailto:${SUPPORT_EMAIL}`);
    expect(SUPPORT.en.faqs.map((f) => f.id)).toEqual(SUPPORT.zh.faqs.map((f) => f.id));
    render(null, root);
    await mount("/support?lang=en");
    expect(root.querySelector("h1")?.textContent).toBe("Support");
  });

  it("lands new runners on /download with the three features and the legal links", async () => {
    vi.spyOn(navigator, "languages", "get").mockReturnValue(["zh-CN"]);
    vi.stubGlobal("fetch", vi.fn());
    await mount("/download");
    expect(root.querySelector("h1")?.textContent).toBe("跑过的每一步，都值得被好好看见");
    expect(root.querySelectorAll(".dl-feature").length).toBe(3);
    // whatever lib/site.ts holds: a live link once APP_STORE_URL is set, "coming soon" before
    const { APP_STORE_URL } = await import("../src/lib/site");
    const store = root.querySelector("[data-testid=app-store]")!;
    expect(store.getAttribute("data-state")).toBe(APP_STORE_URL ? "live" : "soon");
    expect(store.textContent).toBe(APP_STORE_URL ? "前往 App Store 下载" : "即将登陆 App Store");
    expect(root.querySelector("[data-testid=testflight]")?.getAttribute("href")).toMatch(/^(https:\/\/testflight\.apple\.com\/|mailto:)/);
    const nav = [...root.querySelectorAll(".doc-nav a")].map((a) => a.getAttribute("href"));
    expect(nav).toEqual(["/download?lang=zh", "/privacy?lang=zh", "/terms?lang=zh", "/support?lang=zh"]);
    expect(fetch).not.toHaveBeenCalled();
  });

  it("shows a coming-soon badge or a live App Store link, and a TestFlight link or an invite mail", async () => {
    const { DOWNLOAD, StoreCtas } = await import("../src/components/DownloadPage");
    const { SUPPORT_EMAIL } = await import("../src/lib/site");
    const show = async (appStoreUrl: string, testflightUrl: string) => {
      render(null, root);
      await act(async () => render(<StoreCtas copy={DOWNLOAD.zh} appStoreUrl={appStoreUrl} testflightUrl={testflightUrl} />, root));
      return { store: root.querySelector("[data-testid=app-store]")!, tf: root.querySelector("[data-testid=testflight]")! };
    };
    let { store, tf } = await show("", "");
    expect(store.tagName).toBe("SPAN");
    expect(store.textContent).toBe("即将登陆 App Store");
    expect(tf.getAttribute("href")).toContain(`mailto:${SUPPORT_EMAIL}`);
    expect(tf.classList.contains("primary")).toBe(true);
    ({ store, tf } = await show("https://apps.apple.com/app/id1", "https://testflight.apple.com/join/abc"));
    expect(store.tagName).toBe("A");
    expect(store.getAttribute("href")).toBe("https://apps.apple.com/app/id1");
    expect(store.textContent).toBe("前往 App Store 下载");
    expect(tf.getAttribute("href")).toBe("https://testflight.apple.com/join/abc");
    expect(tf.classList.contains("primary")).toBe(false);
  });

  it("keeps a language picked by hand in the address, with other params and the hash", async () => {
    const { urlWithLang } = await import("../src/components/DocShell");
    expect(urlWithLang("https://x/terms?lang=zh&a=1#refund", "en")).toBe("/terms?lang=en&a=1#refund");
    expect(urlWithLang("https://x/support", "zh")).toBe("/support?lang=zh");
    vi.spyOn(navigator, "languages", "get").mockReturnValue(["zh-CN"]);
    vi.stubGlobal("fetch", vi.fn());
    await mount("/terms?lang=zh&from=app#refund");
    await click("English");
    expect(window.location.pathname + window.location.search + window.location.hash).toBe("/terms?lang=en&from=app#refund");
    // a refresh reads the address again and stays in English
    render(null, root);
    await mount(window.location.pathname + window.location.search + window.location.hash);
    expect(root.querySelector("h1")?.textContent).toBe("Terms of Service");
    await click("中文");
    expect(window.location.search).toBe("?lang=zh&from=app");
  });

  it("puts the growth card at the very bottom of a public page, never on the in-app page", async () => {
    const { dashboardOf, makeRuns } = await import("../scripts/fixture.mjs");
    const body = JSON.stringify(dashboardOf(makeRuns(12), "all"));
    vi.stubGlobal("fetch", vi.fn(async () => new Response(body, { status: 200 })));
    await mount("/u/demo");
    const card = root.querySelector<HTMLAnchorElement>("[data-testid=growth-card]");
    expect(card?.getAttribute("href")).toBe("/download");
    expect(card?.textContent).toContain("用 Coach W 连接 Apple Health，10 秒生成你的专属跑步主页");
    // after the map, heatmap and posters: only the footer follows it
    const main = root.querySelector("main")!;
    const order = [...main.children];
    expect(order.indexOf(card!)).toBeGreaterThan(order.indexOf(main.querySelector(".map-card")!));
    expect(card!.nextElementSibling?.tagName).toBe("FOOTER");

    render(null, root);
    window.__COACHW_AUTH__ = { accessToken: "a.eyJzdWIiOiJ1MSJ9.c" };
    await mount("/app/dashboard");
    expect(root.querySelector(".hero")).not.toBeNull();
    expect(root.querySelector("[data-testid=growth-card]")).toBeNull();
    expect(root.textContent).not.toContain("10 秒生成你的专属跑步主页");
  });
});
