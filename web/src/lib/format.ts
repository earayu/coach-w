// Display formats. Pace is M'SS" per kilometre, as runners say it.

export function formatPace(secondsPerKm: number | null | undefined): string {
  if (secondsPerKm == null || !Number.isFinite(secondsPerKm) || secondsPerKm <= 0) return "--";
  const total = Math.round(secondsPerKm);
  const m = Math.floor(total / 60);
  const s = total % 60;
  return `${m}'${String(s).padStart(2, "0")}"`;
}

/** 3725 → "1:02:05", 1505 → "25:05". */
export function formatDuration(seconds: number | null | undefined): string {
  if (seconds == null || !Number.isFinite(seconds) || seconds < 0) return "--";
  const total = Math.round(seconds);
  const h = Math.floor(total / 3600);
  const m = Math.floor((total % 3600) / 60);
  const s = total % 60;
  const mm = String(m).padStart(h ? 2 : 1, "0");
  const ss = String(s).padStart(2, "0");
  return h ? `${h}:${mm}:${ss}` : `${mm}:${ss}`;
}

/** Total time in hours for big numbers: 45296 → "12.6". */
export function formatHours(seconds: number | null | undefined): string {
  if (seconds == null || !Number.isFinite(seconds) || seconds <= 0) return "0";
  const h = seconds / 3600;
  return h >= 100 ? String(Math.round(h)) : h.toFixed(1);
}

export function formatKm(metres: number | null | undefined, digits = 2): string {
  if (metres == null || !Number.isFinite(metres)) return "--";
  return (metres / 1000).toFixed(digits);
}

/** Big totals without trailing noise: 1234.56 → "1,235", 86.4 → "86.4". */
export function formatTotalKm(km: number | null | undefined): string {
  if (km == null || !Number.isFinite(km)) return "0";
  if (km >= 1000) return Math.round(km).toLocaleString("en-US");
  if (km >= 100) return km.toFixed(0);
  return km.toFixed(1);
}

export function formatHeartRate(bpm: number | null | undefined): string {
  if (bpm == null || !Number.isFinite(bpm) || bpm <= 0) return "--";
  return String(Math.round(bpm));
}

export function formatElevation(metres: number | null | undefined): string {
  if (metres == null || !Number.isFinite(metres)) return "--";
  return String(Math.round(metres));
}

/** "2026-05-03" → "2026.05.03". */
export function formatDate(isoDate: string): string {
  return isoDate.slice(0, 10).replaceAll("-", ".");
}

/** "2026-05" → "2026年5月". */
export function formatMonth(month: string): string {
  const [y, m] = month.split("-");
  return `${y}年${Number(m)}月`;
}

/** Local start time "2026-05-03T06:41:00+08:00" → "06:41". */
export function formatClock(startLocal: string): string {
  const match = /T(\d{2}):(\d{2})/.exec(startLocal);
  return match ? `${match[1]}:${match[2]}` : "";
}

const WEEKDAYS = ["周日", "周一", "周二", "周三", "周四", "周五", "周六"];

export function formatWeekday(isoDate: string): string {
  const [y, m, d] = isoDate.slice(0, 10).split("-").map(Number);
  return WEEKDAYS[new Date(Date.UTC(y, m - 1, d)).getUTCDay()];
}

/** A run's short title: time of day + "跑". */
export function runTitle(startLocal: string, indoor: boolean): string {
  if (indoor) return "室内跑";
  const hour = Number(/T(\d{2})/.exec(startLocal)?.[1] ?? 12);
  if (hour < 5) return "深夜跑";
  if (hour < 9) return "晨跑";
  if (hour < 12) return "上午跑";
  if (hour < 14) return "午间跑";
  if (hour < 18) return "下午跑";
  if (hour < 20) return "傍晚跑";
  return "夜跑";
}
