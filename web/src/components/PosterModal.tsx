import { useEffect, useRef, useState } from "preact/hooks";
import { paintPoster, posterBlob, posterFileName, type PosterSpec } from "../lib/poster";

interface Props {
  spec: PosterSpec;
  onClose: () => void;
  onToast: (msg: string) => void;
}

/** Renders the poster at 3× into a PNG, previews it, then shares (iOS share sheet) or downloads it. */
export function PosterModal({ spec, onClose, onToast }: Props) {
  const [url, setUrl] = useState<string | null>(null);
  const [failed, setFailed] = useState(false);
  const blob = useRef<Blob | null>(null);

  useEffect(() => {
    let alive = true;
    let objectUrl: string | null = null;
    const canvas = document.createElement("canvas");
    // let the modal paint first, then draw (a 1080×1920 canvas takes a few frames on old phones)
    const t = window.setTimeout(() => {
      paintPoster(canvas, spec, 3);
      posterBlob(canvas)
        .then((b) => {
          if (!alive) return;
          blob.current = b;
          objectUrl = URL.createObjectURL(b);
          setUrl(objectUrl);
        })
        .catch(() => alive && setFailed(true));
    }, 30);
    return () => {
      alive = false;
      window.clearTimeout(t);
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [spec]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    const overflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    return () => {
      window.removeEventListener("keydown", onKey);
      document.body.style.overflow = overflow;
    };
  }, [onClose]);

  const save = async () => {
    const b = blob.current;
    if (!b || !url) return;
    const name = posterFileName(spec);
    const file = new File([b], name, { type: "image/png" });
    if (typeof navigator.canShare === "function" && navigator.canShare({ files: [file] })) {
      try {
        await navigator.share({ files: [file], title: "Coach W 跑步海报" });
        return;
      } catch (e) {
        if ((e as Error).name === "AbortError") return;
      }
    }
    const a = document.createElement("a");
    a.href = url;
    a.download = name;
    document.body.appendChild(a);
    a.click();
    a.remove();
    onToast("已下载；在手机上也可以长按图片保存");
  };

  return (
    <div class="modal" role="dialog" aria-modal="true" aria-label="分享海报" onClick={(e) => e.target === e.currentTarget && onClose()}>
      <div class="modal-body">
        <div class="modal-head">
          <h2>{spec.kind === "year" ? "跑步海报" : "单次跑步海报"}</h2>
          <button class="icon-btn" aria-label="关闭" onClick={onClose}>
            ×
          </button>
        </div>
        <div class="poster-preview">
          {url ? (
            <img src={url} alt="跑步分享海报" class="poster-img" data-testid="poster-img" />
          ) : failed ? (
            <p class="muted">海报生成失败，请重试</p>
          ) : (
            <div class="poster-loading">正在生成高清海报…</div>
          )}
        </div>
        <p class="muted small center">1080 × 1920 高清 PNG · 长按图片也可保存到相册</p>
        <button class="btn primary block" disabled={!url} onClick={save}>
          保存 / 分享图片
        </button>
      </div>
    </div>
  );
}
