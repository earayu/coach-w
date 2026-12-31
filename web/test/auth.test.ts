import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { readCredentials, takeHashCredentials, validCredentials } from "../src/lib/auth";

const ATHLETE = "3f2b8c1e-9a4d-4e7f-b6a1-0c5d2e8f9a7b";

beforeEach(() => {
  window.sessionStorage.clear();
  delete window.__COACHW_AUTH__;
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
    expect(readCredentials()?.inviteCode).toBe("injected");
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
