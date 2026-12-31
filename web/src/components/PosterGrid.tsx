import { useMemo, useState } from "preact/hooks";
import { routeSvgPath } from "../lib/draw";
import { formatDate, formatKm, formatPace } from "../lib/format";
import type { Route } from "../lib/geo";
import type { Run } from "../lib/types";

const PAGE = 12;

/** Every outdoor run as its own glowing route card, newest first. */
export function PosterGrid({ routes, onPick }: { routes: Route[]; onPick: (run: Run) => void }) {
  const [count, setCount] = useState(PAGE);
  const shown = routes.slice(0, count);
  return (
    <>
      <div class="poster-grid">
        {shown.map((r) => (
          <Thumb key={r.run.id} route={r} onPick={onPick} />
        ))}
      </div>
      {count < routes.length && (
        <button class="btn ghost block" onClick={() => setCount((c) => c + PAGE * 2)}>
          显示更多（还有 {routes.length - count} 条）
        </button>
      )}
    </>
  );
}

function Thumb({ route, onPick }: { route: Route; onPick: (run: Run) => void }) {
  const d = useMemo(() => routeSvgPath(route, 100, 100, 12), [route]);
  const { run } = route;
  return (
    <button class="thumb" onClick={() => onPick(run)} aria-label={`${formatDate(run.local_date)} ${formatKm(run.distance_m)} 公里，换成这次的海报`}>
      <svg viewBox="0 0 100 100" class="thumb-route" aria-hidden="true">
        <path d={d} class="glow" />
        <path d={d} class="core" />
      </svg>
      <span class="thumb-km">
        {formatKm(run.distance_m, 1)}
        <small>km</small>
      </span>
      <span class="thumb-meta">
        {formatPace(run.avg_pace_s_per_km)} · {formatDate(run.local_date).slice(2)}
      </span>
    </button>
  );
}
