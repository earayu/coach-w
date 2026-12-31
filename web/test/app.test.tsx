import { render } from "preact";
import { act } from "preact/test-utils";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { App } from "../src/App";
import { pageOf, yearFromSearch } from "../src/route";

let root: HTMLElement;

beforeEach(() => {
  root = document.createElement("div");
  document.body.appendChild(root);
  window.sessionStorage.clear();
  delete window.__COACHW_AUTH__;
});
afterEach(() => {
  render(null, root);
  root.remove();
  vi.unstubAllGlobals();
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
    expect(root.textContent).toContain("还没有跑步记录");
  });
});
