import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  AUTH_EVENT,
  authHeaders,
  identityOf,
  installAuthBridge,
  readCredentials,
  setCredentials,
  takeHashCredentials,
  tokenSubject,
  validCredentials,
  type InviteCredentials,
} from "../src/lib/auth";

const ATHLETE = "3f2b8c1e-9a4d-4e7f-b6a1-0c5d2e8f9a7b";

beforeEach(() => {
  window.sessionStorage.clear();
  delete window.__COACHW_AUTH__;
  delete window.__COACHW_SET_AUTH__;
  window.localStorage.clear();
  window.history.replaceState(null, "", "/app/dashboard");
});
afterEach(() => window.history.replaceState(null, "", "/"));

describe("credentials from the URL fragment", () => {
  it("reads them and removes them from the address at once", () => {
    window.history.replaceState(null, "", `/app/dashboard?x=1#invite=code-1&athlete=${ATHLETE}`);
    expect(takeHashCredentials()).toEqual({ inviteCode: "code-1", athleteId: ATHLETE });
    expect(window.location.hash).toBe("");
    expect(window.location.href).not.toContain("code-1");
    expect(window.location.search).toBe("?x=1");
  });

  it("keeps other fragment parts", () => {
    window.history.replaceState(null, "", `/app/dashboard#invite=c&athlete=${ATHLETE}&tab=map`);
    takeHashCredentials();
    expect(window.location.hash).toBe("#tab=map");
  });

  it("clears malformed credentials too", () => {
    window.history.replaceState(null, "", "/app/dashboard#invite=c&athlete=not-a-uuid");
    expect(takeHashCredentials()).toBeNull();
    expect(window.location.hash).toBe("");
  });

  it("ignores unrelated fragments", () => {
    window.history.replaceState(null, "", "/app/dashboard#top");
    expect(takeHashCredentials()).toBeNull();
    expect(window.location.hash).toBe("#top");
  });
});

describe("readCredentials", () => {
  it("prefers credentials injected by the app", () => {
    window.__COACHW_AUTH__ = { inviteCode: "injected", athleteId: ATHLETE };
    window.history.replaceState(null, "", `/app/dashboard#invite=hash&athlete=${ATHLETE}`);
    expect((readCredentials() as InviteCredentials).inviteCode).toBe("injected");
    expect(window.location.hash).toBe("");
  });

  it("remembers them for a reload in the same session, never in the query string", () => {
    window.history.replaceState(null, "", `/app/dashboard#invite=code-2&athlete=${ATHLETE}`);
    readCredentials();
    window.history.replaceState(null, "", "/app/dashboard");
    expect(readCredentials()).toEqual({ inviteCode: "code-2", athleteId: ATHLETE });
    expect(window.location.search).toBe("");
  });

  it("is null without any source", () => {
    expect(readCredentials()).toBeNull();
  });

  it("validates shape", () => {
    expect(validCredentials({ inviteCode: " a ", athleteId: ATHLETE })).toEqual({ inviteCode: "a", athleteId: ATHLETE });
    expect(validCredentials({ inviteCode: "", athleteId: ATHLETE })).toBeNull();
    expect(validCredentials({ inviteCode: "a" })).toBeNull();
    expect(validCredentials(null)).toBeNull();
  });
});

