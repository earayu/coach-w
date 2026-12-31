import { useEffect, useMemo, useRef, useState } from "preact/hooks";
import { heatLevel, heatYears, HEAT_COLORS, yearGrid, type Cell, type YearGrid } from "../lib/calendar";
import { formatDate, formatWeekday } from "../lib/format";
import type { HeatDay } from "../lib/types";

const CELL = 11;
const GAP = 3;
const STEP = CELL + GAP;
const LEFT = 22;
const TOP = 16;

export function Heatmap({ days, year }: { days: HeatDay[]; year: "all" | number }) {
  const years = useMemo(() => heatYears(days, year), [days, year]);
  const [picked, setPicked] = useState<Cell | null>(null);
  useEffect(() => setPicked(null), [days]);
  return (
    <div class="heat">
      <div class="heat-info" aria-live="polite">
        {picked ? (
          <span>
            <b>{formatDate(picked.date)}</b> {formatWeekday(picked.date)} ·{" "}
            {picked.count ? `${picked.km.toFixed(2)} km · ${picked.count} 次` : "休息"}
          </span>
        ) : (
          <span class="muted">点击格子查看当天跑量</span>
        )}
      </div>
      {years.map((y) => (
        <YearRow key={y} year={y} days={days} picked={picked} onPick={setPicked} label={years.length > 1} />
      ))}
      <div class="heat-legend muted small">
        少
        {HEAT_COLORS.map((c) => (
          <i key={c} style={{ background: c }} />
        ))}
        多
      </div>
    </div>
  );
}

/**
 * Where a narrow screen starts: the last week with a run sits near the right edge, so a year
 * that only has runs in January does not open on an empty December. No runs: the year's end.
 */
export function scrollTarget(grid: YearGrid, viewWidth: number, scrollWidth: number): number {
  const max = Math.max(0, scrollWidth - viewWidth);
  const active = grid.cells.filter((c) => c.count > 0);
  if (!active.length) return max;
  const lastCol = Math.max(...active.map((c) => c.col));
  const right = LEFT + (lastCol + 1) * STEP + STEP * 2; // two empty weeks of air on the right
  return Math.max(0, Math.min(max, right - viewWidth));
}

function YearRow({ year, days, picked, onPick, label }: { year: number; days: HeatDay[]; picked: Cell | null; onPick: (c: Cell) => void; label: boolean }) {
  const grid = useMemo(() => yearGrid(year, days), [year, days]);
  const scroller = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const el = scroller.current;
    if (el) el.scrollLeft = scrollTarget(grid, el.clientWidth, el.scrollWidth);
  }, [grid]);
  const w = LEFT + grid.weeks * STEP;
  const h = TOP + 7 * STEP;
  return (
    <div class="heat-year">
      {label && <div class="heat-year-label">{year}</div>}
      <div class="heat-scroll" ref={scroller}>
        <svg width={w} height={h} viewBox={`0 0 ${w} ${h}`} role="grid" aria-label={`${year} 年打卡热力图`}>
          {grid.monthStarts.map((m) => (
            <text key={m.month} x={LEFT + m.col * STEP} y={10} class="heat-month">
              {m.month}月
            </text>
          ))}
          {["一", "三", "五"].map((d, i) => (
            <text key={d} x={0} y={TOP + (i * 2) * STEP + CELL - 1} class="heat-month">
              {d}
            </text>
          ))}
          {grid.cells.map((c) => (
            <rect
              key={c.date}
              x={LEFT + c.col * STEP}
              y={TOP + c.row * STEP}
              width={CELL}
              height={CELL}
              rx={2.5}
              fill={HEAT_COLORS[heatLevel(c.km)]}
              class={picked?.date === c.date ? "heat-cell on" : "heat-cell"}
              onClick={() => onPick(c)}
              onMouseEnter={() => onPick(c)}
            >
              <title>{`${c.date} ${c.count ? `${c.km} km` : ""}`}</title>
            </rect>
          ))}
        </svg>
      </div>
    </div>
  );
}
