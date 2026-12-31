import { useMemo, useState } from "preact/hooks";
import { formatClock, formatDate, formatDuration, formatHeartRate, formatKm, formatPace, runTitle } from "../lib/format";
import type { Run } from "../lib/types";

type Filter = "all" | "outdoor" | "indoor";
const PAGE = 15;

export function RunList({ runs, selected, onPick }: { runs: Run[]; selected: string | null; onPick: (run: Run) => void }) {
  const [filter, setFilter] = useState<Filter>("all");
  const [count, setCount] = useState(PAGE);
  const list = useMemo(
    () => runs.filter((r) => filter === "all" || (filter === "indoor" ? r.is_indoor : !r.is_indoor)),
    [runs, filter],
  );
  const indoor = runs.filter((r) => r.is_indoor).length;
  const filters: [Filter, string, number][] = [
    ["all", "全部", runs.length],
    ["outdoor", "室外", runs.length - indoor],
    ["indoor", "室内", indoor],
  ];
  return (
    <>
      <div class="chips" role="tablist" aria-label="筛选">
        {filters.map(([f, label, n]) => (
          <button
            key={f}
            role="tab"
            aria-selected={f === filter}
            class={`chip small ${f === filter ? "on" : ""}`}
            onClick={() => {
              setFilter(f);
              setCount(PAGE);
            }}
          >
            {label} {n}
          </button>
        ))}
      </div>
      {list.length === 0 ? (
        <p class="muted small">没有符合条件的跑步</p>
      ) : (
        <ul class="runs">
          {list.slice(0, count).map((r) => (
            <li key={r.id}>
              <button class={`run ${r.id === selected ? "on" : ""}`} onClick={() => onPick(r)}>
                <span class="run-main">
                  <span class="run-title">
                    {runTitle(r.start_local, r.is_indoor)}
                    {r.is_indoor && <span class="tag">室内</span>}
                  </span>
                  <span class="muted small">
                    {formatDate(r.local_date)} {formatClock(r.start_local)}
                  </span>
                </span>
                <span class="run-km">
                  {formatKm(r.distance_m)}
                  <small>km</small>
                </span>
                <span class="run-stats muted small">
                  <span>{formatPace(r.avg_pace_s_per_km)}</span>
                  <span>{formatDuration(r.duration_s)}</span>
                  <span>♥ {formatHeartRate(r.avg_heart_rate)}</span>
                </span>
              </button>
            </li>
          ))}
        </ul>
      )}
      {count < list.length && (
        <button class="btn ghost block" onClick={() => setCount((c) => c + PAGE * 2)}>
          显示更多（还有 {list.length - count} 次）
        </button>
      )}
    </>
  );
}
