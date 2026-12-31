import { useEffect, useLayoutEffect, useRef, useState } from "preact/hooks";
import { posterCache, type GalleryCard } from "../lib/autoPoster";
import { posterFileName, type PosterSpec } from "../lib/poster";
import { sharePng } from "../lib/share";

interface Props {
  cards: GalleryCard[];
  active: number;
  onActive: (i: number) => void;
  onToast: (msg: string) => void;
}

/**
 * "My running posters": the posters are already painted when you get here (lib/autoPoster.ts),
 * swipe between them, and the only button left is the one that shares the one in view.
 */
export function PosterGallery({ cards, active, onActive, onToast }: Props) {
  const strip = useRef<HTMLDivElement>(null);
  // while we scroll the strip ourselves, its scroll events must not pick the cards it passes by
  const steering = useRef<{ target: number; until: number } | null>(null);
  const [sharing, setSharing] = useState(false);
  const current = cards[Math.min(active, cards.length - 1)];

  // keep the active card in view when it changes from outside (a run picked on the map / list)
  useEffect(() => {
    const el = strip.current;
    const card = el?.children[active] as HTMLElement | undefined;
    if (!el || !card || el.scrollWidth <= el.clientWidth) return;
    const centred = card.offsetLeft - el.offsetLeft - (el.clientWidth - card.offsetWidth) / 2;
    const target = Math.min(Math.max(centred, 0), el.scrollWidth - el.clientWidth);
    if (Math.abs(el.scrollLeft - target) <= 4) return; // already there: no scroll event will come
    steering.current = { target, until: Date.now() + 900 };
    el.scrollTo?.({ left: target, behavior: "smooth" });
  }, [active, cards.length]);

  const onScroll = () => {
    const el = strip.current;
    if (!el || el.scrollWidth <= el.clientWidth) return;
    const steer = steering.current;
    if (steer && Date.now() <= steer.until) {
      if (Math.abs(el.scrollLeft - steer.target) <= 4) steering.current = null;
      return;
    }
    steering.current = null;
    const mid = el.scrollLeft + el.clientWidth / 2;
    let best = 0;
    let bestD = Infinity;
    [...el.children].forEach((c, i) => {
      const card = c as HTMLElement;
      const d = Math.abs(card.offsetLeft - el.offsetLeft + card.offsetWidth / 2 - mid);
      if (d < bestD) {
        bestD = d;
        best = i;
      }
    });
    if (best !== active) onActive(best);
  };

  const share = async () => {
    if (!current || sharing) return;
    setSharing(true);
    try {
      const blob = await posterCache().get(current.spec);
      const result = await sharePng(blob, posterFileName(current.spec));
      if (result === "download") onToast("海报已保存；在手机上也可以长按图片存到相册");
    } catch {
      onToast("这次没能保存，长按海报图片也可以存到相册");
    } finally {
      setSharing(false);
    }
  };

  if (!current) return null;
  return (
    <section class="card gallery-card" aria-label="我的跑步海报">
      <div class="card-head">
        <h2>我的跑步海报</h2>
        <span class="muted small">
          已为你生成<span class="swipe-hint"> · 左右滑动</span>
        </span>
      </div>
      <div class="gallery" ref={strip} onScroll={onScroll}>
        {cards.map((c, i) => (
          <PosterCard key={c.id} card={c} on={i === active} onPick={() => onActive(i)} />
        ))}
      </div>
      {cards.length > 1 && (
        <div class="dots" role="tablist" aria-label="切换海报">
          {cards.map((c, i) => (
            <button
              key={c.id}
              role="tab"
              class={`dot ${i === active ? "on" : ""}`}
              aria-selected={i === active}
              aria-label={c.title}
              onClick={() => onActive(i)}
            />
          ))}
        </div>
      )}
      <button class="btn primary block share-btn" onClick={share} disabled={sharing}>
        一键分享 / 保存海报
      </button>
      <p class="muted small center gallery-hint">1080 × 1920 高清 · 长按海报也能存到相册</p>
    </section>
  );
}

function PosterCard({ card, on, onPick }: { card: GalleryCard; on: boolean; onPick: () => void }) {
  const { url, failed } = usePosterUrl(card.spec);
  const runId = card.spec.kind === "run" ? card.spec.run.id : undefined;
  return (
    <figure class={`gallery-item ${on ? "on" : ""}`} data-testid="auto-poster" data-kind={card.id} data-run-id={runId} onClick={onPick}>
      <div class="gallery-frame">
        {url ? (
          <img src={url} alt={`${card.title}海报`} class="gallery-img" data-testid="poster-img" />
        ) : (
          <div class={`gallery-wait ${failed ? "" : "sk"}`}>{failed ? "海报暂时没画出来，稍后再看看" : ""}</div>
        )}
      </div>
      <figcaption>{card.title}</figcaption>
    </figure>
  );
}

/**
 * An object URL for the PNG of `spec`: instantly when it is cached, else once its idle-time paint
 * finishes. The cache only holds blobs; this card makes its own URL and revokes it when the poster
 * changes or the card unmounts, so the URL lives exactly as long as the <img> that shows it.
 */
function usePosterUrl(spec: PosterSpec): { url: string | null; failed: boolean } {
  const cache = posterCache();
  const [state, setState] = useState(() => ({ spec, blob: cache.peek(spec) ?? null, failed: false }));
  useEffect(() => {
    let alive = true;
    const hit = cache.peek(spec);
    setState({ spec, blob: hit ?? null, failed: false });
    if (!hit) {
      cache.get(spec).then(
        (blob) => alive && setState({ spec, blob, failed: false }),
        () => alive && setState({ spec, blob: null, failed: true }),
      );
    }
    return () => {
      alive = false;
    };
  }, [spec]);
  // a new spec this render: the cached one or the placeholder, never the previous poster
  const current = state.spec === spec;
  const blob = current ? state.blob : (cache.peek(spec) ?? null);

  const [link, setLink] = useState<{ blob: Blob; url: string } | null>(null);
  useLayoutEffect(() => {
    if (!blob) {
      setLink(null);
      return;
    }
    const url = URL.createObjectURL(blob);
    setLink({ blob, url });
    return () => URL.revokeObjectURL(url);
  }, [blob]);
  return { url: blob && link?.blob === blob ? link.url : null, failed: current && state.failed };
}
