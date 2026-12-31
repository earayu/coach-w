import { authHeaders, type Credentials } from "./auth";
import type { Dashboard, Year } from "./types";

// Same origin in production (Caddy: /v1/* → API). Dev proxies /v1 (vite.config.ts).
const BASE = (import.meta.env.VITE_API_BASE as string | undefined) ?? "";

export type ApiError = "not_found" | "unauthorized" | "forbidden" | "network" | "server";

export class DashboardError extends Error {
  constructor(public readonly kind: ApiError, public readonly status = 0) {
    super(kind);
  }
}

async function get(path: string, headers: Record<string, string>, signal?: AbortSignal): Promise<Dashboard> {
  let res: Response;
  try {
    res = await fetch(BASE + path, {
      headers: { Accept: "application/json", ...headers },
      credentials: "omit",
      referrerPolicy: "no-referrer",
      signal,
    });
  } catch (e) {
    if ((e as Error).name === "AbortError") throw e;
    throw new DashboardError("network");
  }
  if (res.status === 404) throw new DashboardError("not_found", 404);
  if (res.status === 401 || res.status === 422) throw new DashboardError("unauthorized", res.status);
  if (res.status === 403) throw new DashboardError("forbidden", 403);
  if (!res.ok) throw new DashboardError("server", res.status);
  return normalize((await res.json()) as Dashboard);
}

/** Tolerate missing arrays so an older or partial response never crashes the page. */
export function normalize(d: Partial<Dashboard>): Dashboard {
  return {
    profile: d.profile ?? { handle: null, display_name: "" },
    year: d.year ?? "all",
    years: d.years ?? [],
    summary: d.summary ?? {
      run_count: 0,
      active_days: 0,
      total_distance_m: 0,
      total_distance_km: 0,
      total_duration_s: 0,
      avg_pace_s_per_km: null,
      avg_heart_rate: null,
      total_elevation_gain_m: null,
      longest_run: null,
      hottest_month: null,
    },
    heatmap: d.heatmap ?? [],
    monthly: d.monthly ?? [],
    runs: d.runs ?? [],
  };
}

export function publicDashboard(handle: string, year: Year, signal?: AbortSignal): Promise<Dashboard> {
  return get(`/v1/u/${encodeURIComponent(handle)}/dashboard?year=${year}`, {}, signal);
}

/** The signed-in person's own dashboard: Bearer for an account, invite headers otherwise. */
export function myDashboard(creds: Credentials, year: Year, signal?: AbortSignal): Promise<Dashboard> {
  return get(`/v1/me/dashboard?year=${year}`, authHeaders(creds), signal);
}
