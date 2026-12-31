// Routes in Web Mercator, drawn on our own dark canvas: no map tiles, no API key, nothing that can
// load slowly or break in mainland China. With no base map there is no WGS-84 → GCJ-02 question.

import { decodePolyline } from "./polyline";
import type { Run } from "./types";

export type XY = [x: number, y: number];

export interface Box {
  minX: number;
  minY: number;
  maxX: number;
  maxY: number;
}

export interface Route {
  run: Run;
  points: XY[]; // Mercator, 0..1 on both axes
  box: Box;
  center: [lat: number, lng: number];
}

export interface Area {
  routes: Route[];
  box: Box;
}

export function mercator(lat: number, lng: number): XY {
  const clamped = Math.max(-85, Math.min(85, lat));
  const s = Math.sin((clamped * Math.PI) / 180);
  return [(lng + 180) / 360, 0.5 - Math.log((1 + s) / (1 - s)) / (4 * Math.PI)];
}

export function boxOf(points: XY[]): Box {
  let minX = Infinity;
  let minY = Infinity;
  let maxX = -Infinity;
  let maxY = -Infinity;
  for (const [x, y] of points) {
    if (x < minX) minX = x;
    if (y < minY) minY = y;
    if (x > maxX) maxX = x;
    if (y > maxY) maxY = y;
  }
  return { minX, minY, maxX, maxY };
}

export function union(boxes: Box[]): Box {
  return {
    minX: Math.min(...boxes.map((b) => b.minX)),
    minY: Math.min(...boxes.map((b) => b.minY)),
    maxX: Math.max(...boxes.map((b) => b.maxX)),
    maxY: Math.max(...boxes.map((b) => b.maxY)),
  };
}

/** Outdoor runs that still have a route after the server's privacy trim. */
export function routesOf(runs: Run[]): Route[] {
  const out: Route[] = [];
  for (const run of runs) {
    if (run.is_indoor) continue;
    const ll = decodePolyline(run.summary_polyline);
    if (ll.length < 2) continue;
    const points = ll.map(([lat, lng]) => mercator(lat, lng));
    const lat = ll.reduce((a, p) => a + p[0], 0) / ll.length;
    const lng = ll.reduce((a, p) => a + p[1], 0) / ll.length;
    out.push({ run, points, box: boxOf(points), center: [lat, lng] });
  }
  return out;
}

function km(a: [number, number], b: [number, number]): number {
  const rad = Math.PI / 180;
  const dLat = (b[0] - a[0]) * rad;
  const dLng = (b[1] - a[1]) * rad;
  const h =
    Math.sin(dLat / 2) ** 2 + Math.cos(a[0] * rad) * Math.cos(b[0] * rad) * Math.sin(dLng / 2) ** 2;
  return 12742 * Math.asin(Math.min(1, Math.sqrt(h)));
}

/**
 * Group routes by place (centres within `radiusKm` of a group's first route), biggest first,
 * so a trip abroad does not shrink the home city to a dot.
 */
export function areasOf(routes: Route[], radiusKm = 40): Area[] {
  const groups: { anchor: [number, number]; routes: Route[] }[] = [];
  for (const r of routes) {
    const g = groups.find((x) => km(x.anchor, r.center) <= radiusKm);
    if (g) g.routes.push(r);
    else groups.push({ anchor: r.center, routes: [r] });
  }
  return groups
    .map((g) => ({ routes: g.routes, box: union(g.routes.map((r) => r.box)) }))
    .sort((a, b) => b.routes.length - a.routes.length);
}

export interface View {
  scale: number; // pixels per Mercator unit
  tx: number;
  ty: number;
}

/** A view that fits `box` into w×h pixels with `pad` pixels of margin, centred. */
export function fit(box: Box, w: number, h: number, pad: number): View {
  const bw = Math.max(box.maxX - box.minX, 1e-7);
  const bh = Math.max(box.maxY - box.minY, 1e-7);
  // never zoom in further than ~ a 300 m wide area across the view
  const minSpan = 300 / 40075000;
  const span = Math.max(bw / Math.max(w - 2 * pad, 1), bh / Math.max(h - 2 * pad, 1), minSpan / w);
  const scale = 1 / span;
  const cx = (box.minX + box.maxX) / 2;
  const cy = (box.minY + box.maxY) / 2;
  return { scale, tx: w / 2 - cx * scale, ty: h / 2 - cy * scale };
}

export function toScreen(p: XY, v: View): XY {
  return [p[0] * v.scale + v.tx, p[1] * v.scale + v.ty];
}

/** Zoom by `factor` keeping screen point (sx, sy) fixed. */
export function zoomAt(v: View, factor: number, sx: number, sy: number): View {
  const scale = v.scale * factor;
  return { scale, tx: sx - (sx - v.tx) * factor, ty: sy - (sy - v.ty) * factor };
}

function segmentDistance(p: XY, a: XY, b: XY): number {
  const dx = b[0] - a[0];
  const dy = b[1] - a[1];
  const len = dx * dx + dy * dy;
  const t = len ? Math.max(0, Math.min(1, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / len)) : 0;
  return Math.hypot(p[0] - (a[0] + t * dx), p[1] - (a[1] + t * dy));
}

/** The route nearest to screen point `p` within `maxPx`, or null. */
export function hitTest(routes: Route[], v: View, p: XY, maxPx = 16): Route | null {
  let best: Route | null = null;
  let bestD = maxPx;
  for (const r of routes) {
    let prev = toScreen(r.points[0], v);
    for (let i = 1; i < r.points.length; i++) {
      const cur = toScreen(r.points[i], v);
      const d = segmentDistance(p, prev, cur);
      if (d < bestD) {
        bestD = d;
        best = r;
      }
      prev = cur;
    }
  }
  return best;
}
