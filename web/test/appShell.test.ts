import { describe, expect, it } from "vitest";
import { isAppPath, lockAppGestures } from "../src/lib/appShell";

describe("app shell", () => {
  it("only locks the in-app page", () => {
    expect(isAppPath("/app/dashboard")).toBe(true);
    expect(isAppPath("/app")).toBe(true);
    expect(isAppPath("/u/demo")).toBe(false);
    expect(isAppPath("/apples")).toBe(false);
  });

  it("marks the page and cancels Safari pinch gestures", () => {
    const undo = lockAppGestures(document);
    expect(document.documentElement.classList.contains("in-app")).toBe(true);
    const e = new Event("gesturestart", { cancelable: true });
    document.dispatchEvent(e);
    expect(e.defaultPrevented).toBe(true);
    undo();
    expect(document.documentElement.classList.contains("in-app")).toBe(false);
    const after = new Event("gesturestart", { cancelable: true });
    document.dispatchEvent(after);
    expect(after.defaultPrevented).toBe(false);
  });
});
