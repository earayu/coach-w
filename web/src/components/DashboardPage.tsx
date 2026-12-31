import { useCallback, useEffect, useMemo, useRef, useState } from "preact/hooks";
import { DashboardError, type ApiError } from "../lib/api";
import { galleryCards, posterCache, scheduleIdle } from "../lib/autoPoster";
import type { DashCache } from "../lib/dashCache";
import { routesOf } from "../lib/geo";
import { posterFileName } from "../lib/poster";
import { sharePng } from "../lib/share";
import { distanceHeadline, highlights, runBadge, subline } from "../lib/story";
import type { Dashboard, Run, Year } from "../lib/types";
import { GrowthCard } from "./DownloadPage";
import { Heatmap } from "./Heatmap";
import { Kpis, MonthlyBars } from "./Kpis";
import { PosterGallery } from "./PosterGallery";
import { PosterGrid } from "./PosterGrid";
import { RouteMap } from "./RouteMap";
import { RunDetail } from "./RunDetail";
import { RunList } from "./RunList";
import { Notice, Skeleton } from "./States";

interface Props {
  mode: "public" | "app";
  initialYear: Year;
  load: (year: Year, signal: AbortSignal) => Promise<Dashboard>;
  shareUrl?: string;
  /** Per-year local copies shown at once and refreshed in the background (lib/dashCache.ts). */
  cache?: DashCache;
  /** A dashboard the app injected for `initialYear` ("all"), shown before any request returns. */
  boot?: Dashboard | null;
  /** Bumped by the app page whenever the credentials change (e.g. a refreshed access token).
   * A page stuck on "unauthorized" retries once; a healthy page ignores it. */
  authTick?: number;
}

