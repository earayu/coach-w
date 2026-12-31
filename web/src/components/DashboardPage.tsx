import { useCallback, useEffect, useMemo, useRef, useState } from "preact/hooks";
import { DashboardError, type ApiError } from "../lib/api";
import { routesOf } from "../lib/geo";
import type { PosterSpec } from "../lib/poster";
import type { Dashboard, Run, Year } from "../lib/types";
import { Heatmap } from "./Heatmap";
import { Kpis, MonthlyBars } from "./Kpis";
import { PosterGrid } from "./PosterGrid";
import { PosterModal } from "./PosterModal";
import { RouteMap } from "./RouteMap";
import { RunDetail } from "./RunDetail";
import { RunList } from "./RunList";
import { Notice, Skeleton } from "./States";

interface Props {
  mode: "public" | "app";
  initialYear: Year;
  load: (year: Year, signal: AbortSignal) => Promise<Dashboard>;
  shareUrl?: string;
}

export function DashboardPage({ mode, initialYear, load, shareUrl }: Props) {
  const [year, setYear] = useState<Year>(initialYear);
  const [data, setData] = useState<Dashboard | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const [loading, setLoading] = useState(true);
  const [attempt, setAttempt] = useState(0);
  const [selected, setSelected] = useState<string | null>(null);
  const [poster, setPoster] = useState<PosterSpec | null>(null);
  const [toast, setToast] = useState<string | null>(null);
  const mapRef = useRef<HTMLElement>(null);

  // A year switch closes the poster and the picked run: both belong to the data on screen.
  const changeYear = useCallback((y: Year) => {
    setPoster(null);
    setSelected(null);
    setYear(y);
  }, []);

  useEffect(() => {
    const ctrl = new AbortController();
    setLoading(true);
    setError(null);
    load(year, ctrl.signal)
      .then((d) => {
        setData(d);
        setError(null);
        setSelected(null);
        // a year with no runs (an old link): fall back to all years
        if (year !== "all" && d.summary.run_count === 0 && d.years.length) changeYear("all");
      })
      .catch((e: unknown) => {
        if ((e as Error).name === "AbortError") return;
        setError(e instanceof DashboardError ? e.kind : "server");
      })
      .finally(() => {
        if (!ctrl.signal.aborted) setLoading(false);
      });
    return () => ctrl.abort();
    // `load` is a fresh closure on every render of the parent; the page is keyed by who it loads
  }, [year, attempt]);

  useEffect(() => {
    if (mode !== "public") return;
    const url = new URL(window.location.href);
    if (year === "all") url.searchParams.delete("year");
    else url.searchParams.set("year", String(year));
    window.history.replaceState(window.history.state, "", url.pathname + url.search + url.hash);
  }, [year, mode]);

  useEffect(() => {
    if (!toast) return;
    const t = window.setTimeout(() => setToast(null), 2200);
    return () => window.clearTimeout(t);
  }, [toast]);

  const routes = useMemo(() => (data ? routesOf(data.runs) : []), [data]);
  const selectedRun = useMemo(() => data?.runs.find((r) => r.id === selected) ?? null, [data, selected]);

  const focusRun = useCallback((run: Run) => {
    setSelected(run.id);
    mapRef.current?.scrollIntoView({ behavior: "smooth", block: "start" });
  }, []);

  const copyLink = useCallback(async () => {
    if (!shareUrl) return;
    setToast((await copyText(shareUrl)) ? "主页链接已复制" : "复制失败，请长按地址栏复制");
  }, [shareUrl]);

  const retry = error === "network" || error === "server" ? () => setAttempt((n) => n + 1) : undefined;
  if (error && !data) return <Notice kind={error} onRetry={retry} />;
  if (!data) return <Skeleton />;

  const name = data.profile.display_name || (data.profile.handle ? `@${data.profile.handle}` : "我的跑步");
  const yearOptions: Year[] = ["all", ...data.years];
  const empty = data.summary.run_count === 0;

  return (
    <main class={`page ${loading ? "is-loading" : ""}`}>
      <header class="top">
        <div class="brand">
          <svg viewBox="0 0 32 20" width="26" height="16" aria-hidden="true">
            <path d="M2 3l6 14 8-11 8 11 6-14" fill="none" stroke="currentColor" stroke-width="3" stroke-linecap="round" stroke-linejoin="round" />
          </svg>
          <span>COACH W</span>
        </div>
        <div class="top-actions">
          {mode === "public" && shareUrl && (
            <button class="btn ghost small" onClick={copyLink}>
              复制主页链接
            </button>
          )}
        </div>
      </header>

      <section class="hello">
        <h1>{name}</h1>
        {data.profile.handle && mode === "public" && <p class="muted">@{data.profile.handle} · 跑步主页</p>}
        {mode === "app" && <p class="muted">我的跑步主页</p>}
      </section>

      {yearOptions.length > 1 && (
        <nav class="chips years" aria-label="选择年份">
          {yearOptions.map((y) => (
            <button key={y} class={`chip ${y === year ? "on" : ""}`} aria-pressed={y === year} onClick={() => changeYear(y)}>
              {y === "all" ? "全部" : y}
            </button>
          ))}
        </nav>
      )}

      {error ? (
        // the chosen year failed: never leave another year's numbers under its label
        <Notice kind={error} onRetry={retry} />
      ) : empty ? (
        <Notice kind="empty" />
      ) : (
        <>
          <Kpis summary={data.summary} />
          <div class="cta-row">
            <button class="btn primary" disabled={loading} onClick={() => setPoster({ kind: "year", dashboard: data, shareUrl })}>
              生成{data.year === "all" ? "总计" : `${data.year} 年度`}分享海报
            </button>
          </div>

          <section class="card map-card" ref={mapRef}>
            <div class="card-head">
              <h2>轨迹地图</h2>
              <span class="muted small">{routes.length} 条室外路线 · 起终点已隐私裁剪</span>
            </div>
            <RouteMap routes={routes} selected={selected} onSelect={setSelected} />
            {selectedRun && (
              <RunDetail
                run={selectedRun}
                onClose={() => setSelected(null)}
                onPoster={() => setPoster({ kind: "run", run: selectedRun, profile: data.profile, shareUrl })}
              />
            )}
          </section>

          <div class="two-col">
            <section class="card">
              <div class="card-head">
                <h2>打卡热力图</h2>
                <span class="muted small">{data.summary.active_days} 天</span>
              </div>
              <Heatmap days={data.heatmap} year={data.year} />
            </section>
            <section class="card">
              <div class="card-head">
                <h2>月度跑量</h2>
              </div>
              <MonthlyBars months={data.monthly} />
            </section>
          </div>

          {routes.length > 0 && (
            <section class="card">
              <div class="card-head">
                <h2>路线海报墙</h2>
                <span class="muted small">点击生成单次海报</span>
              </div>
              <PosterGrid
                routes={routes}
                onPick={(run) => setPoster({ kind: "run", run, profile: data.profile, shareUrl })}
              />
            </section>
          )}

          <section class="card">
            <div class="card-head">
              <h2>最近跑步</h2>
            </div>
            <RunList runs={data.runs} selected={selected} onPick={focusRun} />
          </section>
        </>
      )}

      <footer class="foot muted small">
        <span>Coach W · 实时语音跑步教练</span>
        <span>路线灵感来自 running_page（MIT）</span>
      </footer>

      {poster && <PosterModal spec={poster} onClose={() => setPoster(null)} onToast={setToast} />}
      {toast && (
        <div class="toast" role="status">
          {toast}
        </div>
      )}
    </main>
  );
}

export async function copyText(value: string): Promise<boolean> {
  try {
    await navigator.clipboard.writeText(value);
    return true;
  } catch {
    // older WebViews: a hidden textarea
    const ta = document.createElement("textarea");
    ta.value = value;
    ta.setAttribute("readonly", "");
    ta.style.position = "fixed";
    ta.style.opacity = "0";
    document.body.appendChild(ta);
    ta.select();
    let ok = false;
    try {
      ok = document.execCommand("copy");
    } catch {
      ok = false;
    }
    ta.remove();
    return ok;
  }
}