// an unsigned JWT-shaped token: the page never verifies it, it only reads `sub` for the cache key
function jwt(claims: Record<string, unknown>): string {
  const b64 = (o: unknown) => btoa(JSON.stringify(o)).replace(/=+$/, "").replace(/\+/g, "-").replace(/\//g, "_");
  return `${b64({ alg: "HS256", typ: "JWT" })}.${b64(claims)}.c2lnbmF0dXJl`;
}
const TOKEN_A = jwt({ sub: "user-a", typ: "access" });
const TOKEN_A2 = jwt({ sub: "user-a", typ: "access", iat: 2 });
const TOKEN_B = jwt({ sub: "user-b", typ: "access" });

describe("Bearer credentials (Sign in with Apple)", () => {
  it("are taken from the app's injection and sent as a Bearer header only", () => {
    window.__COACHW_AUTH__ = { accessToken: TOKEN_A };
    const creds = readCredentials()!;
    expect(creds).toEqual({ accessToken: TOKEN_A });
    expect(authHeaders(creds)).toEqual({ Authorization: `Bearer ${TOKEN_A}` });
    expect(authHeaders({ inviteCode: "c", athleteId: ATHLETE })).toEqual({ "X-Invite-Code": "c", "X-Athlete-Id": ATHLETE });
  });

  it("keep an optional athlete id and reject what is not a token", () => {
    expect(validCredentials({ accessToken: ` ${TOKEN_A} `, athleteId: ATHLETE })).toEqual({ accessToken: TOKEN_A, athleteId: ATHLETE });
    expect(validCredentials({ accessToken: TOKEN_A, athleteId: "nope" })).toEqual({ accessToken: TOKEN_A });
    expect(validCredentials({ accessToken: "" })).toBeNull();
    expect(validCredentials({ accessToken: "not a token" })).toBeNull();
    expect(validCredentials({ accessToken: "a.b.c".repeat(2000) })).toBeNull();
  });

  it("are never read from the address, and a token found there is removed", () => {
    window.history.replaceState(null, "", `/app/dashboard#access_token=${TOKEN_A}&tab=map`);
    expect(readCredentials()).toBeNull();
    expect(window.location.href).not.toContain(TOKEN_A);
    expect(window.location.hash).toBe("#tab=map");
  });

  it("never reach localStorage or the console", () => {
    const log = vi.spyOn(console, "log");
    const warn = vi.spyOn(console, "warn");
    const error = vi.spyOn(console, "error");
    window.__COACHW_AUTH__ = { accessToken: TOKEN_A };
    readCredentials();
    setCredentials({ accessToken: TOKEN_A2 });
    expect(JSON.stringify({ ...window.localStorage })).not.toContain(TOKEN_A.split(".")[1]);
    for (const spy of [log, warn, error]) expect(JSON.stringify(spy.mock.calls)).not.toContain("access");
    vi.restoreAllMocks();
  });

  it("name the account for the cache, never the token", () => {
    expect(tokenSubject(TOKEN_A)).toBe("user-a");
    expect(tokenSubject("x.y.z")).toBeNull();
    expect(identityOf({ accessToken: TOKEN_A, athleteId: ATHLETE })).toBe("u:user-a");
    expect(identityOf({ accessToken: "x.y.z", athleteId: ATHLETE })).toBe(ATHLETE);
    expect(identityOf({ accessToken: "x.y.z" })).toBeNull();
    expect(identityOf({ inviteCode: "c", athleteId: ATHLETE })).toBe(ATHLETE);
  });
});

describe("window.__COACHW_SET_AUTH__", () => {
  it("swaps in a refreshed token at once and tells the page", () => {
    installAuthBridge();
    window.__COACHW_AUTH__ = { accessToken: TOKEN_A };
    readCredentials();
    const heard = vi.fn();
    window.addEventListener(AUTH_EVENT, heard);
    expect(window.__COACHW_SET_AUTH__!({ accessToken: TOKEN_A2 })).toBe(true);
    window.removeEventListener(AUTH_EVENT, heard);
    expect(heard).toHaveBeenCalledTimes(1);
    expect(readCredentials()).toEqual({ accessToken: TOKEN_A2 });
    // a reload in the same WebView keeps the newest token
    delete window.__COACHW_AUTH__;
    expect(readCredentials()).toEqual({ accessToken: TOKEN_A2 });
  });

  it("keeps the current credentials when given something unusable", () => {
    installAuthBridge();
    setCredentials({ accessToken: TOKEN_A });
    expect(window.__COACHW_SET_AUTH__!({ accessToken: "garbage" })).toBe(false);
    expect(readCredentials()).toEqual({ accessToken: TOKEN_A });
  });

  it("signs out with null and forgets everything kept", () => {
    installAuthBridge();
    setCredentials({ accessToken: TOKEN_B });
    expect(window.__COACHW_SET_AUTH__!(null)).toBe(true);
    expect(readCredentials()).toBeNull();
    expect(window.sessionStorage.length).toBe(0);
  });

  it("moves an invite-code page over to Bearer", () => {
    window.__COACHW_AUTH__ = { inviteCode: "c", athleteId: ATHLETE };
    readCredentials();
    setCredentials({ accessToken: TOKEN_A, athleteId: ATHLETE });
    expect(readCredentials()).toEqual({ accessToken: TOKEN_A, athleteId: ATHLETE });
  });
});

describe("credentials injected read-only by an installed build", () => {
  // DashboardBridge.swift (PR #13) defines window.__COACHW_AUTH__ writable: false,
  // configurable: false. A separate window keeps that frozen property out of the other tests.
  const frozenWindow = () => {
    const frame = document.createElement("iframe");
    document.body.append(frame);
    const win = frame.contentWindow!;
    Object.defineProperty(win, "__COACHW_AUTH__", {
      value: Object.freeze({ inviteCode: "old-invite", athleteId: ATHLETE }),
      writable: false,
      configurable: false,
    });
    return { win, done: () => frame.remove() };
  };
  const TOKEN = `${btoa(JSON.stringify({ alg: "HS256" }))}.${btoa(JSON.stringify({ sub: "u1" })).replace(/=+$/, "")}.sig`;

  it("swaps in new credentials without throwing and tells the page", () => {
    const { win, done } = frozenWindow();
    expect(() => (win as unknown as { eval(code: string): unknown }).eval('"use strict"; window.__COACHW_AUTH__ = null')).toThrow(); // really frozen
    expect(readCredentials(win)).toEqual({ inviteCode: "old-invite", athleteId: ATHLETE });
    installAuthBridge(win);
    const told = vi.fn();
    win.addEventListener(AUTH_EVENT, told);
    expect(win.__COACHW_SET_AUTH__!({ accessToken: TOKEN })).toBe(true);
    expect(told).toHaveBeenCalledTimes(1);
    expect(readCredentials(win)).toEqual({ accessToken: TOKEN });
    done();
  });

  it("stays signed out after null instead of falling back to the frozen value", () => {
    const { win, done } = frozenWindow();
    installAuthBridge(win);
    expect(win.__COACHW_SET_AUTH__!(null)).toBe(true);
    expect(readCredentials(win)).toBeNull();
    expect(readCredentials(win)).toBeNull();
    done();
  });

  it("still lets a writable injection replace a value set through the bridge", () => {
    installAuthBridge();
    window.__COACHW_SET_AUTH__!({ accessToken: TOKEN });
    window.__COACHW_AUTH__ = { inviteCode: "newer", athleteId: ATHLETE };
    expect(readCredentials()).toEqual({ inviteCode: "newer", athleteId: ATHLETE });
  });
});
