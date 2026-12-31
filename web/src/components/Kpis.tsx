import { formatDate, formatHeartRate, formatHours, formatMonth, formatPace, formatTotalKm } from "../lib/format";
import type { Month, Summary } from "../lib/types";

export function Kpis({ summary: s }: { summary: Summary }) {
  const items: { label: string; value: string; unit?: string; sub?: string }[] = [
    { label: "跑步次数", value: String(s.run_count), unit: "次" },
    { label: "活跃天数", value: String(s.active_days), unit: "天" },
    { label: "平均配速", value: formatPace(s.avg_pace_s_per_km), unit: "/km" },
    { label: "平均心率", value: formatHeartRate(s.avg_heart_rate), unit: "bpm" },
    {
      label: "最长单次",
      value: s.longest_run ? (s.longest_run.distance_m / 1000).toFixed(2) : "--",
      unit: "km",
      sub: s.longest_run ? formatDate(s.longest_run.local_date) : undefined,
    },
    {
      label: "最热月份",
      value: s.hottest_month ? formatMonth(s.hottest_month.month) : "--",
      sub: s.hottest_month ? `${formatTotalKm(s.hottest_month.distance_km)} km · ${s.hottest_month.run_count} 次` : undefined,
    },
  ];
  return (
    <section class="kpis">
      <div class="hero">
        <div class="hero-label">总距离</div>
        <div class="hero-value">
          <span class="num">{formatTotalKm(s.total_distance_km)}</span>
          <span class="unit">km</span>
        </div>
        <div class="hero-sub muted">
          {formatHours(s.total_duration_s)} 小时
          {s.total_elevation_gain_m != null && ` · 累计爬升 ${Math.round(s.total_elevation_gain_m)} m`}
        </div>
      </div>
      <div class="kpi-grid">
        {items.map((k) => (
          <div class="kpi" key={k.label}>
            <div class="kpi-label">{k.label}</div>
            <div class="kpi-value">
              <span class="num">{k.value}</span>
              {k.unit && <span class="unit">{k.unit}</span>}
            </div>
            {k.sub && <div class="kpi-sub muted">{k.sub}</div>}
          </div>
        ))}
      </div>
    </section>
  );
}

export function MonthlyBars({ months }: { months: Month[] }) {
  const shown = months.slice(-12);
  if (!shown.length) return <p class="muted small">暂无数据</p>;
  const max = Math.max(1, ...shown.map((m) => m.distance_km));
  return (
    <div class="bars" role="list">
      {shown.map((m) => (
        <div class="bar" role="listitem" key={m.month} title={`${formatMonth(m.month)} ${m.distance_km} km`}>
          <span class="bar-value">{m.distance_km >= 100 ? Math.round(m.distance_km) : m.distance_km.toFixed(0)}</span>
          <span class="bar-track">
            <span class={`bar-fill ${m.distance_km === max ? "max" : ""}`} style={{ height: `${Math.max(3, (m.distance_km / max) * 100)}%` }} />
          </span>
          <span class="bar-label">{Number(m.month.slice(5))}月</span>
        </div>
      ))}
    </div>
  );
}
