// A synthetic dashboard (112 runs, two years, some indoor, a trip to a second city) shaped exactly
// like server/src/coachw/workouts/dashboard.py. Made-up routes only: the repo never holds real runs.

function encode(points) {
  let out = "";
  let pl = 0;
  let pg = 0;
  const put = (value) => {
    let v = value < 0 ? ~(value << 1) : value << 1;
    while (v >= 0x20) {
      out += String.fromCharCode((0x20 | (v & 0x1f)) + 63);
      v >>= 5;
    }
    out += String.fromCharCode(v + 63);
  };
  for (const [la, ln] of points) {
    const lat = Math.round(la * 1e5);
    const lng = Math.round(ln * 1e5);
    put(lat - pl);
    put(lng - pg);
    pl = lat;
    pg = lng;
  }
  return out;
}

function rng(seed) {
  let s = seed >>> 0;
  return () => {
    s = (s * 1664525 + 1013904223) >>> 0;
    return s / 2 ** 32;
  };
}

/** A wobbly loop or out-and-back of about `km` kilometres around (lat, lng). */
function route(rand, lat, lng, km) {
  const pts = [];
  const kind = rand();
  const r = (km / (2 * Math.PI)) * (0.7 + rand() * 0.3);
  const dLat = r / 111;
  const dLng = r / (111 * Math.cos((lat * Math.PI) / 180));
  const cx = lat + (rand() - 0.5) * 0.03;
  const cy = lng + (rand() - 0.5) * 0.03;
  const n = 80 + Math.floor(rand() * 60);
  const phase = rand() * Math.PI * 2;
  for (let i = 0; i <= n; i++) {
    const t = (i / n) * Math.PI * 2 * (kind < 0.7 ? 0.92 : 0.5);
    const wob = 1 + 0.18 * Math.sin(t * 3 + phase) + 0.08 * Math.sin(t * 7);
    if (kind < 0.7) pts.push([cx + dLat * wob * Math.sin(t + phase), cy + dLng * wob * Math.cos(t + phase)]);
    else pts.push([cx + dLat * 2 * (i / n) * Math.cos(phase) + dLat * 0.1 * Math.sin(t * 6), cy + dLng * 2 * (i / n) * Math.sin(phase)]);
  }
  return pts;
}

const pad = (n) => String(n).padStart(2, "0");

export function makeRuns(count = 112, seed = 7) {
  const rand = rng(seed);
  const runs = [];
  let day = new Date(Date.UTC(2026, 11, 28));
  for (let i = 0; i < count; i++) {
    day = new Date(day.getTime() - (1 + Math.floor(rand() * 8)) * 86400000);
    const indoor = rand() < 0.14;
    const trip = !indoor && i % 37 === 5;
    const km = 3 + rand() * (rand() < 0.1 ? 18 : 9);
    const pace = 290 + rand() * 110;
    const hour = 5 + Math.floor(rand() * 16);
    const date = day.toISOString().slice(0, 10);
    const [lat, lng] = trip ? [31.23, 121.47] : [22.33, 114.17];
    const pts = indoor ? [] : route(rand, lat, lng, km);
    const half = i === 0 && !indoor; // the newest run is a long half marathon (H:MM:SS on posters)
    runs.push({
      id: `00000000-0000-4000-8000-${String(i).padStart(12, "0")}`,
      local_date: date,
      start_local: `${date}T${pad(hour)}:${pad(Math.floor(rand() * 60))}:00+08:00`,
      distance_m: half ? 21110 : Math.round(km * 10000) / 10,
      duration_s: half ? 10166 : Math.round(km * pace * 10) / 10,
      avg_pace_s_per_km: half ? 482 : Math.round(pace),
      avg_heart_rate: half ? 162 : rand() < 0.08 ? null : Math.round((138 + rand() * 30) * 10) / 10,
      elevation_gain_m: indoor ? null : Math.round(rand() * 120),
      is_indoor: indoor,
      summary_polyline: indoor ? null : encode(pts),
    });
  }
  return runs;
}

const km2 = (m) => Math.round(m / 10) / 100;
const paceOf = (s, m) => (m > 0 ? Math.round(s / (m / 1000)) : null);

/**
 * @param {any[]} allRuns
 * @param {"all" | number} [year]
 * @param {{ handle: string | null, display_name: string }} [profile]
 */
export function dashboardOf(allRuns, year = "all", profile = { handle: "demo", display_name: "晨跑的阿杰" }) {
  const years = [...new Set(allRuns.map((r) => Number(r.local_date.slice(0, 4))))].sort((a, b) => b - a);
  const runs = allRuns.filter((r) => year === "all" || Number(r.local_date.slice(0, 4)) === year);
  const dist = runs.reduce((a, r) => a + r.distance_m, 0);
  const dur = runs.reduce((a, r) => a + r.duration_s, 0);
  const withHr = runs.filter((r) => r.avg_heart_rate != null);
  const hrS = withHr.reduce((a, r) => a + r.duration_s, 0);
  const group = (key) => {
    const m = new Map();
    for (const r of runs) {
      const k = key(r);
      if (!m.has(k)) m.set(k, []);
      m.get(k).push(r);
    }
    return [...m.entries()].sort(([a], [b]) => (a < b ? -1 : 1));
  };
  const months = group((r) => r.local_date.slice(0, 7));
  const longest = runs.reduce((a, r) => (!a || r.distance_m > a.distance_m ? r : a), null);
  const hottest = months.reduce((a, kv) => {
    const d = kv[1].reduce((x, r) => x + r.distance_m, 0);
    return !a || d >= a.d ? { k: kv[0], d, n: kv[1].length } : a;
  }, null);
  const elev = runs.filter((r) => r.elevation_gain_m != null);
  return {
    profile,
    year,
    years,
    summary: {
      run_count: runs.length,
      active_days: new Set(runs.map((r) => r.local_date)).size,
      total_distance_m: Math.round(dist * 10) / 10,
      total_distance_km: km2(dist),
      total_duration_s: Math.round(dur * 10) / 10,
      avg_pace_s_per_km: paceOf(dur, dist),
      avg_heart_rate: hrS ? Math.round((withHr.reduce((a, r) => a + r.avg_heart_rate * r.duration_s, 0) / hrS) * 10) / 10 : null,
      total_elevation_gain_m: elev.length ? elev.reduce((a, r) => a + r.elevation_gain_m, 0) : null,
      longest_run: longest && { id: longest.id, local_date: longest.local_date, distance_m: longest.distance_m, duration_s: longest.duration_s },
      hottest_month: hottest && { month: hottest.k, distance_km: km2(hottest.d), run_count: hottest.n },
    },
    heatmap: group((r) => r.local_date).map(([date, rs]) => ({
      date,
      distance_km: km2(rs.reduce((a, r) => a + r.distance_m, 0)),
      count: rs.length,
    })),
    monthly: months.map(([month, rs]) => {
      const d = rs.reduce((a, r) => a + r.distance_m, 0);
      return { month, distance_km: km2(d), count: rs.length, avg_pace_s_per_km: paceOf(rs.reduce((a, r) => a + r.duration_s, 0), d) };
    }),
    runs,
  };
}
