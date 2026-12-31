// Posters render on their own (COCH-34): no "generate" button. The page asks for the gallery's
// posters as soon as the data is on screen; they are painted one at a time in idle time (one
// 1080×1920 canvas per idle slot, so the first screen and the map never wait on them) and cached
// by what they show, so a year switch or a picked run only repaints the posters that changed.

import { paintPoster, posterBlob, type PosterSpec } from "./poster";
import { runBadge, runQuote, yearQuote, type RunRole } from "./story";
import type { Dashboard, Run } from "./types";

export interface Rendered {
  blob: Blob;
  url: string;
}

export type Renderer = (spec: PosterSpec) => Promise<Blob>;
export type Schedule = (task: () => void) => void;

/** Run `task` when the browser is idle (at most ~600 ms later), else on the next tick. */
export const scheduleIdle: Schedule = (task) => {
  const w = globalThis as typeof globalThis & { requestIdleCallback?: (cb: () => void, opts?: { timeout: number }) => number };
  if (typeof w.requestIdleCallback === "function") w.requestIdleCallback(task, { timeout: 600 });
  else setTimeout(task, 16);
};

export const canvasRenderer: Renderer = (spec) => {
  const canvas = document.createElement("canvas");
  try {
    paintPoster(canvas, spec, 3);
  } catch (e) {
    return Promise.reject(e);
  }
  return posterBlob(canvas);
};

/** Everything that changes a poster's pixels, so equal keys can share one PNG. */
export function posterKey(spec: PosterSpec): string {
  const tail = `${spec.shareUrl ?? ""}|${spec.quote ?? ""}|${spec.badge ?? ""}`;
  if (spec.kind === "run") {
    const p = spec.profile;
    return `run|${spec.run.id}|${spec.run.distance_m}|${spec.run.duration_s}|${p.display_name}|${p.handle ?? ""}|${tail}`;
  }
  const d = spec.dashboard;
  const s = d.summary;
  return `year|${d.year}|${s.run_count}|${s.total_distance_m}|${s.total_duration_s}|${d.runs.length}|${d.profile.display_name}|${d.profile.handle ?? ""}|${tail}`;
}

export interface PosterCache {
  /** The poster for `spec`, painted once; concurrent asks share the same work. */
  get(spec: PosterSpec): Promise<Rendered>;
  /** An already painted poster, without waiting. */
  peek(spec: PosterSpec): Rendered | undefined;
  readonly size: number;
}

export interface CacheOptions {
  schedule?: Schedule;
  limit?: number;
  objectUrl?: (b: Blob) => string;
  revoke?: (url: string) => void;
}

export function createPosterCache(render: Renderer, opts: CacheOptions = {}): PosterCache {
  const schedule = opts.schedule ?? scheduleIdle;
  const limit = opts.limit ?? 9;
  const objectUrl = opts.objectUrl ?? ((b: Blob) => URL.createObjectURL(b));
  const revoke = opts.revoke ?? ((u: string) => URL.revokeObjectURL(u));
  const pending = new Map<string, Promise<Rendered>>();
  const done = new Map<string, Rendered>(); // insertion order = least recently used first
  let queue: Promise<unknown> = Promise.resolve();

  const remember = (key: string, r: Rendered) => {
    done.delete(key);
    done.set(key, r);
    while (done.size > limit) {
      const [oldKey, old] = done.entries().next().value as [string, Rendered];
      done.delete(oldKey);
      revoke(old.url);
    }
  };

  return {
    get(spec) {
      const key = posterKey(spec);
      const hit = done.get(key);
      if (hit) {
        remember(key, hit);
        return Promise.resolve(hit);
      }
      const inFlight = pending.get(key);
      if (inFlight) return inFlight;
      // one poster at a time, each in its own idle slot
      const job = queue.then(
        () =>
          new Promise<Rendered>((resolve, reject) => {
            schedule(() => {
              render(spec).then((blob) => {
                const r = { blob, url: objectUrl(blob) };
                remember(key, r);
                resolve(r);
              }, reject);
            });
          }),
      );
      queue = job.catch(() => undefined);
      pending.set(key, job);
      job.then(
        () => pending.delete(key),
        () => pending.delete(key),
      );
      return job;
    },
    peek(spec) {
      return done.get(posterKey(spec));
    },
    get size() {
      return done.size;
    },
  };
}

let shared: PosterCache | null = null;

/** The page-wide cache (lazily created, so tests can swap it before first use). */
export function posterCache(): PosterCache {
  shared ??= createPosterCache(canvasRenderer);
  return shared;
}

export function setPosterCache(cache: PosterCache | null): void {
  shared = cache;
}

export interface GalleryCard {
  id: "year" | "run" | "peak";
  title: string;
  spec: PosterSpec;
}

/** Fastest pace among outdoor or indoor runs of at least 3 km, other than `exclude`. */
function fastestRun(runs: Run[], exclude: string | null): Run | null {
  let best: Run | null = null;
  for (const r of runs) {
    if (r.id === exclude || r.distance_m < 3000 || !r.avg_pace_s_per_km || r.avg_pace_s_per_km <= 0) continue;
    if (!best || r.avg_pace_s_per_km < (best.avg_pace_s_per_km ?? Infinity)) best = r;
  }
  return best;
}

function runSpec(run: Run, d: Dashboard, role: RunRole, shareUrl?: string): PosterSpec {
  return { kind: "run", run, profile: d.profile, shareUrl, quote: runQuote(run, role), badge: runBadge(run) ?? undefined };
}

/**
 * The posters shown without asking: ① the year / all-time poster, ② the picked run (or the latest
 * one), ③ the peak — the farthest run, or the fastest when the farthest is already card ②.
 */
export function galleryCards(d: Dashboard, selected: Run | null, shareUrl?: string): GalleryCard[] {
  if (!d.summary.run_count) return [];
  const cards: GalleryCard[] = [
    {
      id: "year",
      title: d.year === "all" ? "总计高光" : `${d.year} 年度高光`,
      spec: { kind: "year", dashboard: d, shareUrl, quote: yearQuote(d) },
    },
  ];
  const latest = d.runs.reduce<Run | null>((a, r) => (!a || r.start_local > a.start_local ? r : a), null);
  const current = selected ?? latest;
  if (current) cards.push({ id: "run", title: selected ? "选中的这一次" : "最近一次", spec: runSpec(current, d, selected ? "selected" : "latest", shareUrl) });

  const longestId = d.summary.longest_run?.id ?? null;
  const longest = d.runs.find((r) => r.id === longestId) ?? null;
  if (longest && longest.id !== current?.id) {
    cards.push({ id: "peak", title: "最远的一次", spec: runSpec(longest, d, "longest", shareUrl) });
  } else {
    const fast = fastestRun(d.runs, current?.id ?? null);
    if (fast) cards.push({ id: "peak", title: "最快的一次", spec: runSpec(fast, d, "fastest", shareUrl) });
  }
  return cards;
}
