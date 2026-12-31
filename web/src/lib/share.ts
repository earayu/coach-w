// Saving / sharing a poster, best channel first:
//   1. the Coach W iOS app: window.webkit.messageHandlers.coachwShare (COCH-29, DashboardBridge.swift)
//      takes { type: "png", dataUrl: "data:image/png;base64,…", filename } and opens the share
//      sheet; its navigator.share shim refuses files on purpose, so this must come first
//   2. the Web Share API with a file (Safari, Android Chrome)
//   3. a download link (desktop browsers)

export interface ShareHandler {
  postMessage(message: unknown): void;
}

declare global {
  interface Window {
    webkit?: { messageHandlers?: Record<string, ShareHandler | undefined> };
  }
}

export type ShareResult = "app" | "web-share" | "download" | "cancelled";

export function appShareHandler(win: Window = window): ShareHandler | null {
  return win.webkit?.messageHandlers?.coachwShare ?? null;
}

export function blobToDataUrl(blob: Blob): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result));
    reader.onerror = () => reject(reader.error ?? new Error("read failed"));
    reader.readAsDataURL(blob);
  });
}

export async function sharePng(blob: Blob, filename: string, win: Window = window): Promise<ShareResult> {
  const app = appShareHandler(win);
  if (app) {
    const dataUrl = await blobToDataUrl(blob.type === "image/png" ? blob : new Blob([blob], { type: "image/png" }));
    app.postMessage({ type: "png", dataUrl, filename });
    return "app";
  }
  const nav = win.navigator;
  const file = new File([blob], filename, { type: "image/png" });
  if (typeof nav.canShare === "function" && typeof nav.share === "function" && nav.canShare({ files: [file] })) {
    try {
      await nav.share({ files: [file], title: "Coach W 跑步海报" });
      return "web-share";
    } catch (e) {
      if ((e as Error).name === "AbortError") return "cancelled";
      // refused (e.g. no permission): fall through to a download
    }
  }
  const url = URL.createObjectURL(blob);
  const a = win.document.createElement("a");
  a.href = url;
  a.download = filename;
  win.document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 10_000);
  return "download";
}
