// Which page an address is. Caddy only sends /u/*, /app/* and /privacy here (deploy/Caddyfile).

export type Page =
  | { kind: "public"; handle: string }
  | { kind: "app" }
  | { kind: "privacy" }
  | { kind: "unknown" };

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
  if (parts[0] === "privacy" && parts.length === 1) return { kind: "privacy" };
  return { kind: "unknown" };
}

export function yearFromSearch(search: string): "all" | number {
  const raw = new URLSearchParams(search).get("year");
  return raw && /^\d{4}$/.test(raw) ? Number(raw) : "all";
}
