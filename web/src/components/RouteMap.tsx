import { useCallback, useEffect, useMemo, useRef, useState } from "preact/hooks";
import { COLORS, drawGrid, drawRoutes } from "../lib/draw";
import { areasOf, fit, hitTest, zoomAt, type Route, type View, type XY } from "../lib/geo";

interface Props {
  routes: Route[];
  selected: string | null;
  onSelect: (id: string | null) => void;
}

const PAD = 28;

/**
 * All routes on a self-drawn dark canvas. One finger: horizontal pan (vertical drags scroll the
 * page); two fingers: pinch zoom and pan; mouse: drag and wheel. Tap a route to pick it.
 */
export function RouteMap({ routes, selected, onSelect }: Props) {
  const wrap = useRef<HTMLDivElement>(null);
  const canvas = useRef<HTMLCanvasElement>(null);
  const view = useRef<View>({ scale: 1, tx: 0, ty: 0 });
  const size = useRef({ w: 0, h: 0 });
  const frame = useRef(0);
  const areas = useMemo(() => areasOf(routes), [routes]);
  const [area, setArea] = useState(0);
  const shown = areas[area]?.routes ?? [];

  const draw = useCallback(() => {
    frame.current = 0;
    const c = canvas.current;
    if (!c) return;
    const ctx = c.getContext("2d");
    if (!ctx) return;
    const { w, h } = size.current;
    const dpr = c.width / Math.max(w, 1);
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.fillStyle = COLORS.bg;
    ctx.fillRect(0, 0, w, h);
    drawGrid(ctx, w, h, 32, view.current.tx, view.current.ty);
    drawRoutes(ctx, shown, view.current, { highlight: selected, width: 1.8, glow: 7 });
  }, [shown, selected]);

  const redraw = useCallback(() => {
    if (!frame.current) frame.current = requestAnimationFrame(draw);
  }, [draw]);

  const fitTo = useCallback(
    (target: Route[] | null) => {
      const list = target ?? shown;
      if (!list.length || !size.current.w) return;
      const box = {
        minX: Math.min(...list.map((r) => r.box.minX)),
        minY: Math.min(...list.map((r) => r.box.minY)),
        maxX: Math.max(...list.map((r) => r.box.maxX)),
        maxY: Math.max(...list.map((r) => r.box.maxY)),
      };
      view.current = fit(box, size.current.w, size.current.h, target ? PAD * 2 : PAD);
      redraw();
    },
    [shown, redraw],
  );

  // size the canvas to its box, at device pixel ratio
  useEffect(() => {
    const el = wrap.current;
    const c = canvas.current;
    if (!el || !c) return;
    const resize = () => {
      const w = el.clientWidth;
      const h = el.clientHeight;
      if (!w || !h) return;
      const first = !size.current.w;
      size.current = { w, h };
      const dpr = Math.min(window.devicePixelRatio || 1, 3);
      c.width = Math.round(w * dpr);
      c.height = Math.round(h * dpr);
      if (first) fitTo(null);
      else redraw();
    };
    resize();
    const ro = typeof ResizeObserver !== "undefined" ? new ResizeObserver(resize) : null;
    ro?.observe(el);
    window.addEventListener("resize", resize);
    return () => {
      ro?.disconnect();
      window.removeEventListener("resize", resize);
    };
  }, [fitTo, redraw]);

  useEffect(() => setArea(0), [areas]);
  // refit when the area changes (to the picked run if it is in this area)
  useEffect(() => {
    const r = selected ? shown.find((x) => x.run.id === selected) : undefined;
    fitTo(r ? [r] : null);
  }, [area, areas]);
  useEffect(() => {
    if (!selected) return redraw();
    const i = areas.findIndex((a) => a.routes.some((r) => r.run.id === selected));
    if (i >= 0 && i !== area) setArea(i);
    const r = routes.find((x) => x.run.id === selected);
    if (r) fitTo([r]);
    else redraw();
  }, [selected]);
  useEffect(() => redraw(), [redraw]);
  useEffect(() => () => cancelAnimationFrame(frame.current), []);

  // gestures
  useEffect(() => {
    const c = canvas.current;
    if (!c) return;
    const pts = new Map<number, XY>();
    let moved = 0;
    let pinch: { d: number; mid: XY } | null = null;
    const local = (e: PointerEvent | WheelEvent): XY => {
      const r = c.getBoundingClientRect();
      return [e.clientX - r.left, e.clientY - r.top];
    };
    const pair = () => {
      const [a, b] = [...pts.values()];
      return { d: Math.hypot(a[0] - b[0], a[1] - b[1]), mid: [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2] as XY };
    };
    const down = (e: PointerEvent) => {
      pts.set(e.pointerId, local(e));
      if (pts.size === 1) moved = 0;
      if (pts.size === 2) pinch = pair();
      try {
        c.setPointerCapture(e.pointerId);
      } catch {
        // synthetic events in tests have no active pointer
      }
    };
    const move = (e: PointerEvent) => {
      const prev = pts.get(e.pointerId);
      if (!prev) return;
      const p = local(e);
      pts.set(e.pointerId, p);
      if (pts.size === 1) {
        const dx = p[0] - prev[0];
        const dy = p[1] - prev[1];
        moved += Math.abs(dx) + Math.abs(dy);
        view.current = { ...view.current, tx: view.current.tx + dx, ty: view.current.ty + dy };
        redraw();
      } else if (pts.size === 2 && pinch) {
        const now = pair();
        moved += 10;
        let v = zoomAt(view.current, now.d / Math.max(pinch.d, 1), pinch.mid[0], pinch.mid[1]);
        v = { ...v, tx: v.tx + now.mid[0] - pinch.mid[0], ty: v.ty + now.mid[1] - pinch.mid[1] };
        view.current = v;
        pinch = now;
        redraw();
      }
    };
    const up = (e: PointerEvent) => {
      const p = pts.get(e.pointerId);
      pts.delete(e.pointerId);
      if (pts.size < 2) pinch = null;
      if (e.type === "pointerup" && p && pts.size === 0 && moved < 8) {
        const hit = hitTest(shownRef.current, view.current, p, e.pointerType === "mouse" ? 10 : 18);
        onSelectRef.current(hit ? hit.run.id : null);
      }
    };
    const wheel = (e: WheelEvent) => {
      e.preventDefault();
      const [x, y] = local(e);
      view.current = zoomAt(view.current, Math.exp(-e.deltaY * 0.0015), x, y);
      redraw();
    };
    c.addEventListener("pointerdown", down);
    c.addEventListener("pointermove", move);
    c.addEventListener("pointerup", up);
    c.addEventListener("pointercancel", up);
    c.addEventListener("wheel", wheel, { passive: false });
    return () => {
      c.removeEventListener("pointerdown", down);
      c.removeEventListener("pointermove", move);
      c.removeEventListener("pointerup", up);
      c.removeEventListener("pointercancel", up);
      c.removeEventListener("wheel", wheel);
    };
  }, [redraw]);

  const shownRef = useRef(shown);
  shownRef.current = shown;
  const onSelectRef = useRef(onSelect);
  onSelectRef.current = onSelect;

  const zoom = (f: number) => {
    view.current = zoomAt(view.current, f, size.current.w / 2, size.current.h / 2);
    redraw();
  };

  return (
    <div class="map">
      {areas.length > 1 && (
        <div class="chips map-areas" aria-label="区域">
          {areas.map((a, i) => (
            <button key={i} class={`chip small ${i === area ? "on" : ""}`} onClick={() => { setArea(i); onSelect(null); }}>
              区域 {i + 1} · {a.routes.length}
            </button>
          ))}
        </div>
      )}
      <div class="map-view" ref={wrap}>
        <canvas ref={canvas} class="map-canvas" aria-label="跑步轨迹地图" role="img" />
        {!routes.length && <div class="map-empty">所选范围没有室外轨迹（室内跑不画路线）</div>}
        {routes.length > 0 && (
          <div class="map-tools">
            <button class="icon-btn" aria-label="放大" onClick={() => zoom(1.5)}>+</button>
            <button class="icon-btn" aria-label="缩小" onClick={() => zoom(1 / 1.5)}>−</button>
            <button class="icon-btn" aria-label="显示全部" onClick={() => { onSelect(null); fitTo(null); }}>⤢</button>
          </div>
        )}
      </div>
    </div>
  );
}
