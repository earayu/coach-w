// The dashboard structure of GET /v1/me/dashboard and /v1/u/{handle}/dashboard
// (server/src/coachw/workouts/dashboard.py, docs/spec.md 11.2).

export interface Profile {
  handle: string | null;
  display_name: string;
}

export interface Summary {
  run_count: number;
  active_days: number;
  total_distance_m: number;
  total_distance_km: number;
  total_duration_s: number;
  avg_pace_s_per_km: number | null;
  avg_heart_rate: number | null;
  total_elevation_gain_m: number | null;
  longest_run: { id: string; local_date: string; distance_m: number; duration_s: number } | null;
  hottest_month: { month: string; distance_km: number; run_count: number } | null;
}

export interface HeatDay {
  date: string;
  distance_km: number;
  count: number;
}

export interface Month {
  month: string;
  distance_km: number;
  count: number;
  avg_pace_s_per_km: number | null;
}

export interface Run {
  id: string;
  local_date: string;
  start_local: string;
  distance_m: number;
  duration_s: number;
  avg_pace_s_per_km: number | null;
  avg_heart_rate: number | null;
  elevation_gain_m: number | null;
  is_indoor: boolean;
  summary_polyline: string | null;
}

export interface Dashboard {
  profile: Profile;
  year: "all" | number;
  years: number[];
  summary: Summary;
  heatmap: HeatDay[];
  monthly: Month[];
  runs: Run[];
}

export type Year = "all" | number;
