// Instant open for the in-app dashboard (COCH-34): every year's /v1/me/dashboard is kept in
// localStorage per athlete, shown at once on open or on a year switch, and refreshed in the
// background (stale-while-revalidate). The iOS app may also inject the all-years dashboard as
// window.__COACHW_BOOT_DATA__ (same JSON as /v1/me/dashboard?year=all) for the very first paint.
//
// Only the owner's own data on the owner's own phone: keys carry who it belongs to (the account
// for a signed-in person, else the athlete id; `identityOf` in auth.ts, never a token), anyone
// else's entries are removed when another person opens the page, everything is removed on
// sign-out (`clearDashCache`), and an auth error drops the entry.

import { normalize } from "./api";
import type { Dashboard, Year } from "./types";

declare global {
  interface Window {
    __COACHW_BOOT_DATA__?: unknown;
  }
}

const PREFIX = "coachw.dash.v1.";
const MAX_AGE_MS = 30 * 86_400_000; // a month-old page is not worth flashing

export interface Cached {
  data: Dashboard;
  /** JSON as stored, to tell cheaply whether a fresh response changed anything. */
  raw: string;
  savedAt: number;
}

export interface DashCache {
  has(year: Year): boolean;
  read(year: Year): Cached | null;
  write(year: Year, data: Dashboard): string | null;
  remove(year: Year): void;
}

function looksLikeDashboard(v: unknown): v is Partial<Dashboard> {
  if (!v || typeof v !== "object") return false;
  const d = v as Partial<Dashboard>;
  return !!d.summary && typeof d.summary === "object" && Array.isArray(d.runs);
}

/** The app-injected all-years dashboard, if it is there and well formed. */
export function bootData(win: Window = window): Dashboard | null {
  const v = win.__COACHW_BOOT_DATA__;
  if (!looksLikeDashboard(v)) return null;
  return normalize({ ...v, year: "all" });
}

function storage(win: Window): Storage | null {
  try {
    return win.localStorage;
  } catch {
    return null; // storage disabled
  }
}

function keysWith(store: Storage, prefix: string): string[] {
  const out: string[] = [];
  for (let i = 0; i < store.length; i++) {
    const k = store.key(i);
    if (k?.startsWith(prefix)) out.push(k);
  }
  return out;
}

/** Remove every cached dashboard on this device (sign-out). */
export function clearDashCache(win: Window = window): void {
  const store = storage(win);
  if (!store) return;
  try {
    for (const k of keysWith(store, PREFIX)) store.removeItem(k);
  } catch {
    // storage disabled
  }
}

/** The cache for one person; drops everyone else's entries on this device. */
export function dashCache(identity: string, win: Window = window, now: () => number = Date.now): DashCache {
  const scope = `${PREFIX}${identity}.`;
  const store = storage(win);
  if (store) for (const k of keysWith(store, PREFIX)) if (!k.startsWith(scope)) store.removeItem(k);
  const key = (year: Year) => `${scope}${year}`;

  return {
    has(year) {
      try {
        return !!store?.getItem(key(year));
      } catch {
        return false;
      }
    },
    read(year) {
      if (!store) return null;
      try {
        const raw = store.getItem(key(year));
        if (!raw) return null;
        const entry = JSON.parse(raw) as { savedAt?: number; data?: unknown };
        if (typeof entry.savedAt !== "number" || now() - entry.savedAt > MAX_AGE_MS || !looksLikeDashboard(entry.data)) {
          store.removeItem(key(year));
          return null;
        }
        const data = normalize(entry.data);
        return { data, raw: JSON.stringify(data), savedAt: entry.savedAt };
      } catch {
        return null;
      }
    },
    write(year, data) {
      const raw = JSON.stringify(data);
      if (!store) return raw;
      const value = JSON.stringify({ savedAt: now(), data });
      try {
        store.setItem(key(year), value);
      } catch {
        // quota: keep only this entry for this athlete and try once more
        for (const k of keysWith(store, scope)) if (k !== key(year)) store.removeItem(k);
        try {
          store.setItem(key(year), value);
        } catch {
          // still too big: the page works without the cache
        }
      }
      return raw;
    },
    remove(year) {
      store?.removeItem(key(year));
    },
  };
}
