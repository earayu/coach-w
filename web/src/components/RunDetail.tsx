import { formatDate, formatDuration, formatElevation, formatHeartRate, formatKm, formatPace, formatWeekday, runTitle, formatClock } from "../lib/format";
import type { Run } from "../lib/types";

export function RunDetail({ run, onClose, onPoster }: { run: Run; onClose: () => void; onPoster: () => void }) {
  return (
    <div class="detail" role="region" aria-label="单次跑步">
      <div class="detail-head">
        <div>
          <div class="detail-title">{runTitle(run.start_local, run.is_indoor)}</div>
          <div class="muted small">
            {formatDate(run.local_date)} {formatWeekday(run.local_date)} {formatClock(run.start_local)}
          </div>
        </div>
        <button class="icon-btn" aria-label="取消选择" onClick={onClose}>
          ×
        </button>
      </div>
      <div class="detail-stats">
        <Stat label="距离" value={formatKm(run.distance_m)} unit="km" accent />
        <Stat label="配速" value={formatPace(run.avg_pace_s_per_km)} />
        <Stat label="时长" value={formatDuration(run.duration_s)} />
        <Stat label="心率" value={formatHeartRate(run.avg_heart_rate)} unit="bpm" />
        <Stat label="爬升" value={formatElevation(run.elevation_gain_m)} unit="m" />
      </div>
      <button class="btn primary block" onClick={onPoster}>
        生成这次跑步的海报
      </button>
    </div>
  );
}

function Stat({ label, value, unit, accent }: { label: string; value: string; unit?: string; accent?: boolean }) {
  return (
    <div class="dstat">
      <div class={`num ${accent ? "accent" : ""}`}>
        {value}
        {unit && <small>{unit}</small>}
      </div>
      <div class="muted small">{label}</div>
    </div>
  );
}
