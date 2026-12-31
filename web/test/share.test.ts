import { afterEach, describe, expect, it, vi } from "vitest";
import { sharePng } from "../src/lib/share";

const PNG = new Uint8Array([137, 80, 78, 71, 13, 10, 26, 10, 1, 2, 3]);

afterEach(() => {
  delete window.webkit;
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("sharePng", () => {
  it("hands the PNG to the Coach W app bridge first, as a data URL", async () => {
    const postMessage = vi.fn();
    window.webkit = { messageHandlers: { coachwShare: { postMessage } } };
    const share = vi.fn();
    vi.stubGlobal("navigator", { ...navigator, share, canShare: () => true });
    const result = await sharePng(new Blob([PNG], { type: "image/png" }), "coachw-2026.png");
    expect(result).toBe("app");
    expect(share).not.toHaveBeenCalled();
    expect(postMessage).toHaveBeenCalledTimes(1);
    const msg = postMessage.mock.calls[0][0] as { type: string; dataUrl: string; filename: string };
    expect(msg.type).toBe("png");
    expect(msg.filename).toBe("coachw-2026.png");
    expect(msg.dataUrl.startsWith("data:image/png;base64,")).toBe(true);
    const bytes = Uint8Array.from(atob(msg.dataUrl.split(",")[1]), (c) => c.charCodeAt(0));
    expect([...bytes]).toEqual([...PNG]);
  });

  it("uses the Web Share API with a file without the bridge", async () => {
    const share = vi.fn(async () => undefined);
    vi.stubGlobal("navigator", { ...navigator, share, canShare: () => true });
    expect(await sharePng(new Blob([PNG], { type: "image/png" }), "a.png")).toBe("web-share");
    const data = (share.mock.calls[0] as unknown as [ShareData])[0];
    expect(data.files?.[0].name).toBe("a.png");
  });

  it("treats a dismissed share sheet as cancelled", async () => {
    const share = vi.fn(async () => Promise.reject(new DOMException("x", "AbortError")));
    vi.stubGlobal("navigator", { ...navigator, share, canShare: () => true });
    expect(await sharePng(new Blob([PNG]), "a.png")).toBe("cancelled");
  });

  it("downloads when nothing else can share files", async () => {
    vi.stubGlobal("navigator", { ...navigator, share: undefined, canShare: undefined });
    URL.createObjectURL = vi.fn(() => "blob:poster");
    URL.revokeObjectURL = vi.fn();
    const click = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});
    expect(await sharePng(new Blob([PNG]), "a.png")).toBe("download");
    expect(click).toHaveBeenCalled();
  });
});
