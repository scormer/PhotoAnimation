/** Zoomable time viewport shared by every timeline row (times are timeline seconds, 0..total). */
export interface View {
  /** Left edge of the visible window, seconds. */
  start: number;
  /** Visible duration, seconds (total / zoom). */
  span: number;
}

/** Shortest visible window: ~2 s across the strip is plenty to place a cut on a single frame. */
export const MIN_SPAN_S = 2;
/** Each +/- click (and each wheel notch) zooms by this factor. */
export const ZOOM_STEP = 1.5;

export const fullView = (total: number): View => ({ start: 0, span: Math.max(0.1, total) });

export function clampView(v: View, total: number): View {
  const tot = Math.max(0.1, total);
  const span = Math.min(tot, Math.max(Math.min(MIN_SPAN_S, tot), v.span));
  const start = Math.min(Math.max(0, v.start), tot - span);
  return { start, span };
}

export const zoomOf = (v: View, total: number) => Math.max(0.1, total) / v.span;

/** Zoom by `factor` (>1 = in) keeping the time under `anchorFrac` (0..1 across the strip) fixed. */
export function zoomAt(v: View, total: number, factor: number, anchorFrac = 0.5): View {
  const a = Math.min(1, Math.max(0, anchorFrac));
  const anchorT = v.start + a * v.span;
  const span = v.span / factor;
  return clampView({ start: anchorT - a * span, span }, total);
}

export const panBy = (v: View, total: number, deltaS: number): View =>
  clampView({ start: v.start + deltaS, span: v.span }, total);

/** Centre the window on `t` (used by the scrollbar track click and playhead follow). */
export const centerOn = (v: View, total: number, t: number): View =>
  clampView({ start: t - v.span / 2, span: v.span }, total);

/** Keep `t` visible: page the window forward/back when it leaves (with a small margin). */
export function follow(v: View, total: number, t: number): View {
  const margin = v.span * 0.05;
  if (t < v.start || t > v.start + v.span - margin) {
    return clampView({ start: t - margin, span: v.span }, total);
  }
  return v;
}

export const tToFrac = (v: View, t: number) => (t - v.start) / v.span;
export const fracToT = (v: View, frac: number) => v.start + frac * v.span;

/** "Nice" ruler step (seconds) so labels sit roughly `targetPx` apart. */
export function rulerStep(v: View, widthPx: number, targetPx = 90): number {
  const raw = (v.span / Math.max(1, widthPx)) * targetPx;
  const steps = [0.1, 0.25, 0.5, 1, 2, 5, 10, 15, 30, 60, 120, 300];
  return steps.find((s) => s >= raw) ?? 600;
}

export function fmtRuler(t: number, step: number): string {
  const m = Math.floor(t / 60);
  const s = t - m * 60;
  const dec = step < 1 ? (step < 0.5 ? 2 : 1) : 0;
  return `${m}:${s.toFixed(dec).padStart(dec ? 3 + dec : 2, "0")}`;
}
