// Canvas drawing shared by the map, the route thumbnails and the posters. Everything is drawn
// from decoded polylines and numbers, never from an image, so canvases are never tainted and
// toBlob() always works.

import { fit, toScreen, type Box, type Route, type View } from "./geo";

export const COLORS = {
  bg: "#07090d",
  bg2: "#0d1219",
  panel: "#111821",
  grid: "rgba(120, 160, 190, 0.07)",
  text: "#f3f7fa",
  muted: "#8a97a6",
  faint: "#56616e",
  lime: "#c6ff3d",
  mint: "#3dffa8",
  cyan: "#3df5ff",
  orange: "#ff8a3d",
};

export type Ctx = CanvasRenderingContext2D;

export function roundRectPath(ctx: Ctx, x: number, y: number, w: number, h: number, r: number): void {
  const rr = Math.min(r, w / 2, h / 2);
  ctx.beginPath();
  ctx.moveTo(x + rr, y);
  ctx.arcTo(x + w, y, x + w, y + h, rr);
  ctx.arcTo(x + w, y + h, x, y + h, rr);
  ctx.arcTo(x, y + h, x, y, rr);
  ctx.arcTo(x, y, x + w, y, rr);
  ctx.closePath();
}

export function drawGrid(ctx: Ctx, w: number, h: number, step: number, x0 = 0, y0 = 0): void {
  ctx.save();
  ctx.strokeStyle = COLORS.grid;
  ctx.lineWidth = 1;
  ctx.beginPath();
  for (let x = ((x0 % step) + step) % step; x <= w; x += step) {
    ctx.moveTo(Math.round(x) + 0.5, 0);
    ctx.lineTo(Math.round(x) + 0.5, h);
  }
  for (let y = ((y0 % step) + step) % step; y <= h; y += step) {
    ctx.moveTo(0, Math.round(y) + 0.5);
    ctx.lineTo(w, Math.round(y) + 0.5);
  }
  ctx.stroke();
  ctx.restore();
}

function tracePath(ctx: Ctx, r: Route, v: View): void {
  ctx.beginPath();
  r.points.forEach((p, i) => {
    const [x, y] = toScreen(p, v);
    if (i === 0) ctx.moveTo(x, y);
    else ctx.lineTo(x, y);
  });
}

export interface RouteStyle {
  color?: string;
  width?: number;
  glow?: number; // extra width of the soft halo
  alpha?: number;
  highlight?: string | null; // run id drawn on top in `highlightColor`
  highlightColor?: string;
}

/** Neon routes: a soft wide halo, then a bright core, added up ("lighter") where they overlap. */
export function drawRoutes(ctx: Ctx, routes: Route[], v: View, style: RouteStyle = {}): void {
  const { color = COLORS.lime, width = 1.6, glow = 6, alpha = 0.85, highlight = null } = style;
  const hiColor = style.highlightColor ?? COLORS.orange;
  ctx.save();
  ctx.lineCap = "round";
  ctx.lineJoin = "round";
  ctx.globalCompositeOperation = "lighter";
  const dim = highlight ? 0.35 : 1;
  for (const r of routes) {
    if (r.run.id === highlight) continue;
    tracePath(ctx, r, v);
    ctx.strokeStyle = color;
    ctx.globalAlpha = 0.08 * dim;
    ctx.lineWidth = width + glow;
    ctx.stroke();
    ctx.globalAlpha = alpha * dim;
    ctx.lineWidth = width;
    ctx.stroke();
  }
  const hi = highlight ? routes.find((r) => r.run.id === highlight) : undefined;
  if (hi) {
    ctx.globalCompositeOperation = "source-over";
    tracePath(ctx, hi, v);
    ctx.strokeStyle = hiColor;
    ctx.globalAlpha = 0.25;
    ctx.lineWidth = width * 2 + glow * 1.6;
    ctx.stroke();
    ctx.globalAlpha = 1;
    ctx.lineWidth = width * 2;
    ctx.stroke();
    drawEnds(ctx, hi, v, width * 2.2);
  }
  ctx.restore();
}

/** Small start / finish dots on a single route (start and finish are already privacy-trimmed). */
export function drawEnds(ctx: Ctx, r: Route, v: View, radius: number): void {
  const [sx, sy] = toScreen(r.points[0], v);
  const [ex, ey] = toScreen(r.points[r.points.length - 1], v);
  ctx.save();
  ctx.globalCompositeOperation = "source-over";
  ctx.globalAlpha = 1;
  ctx.fillStyle = COLORS.mint;
  ctx.beginPath();
  ctx.arc(sx, sy, radius, 0, Math.PI * 2);
  ctx.fill();
  ctx.fillStyle = COLORS.orange;
  ctx.beginPath();
  ctx.arc(ex, ey, radius, 0, Math.PI * 2);
  ctx.fill();
  ctx.restore();
}

/** Draw `routes` fitted into the rectangle (x, y, w, h). */
export function drawRoutesInRect(
  ctx: Ctx,
  routes: Route[],
  box: Box,
  rect: { x: number; y: number; w: number; h: number; pad: number },
  style: RouteStyle = {},
): void {
  const v = fit(box, rect.w, rect.h, rect.pad);
  ctx.save();
  ctx.beginPath();
  ctx.rect(rect.x, rect.y, rect.w, rect.h);
  ctx.clip();
  drawRoutes(ctx, routes, { scale: v.scale, tx: v.tx + rect.x, ty: v.ty + rect.y }, style);
  ctx.restore();
}

/** SVG path data of one route normalised into a w×h box (thumbnails). */
export function routeSvgPath(r: Route, w: number, h: number, pad: number): string {
  const v = fit(r.box, w, h, pad);
  return r.points
    .map((p, i) => {
      const [x, y] = toScreen(p, v);
      return `${i ? "L" : "M"}${x.toFixed(1)} ${y.toFixed(1)}`;
    })
    .join("");
}
