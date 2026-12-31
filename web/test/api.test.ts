import { afterEach, describe, expect, it, vi } from "vitest";
import { DashboardError, myDashboard, normalize, publicDashboard } from "../src/lib/api";

afterEach(() => vi.unstubAllGlobals());

function stubFetch(status: number, body: unknown = {}) {
  const fn = vi.fn(async () => new Response(JSON.stringify(body), { status }));
  vi.stubGlobal("fetch", fn);
  return fn;
}

describe("dashboard API", () => {
  it("maps 404 to not_found (private and missing pages look the same)", async () => {
    stubFetch(404, { detail: "Not Found" });
    await expect(publicDashboard("someone", "all")).rejects.toMatchObject({ kind: "not_found" });
  });

  it("sends credentials as headers only", async () => {
    const fn = stubFetch(200, { runs: [] });
    await myDashboard({ inviteCode: "code", athleteId: "a-b" }, 2026);
    const [url, init] = fn.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toBe("/v1/me/dashboard?year=2026");
    expect(url).not.toContain("code");
    expect(init.headers).toMatchObject({ "X-Invite-Code": "code", "X-Athlete-Id": "a-b" });
    expect(init.credentials).toBe("omit");
  });

  it("sends a Bearer token instead of the invite headers for a signed-in account", async () => {
    const fn = stubFetch(200, { runs: [] });
    await myDashboard({ accessToken: "h.p.s", athleteId: "a-b" }, "all");
    const [url, init] = fn.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toBe("/v1/me/dashboard?year=all");
    expect(url).not.toContain("h.p.s");
    expect(init.headers).toMatchObject({ Authorization: "Bearer h.p.s" });
    expect(init.headers).not.toHaveProperty("X-Invite-Code");
    expect(init.headers).not.toHaveProperty("X-Athlete-Id");
  });

  it("maps auth and server errors", async () => {
    stubFetch(401);
    await expect(myDashboard({ inviteCode: "x", athleteId: "y" }, "all")).rejects.toMatchObject({ kind: "unauthorized" });
    stubFetch(403);
    await expect(myDashboard({ inviteCode: "x", athleteId: "y" }, "all")).rejects.toMatchObject({ kind: "forbidden" });
    stubFetch(500);
    await expect(publicDashboard("abc", "all")).rejects.toBeInstanceOf(DashboardError);
  });

  it("maps a failed request to network", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => Promise.reject(new TypeError("Failed to fetch"))));
    await expect(publicDashboard("abc", "all")).rejects.toMatchObject({ kind: "network" });
  });

  it("fills missing parts of a response", () => {
    const d = normalize({});
    expect(d.runs).toEqual([]);
    expect(d.summary.run_count).toBe(0);
    expect(d.profile.handle).toBeNull();
  });
});
