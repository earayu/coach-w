// Which page an address is. Caddy only sends /u/*, /app/* and the exact /privacy, /terms, /support
// and /download here (deploy/Caddyfile).

export type Page =
  | { kind: "public"; handle: string }
  | { kind: "app" }
  | { kind: "privacy" }
  | { kind: "terms" }
  | { kind: "support" }
  | { kind: "download" }
  | { kind: "unknown" };

type StaticPage = "privacy" | "terms" | "support" | "download";
const STATIC_PAGES = new Set<string>(["privacy", "terms", "support", "download"]);

const HANDLE = /^[a-z0-9][a-z0-9_-]{1,29}$/;

export function pageOf(pathname: string): Page {
  const parts = pathname.split("/").filter(Boolean);
  if (parts[0] === "u" && parts.length >= 2) {
    let handle = "";
    try {
      handle = decodeURIComponent(parts[1]).toLowerCase();
    } catch {
      handle = "";
    }
    // An invalid handle cannot exist: show the same "not public or missing" page, no request.
    return { kind: "public", handle: HANDLE.test(handle) ? handle : "" };
  }
  if (parts[0] === "app") return { kind: "app" };
  if (parts.length === 1 && STATIC_PAGES.has(parts[0])) return { kind: parts[0] as StaticPage };
  return { kind: "unknown" };
}

export function yearFromSearch(search: string): "all" | number {
  const raw = new URLSearchParams(search).get("year");
  return raw && /^\d{4}$/.test(raw) ? Number(raw) : "all";
}