export function DashboardPage({ mode, initialYear, load, shareUrl, cache, boot, authTick = 0 }: Props) {
  const [year, setYear] = useState<Year>(initialYear);
  // first paint: the app's injected data, else the local copy, else the skeleton
  const [first] = useState(() => {
    if (boot && initialYear === "all") return { data: boot, raw: cache ? cache.write("all", boot) : JSON.stringify(boot) };
    const hit = cache?.read(initialYear);
    return hit ? { data: hit.data, raw: hit.raw } : null;
  });
  const [data, setData] = useState<Dashboard | null>(first?.data ?? null);
  const [error, setError] = useState<ApiError | null>(null);
  const [loading, setLoading] = useState(!first);
  const firstLoad = useRef(true);
  const prefetched = useRef(false);
  const [attempt, setAttempt] = useState(0);
  // the newest credential generation, and the one whose request last answered 401
  const latestTick = useRef(authTick);
  latestTick.current = authTick;
  const unauthorizedTick = useRef<number | null>(null);
  const [selected, setSelected] = useState<string | null>(null);
  const [active, setActive] = useState(0);
  const [toast, setToast] = useState<string | null>(null);
  const mapRef = useRef<HTMLElement>(null);
  const galleryRef = useRef<HTMLDivElement>(null);

  // years whose cache the foreground fetch owns: a background prefetch never writes them
  const foreground = useRef(new Set<Year>());
  const prefetching = useRef(new Map<Year, AbortController>());
  // a local copy read during the click, so a cached year switches in the same frame
  const preread = useRef<{ year: Year; raw: string } | null>(null);

  // A year switch drops the picked run: it belongs to the data on screen.
  const changeYear = useCallback(
    (y: Year) => {
      setSelected(null);
      setActive(0);
      const hit = cache?.read(y);
      preread.current = hit ? { year: y, raw: hit.raw } : null;
      if (hit) setData(hit.data);
      setYear(y);
    },
    [cache],
  );

  // stale-while-revalidate: show the local copy of this year at once, fetch quietly, and only
  // re-render when the fresh answer differs
  useEffect(() => {
    const ctrl = new AbortController();
    // this year is the foreground's now: stop its background prefetch, which must not write over us
    foreground.current.add(year);
    prefetching.current.get(year)?.abort();
    let shownRaw: string | null = null;
    if (firstLoad.current && first) {
      shownRaw = first.raw;
    } else if (preread.current?.year === year) {
      shownRaw = preread.current.raw;
    } else {
      const hit = cache?.read(year);
      if (hit) {
        setData(hit.data);
        shownRaw = hit.raw;
      }
    }
    firstLoad.current = false;
    preread.current = null;
    setLoading(!shownRaw);
    setError(null);
    const reqTick = latestTick.current;
    load(year, ctrl.signal)
      .then((d) => {
        const raw = cache ? cache.write(year, d) : JSON.stringify(d);
        if (raw !== shownRaw) {
          setData(d);
          setSelected((id) => (id && d.runs.some((r) => r.id === id) ? id : null));
        }
        setError(null);
        // a year with no runs (an old link): fall back to all years
        if (year !== "all" && d.summary.run_count === 0 && d.years.length) changeYear("all");
        else if (cache && !prefetched.current) {
          prefetched.current = true;
          prefetchYears((["all", ...d.years] as Year[]).filter((y) => y !== year && !cache.has(y)));
        }
      })
      .catch((e: unknown) => {
        if ((e as Error).name === "AbortError") return;
        const kind = e instanceof DashboardError ? e.kind : "server";
        if (kind === "unauthorized") {
          // sent with credentials the app has replaced since: ask again with the new ones
          if (latestTick.current > reqTick) {
            setAttempt((n) => n + 1);
            return;
          }
          unauthorizedTick.current = reqTick;
        }
        // offline or a server hiccup: keep showing the local copy, quietly
        if (shownRaw && (kind === "network" || kind === "server")) return;
        if (kind !== "network" && kind !== "server") cache?.remove(year);
        setError(kind);
      })
      .finally(() => {
        if (!ctrl.signal.aborted) setLoading(false);
      });
    return () => ctrl.abort();
    // `load` is a fresh closure on every render of the parent; the page is keyed by who it loads
  }, [year, attempt]);

  // a 401 from an expired token, healed by a fresh one from the app: if the fresh one arrived while
  // that request was in flight, retry at once; otherwise retry when it arrives. A page that never
  // got a 401 ignores new tokens (no remount, no refetch).
  useEffect(() => {
    const failed = unauthorizedTick.current;
    if (failed === null || authTick <= failed) return;
    unauthorizedTick.current = null;
    setAttempt((n) => n + 1);
  }, [authTick]);

  // after the first fresh answer, fill the other years in idle time so the first switch is instant too
  // (a year the foreground took over is skipped, and its in-flight answer is dropped, not written)
  const unmounted = useRef(false);
  useEffect(
    () => () => {
      unmounted.current = true;
      prefetching.current.forEach((c) => c.abort());
    },
    [],
  );
  const prefetchYears = (years: Year[]) => {
    if (!cache || !years.length) return;
    const taken = (y: Year) => unmounted.current || foreground.current.has(y);
    const next = (i: number): void => {
      if (i >= years.length || unmounted.current) return;
      const y = years[i];
      if (taken(y)) return next(i + 1);
      scheduleIdle(() => {
        if (taken(y)) return next(i + 1);
        const ctrl = new AbortController();
        prefetching.current.set(y, ctrl);
        load(y, ctrl.signal)
          .then((d) => {
            // re-check: the foreground may have taken this year while the request was in flight
            if (!ctrl.signal.aborted && !taken(y)) cache.write(y, d);
          })
          .catch(() => undefined)
          .finally(() => {
            prefetching.current.delete(y);
            next(i + 1);
          });
      });
    };
    next(0);
  };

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
  // the posters are painted on their own in idle time; only the ones whose content changed repaint
  const cards = useMemo(() => (data ? galleryCards(data, selectedRun, shareUrl) : []), [data, selectedRun, shareUrl]);
  const story = useMemo(
    () => (data ? { headline: distanceHeadline(data.summary.total_distance_km, data.year), subline: subline(data), highlights: highlights(data) } : null),
    [data],
  );

  // picking a run makes its poster the one in view
  const pick = useCallback((id: string | null) => {
    setSelected(id);
    if (id) setActive(1);
  }, []);

  const focusRun = useCallback(
    (run: Run) => {
      pick(run.id);
      mapRef.current?.scrollIntoView({ behavior: "smooth", block: "start" });
    },
    [pick],
  );

  const posterOf = useCallback(
    (run: Run) => {
      pick(run.id);
      galleryRef.current?.scrollIntoView({ behavior: "smooth", block: "start" });
    },
    [pick],
  );

  const shareRun = useCallback(async () => {
    const card = cards.find((c) => c.id === "run");
    if (!card) return;
    try {
      const blob = await posterCache().get(card.spec);
      if ((await sharePng(blob, posterFileName(card.spec))) === "download") setToast("海报已保存；在手机上也可以长按图片存到相册");
    } catch {
      setToast("这次没能保存，长按海报图片也可以存到相册");
    }
  }, [cards]);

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
  // switched to a year that is still on its way: keep the chips, but never show (or let anyone
  // share) the previous year's story, numbers and posters under the new year's label
  const pendingYear = String(data.year) !== String(year);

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

      {story && !empty && !error && !pendingYear && (
        <section class="story" aria-label="跑步故事">
          <p class="story-headline">{story.headline}</p>
          <p class="story-sub muted">{story.subline}</p>
          {story.highlights.length > 0 && (
            <ul class="badges">
              {story.highlights.map((h) => (
                <li class={`badge ${h.kind}`} key={h.kind}>
                  {h.text}
                </li>
              ))}
            </ul>
          )}
        </section>
      )}

      {error ? (
        // the chosen year failed: never leave another year's numbers under its label
        <Notice kind={error} onRetry={retry} />
      ) : pendingYear ? (
        <YearPending />
      ) : empty ? (
        <Notice kind="empty" />
      ) : (
        <>
          <Kpis summary={data.summary} />

          <div ref={galleryRef} class="gallery-anchor">
            <PosterGallery cards={cards} active={Math.min(active, Math.max(cards.length - 1, 0))} onActive={setActive} onToast={setToast} />
          </div>

          <section class="card map-card" ref={mapRef}>
            <div class="card-head">
              <h2>轨迹地图</h2>
              <span class="muted small">{routes.length} 条室外路线 · 起终点已隐私裁剪</span>
            </div>
            <RouteMap routes={routes} selected={selected} onSelect={pick} />
            {selectedRun && <RunDetail run={selectedRun} badge={runBadge(selectedRun)} onClose={() => pick(null)} onShare={shareRun} />}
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
                <span class="muted small">点一下，换成这次的海报</span>
              </div>
              <PosterGrid routes={routes} onPick={posterOf} />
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

      {/* public pages only, below everything: never on the in-app page (/app/dashboard) */}
      {mode === "public" && <GrowthCard />}

      <footer class="foot muted small">
        <span>Coach W · 实时语音跑步教练</span>
        <span>路线灵感来自 running_page（MIT）</span>
      </footer>

      {toast && (
        <div class="toast" role="status">
          {toast}
        </div>
      )}
    </main>
  );
}

/** The content skeleton under the year chips while the chosen year loads. */
function YearPending() {
  return (
    <div class="year-pending" aria-busy="true" aria-label="加载中" data-testid="year-pending">
      <div class="sk sk-hero" />
      <div class="sk-grid">
        {Array.from({ length: 6 }, (_, i) => (
          <div class="sk sk-card" key={i} />
        ))}
      </div>
      <div class="sk sk-map" />
    </div>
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
