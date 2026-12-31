// Posters render on their own (COCH-34): no "generate" button. The page asks for the gallery's
// posters as soon as the data is on screen; they are painted one at a time in idle time (one
// 1080×1920 canvas per idle slot, so the first screen and the map never wait on them) and cached
// by what they show, so a year switch or a picked run only repaints the posters that changed.

import { paintPoster, posterBlob, type PosterSpec } from "./poster";
import { runBadge, runQuote, yearQuote, type RunRole } from "./story";
import type { Dashboard, Run } from "./types";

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

/** cyrb53: a fast 53-bit string hash, so a long drawing input makes a short key. */
function hash53(str: string): string {
  let h1 = 0xdeadbeef;
  let h2 = 0x41c6ce57;
  for (let i = 0; i < str.length; i++) {
    const ch = str.charCodeAt(i);
    h1 = Math.imul(h1 ^ ch, 2654435761);
    h2 = Math.imul(h2 ^ ch, 1597334677);
  }
  h1 = Math.imul(h1 ^ (h1 >>> 16), 2246822507) ^ Math.imul(h2 ^ (h2 >>> 13), 3266489909);
  h2 = Math.imul(h2 ^ (h2 >>> 16), 2246822507) ^ Math.imul(h1 ^ (h1 >>> 13), 3266489909);
  return (4294967296 * (2097151 & h2) + (h1 >>> 0)).toString(36);
}

/**
 * Every input that reaches the poster's pixels, so a quiet refresh that only changes, say, a
 * heart rate or a route repaints it. Run posters: the whole run, the profile and the options.
 * Year posters: year, summary, profile, heatmap, monthly and every run (routes and dates).
 */
export function posterKey(spec: PosterSpec): string {
  const opts = [spec.shareUrl ?? null, spec.quote ?? null, spec.badge ?? null];
  const drawn =
    spec.kind === "run"
      ? ["run", spec.run, spec.profile, opts]
      : ["year", spec.dashboard.year, spec.dashboard.summary, spec.dashboard.profile, spec.dashboard.heatmap, spec.dashboard.monthly, spec.dashboard.runs, opts];
  const json = JSON.stringify(drawn);
  return `${spec.kind}|${json.length}|${hash53(json)}`;
}

export interface PosterCache {
  /** The PNG for `spec`, painted once; concurrent asks share the same work. */
  get(spec: PosterSpec): Promise<Blob>;
  /** An already painted PNG, without waiting. */
  peek(spec: PosterSpec): Blob | undefined;
  readonly size: number;
}

export interface CacheOptions {
  schedule?: Schedule;
  limit?: number;
}

/**
 * Holds PNG blobs only, never object URLs: whoever shows a poster makes its own URL and revokes
 * it when done (PosterGallery), so an eviction can never break an <img> still on screen.
 */
export function createPosterCache(render: Renderer, opts: CacheOptions = {}): PosterCache {
  const schedule = opts.schedule ?? scheduleIdle;
  const limit = opts.limit ?? 9;
  const pending = new Map<string, Promise<Blob>>();
  const done = new Map<string, Blob>(); // insertion order = least recently used first
  let queue: Promise<unknown> = Promise.resolve();

  const remember = (key: string, b: Blob) => {
    done.delete(key);
    done.set(key, b);
    while (done.size > limit) done.delete(done.keys().next().value as string);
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
          new Promise<Blob>((resolve, reject) => {
            schedule(() => {
              render(spec).then((blob) => {
                remember(key, blob);
                resolve(blob);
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

/** The fastest pace among all runs of at least 3 km. */
export function fastestRun(runs: Run[]): Run | null {
  let best: Run | null = null;
  for (const r of runs) {
    if (r.distance_m < 3000 || !r.avg_pace_s_per_km || r.avg_pace_s_per_km <= 0) continue;
    if (!best || r.avg_pace_s_per_km < (best.avg_pace_s_per_km ?? Infinity)) best = r;
  }
  return best;
}

function runSpec(run: Run, d: Dashboard, role: RunRole, shareUrl?: string): PosterSpec {
  return { kind: "run", run, profile: d.profile, shareUrl, quote: runQuote(run, role), badge: runBadge(run) ?? undefined };
}

/**
 * The posters shown without asking: ① the year / all-time poster, ② the picked run (or the latest
 * one), ③ the peak — the farthest run, or the fastest when the farthest is already card ②;
 * no ③ when card ② is also the fastest.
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
    // the truly fastest run, or no third card: a slower run is never called the fastest
    const fast = fastestRun(d.runs);
    if (fast && fast.id !== current?.id) cards.push({ id: "peak", title: "最快的一次", spec: runSpec(fast, d, "fastest", shareUrl) });
  }
  return cards;
}
