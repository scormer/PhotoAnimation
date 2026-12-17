import { describe, expect, it } from "vitest";
import { centerOn, clampView, fmtRuler, follow, fullView, MIN_SPAN_S, panBy, rulerStep, zoomAt, zoomOf } from "./viewport";

const T = 120;

describe("timeline viewport", () => {
  it("zooms around the anchor, keeping the time under the cursor fixed", () => {
    const v = zoomAt(fullView(T), T, 4, 0.25); // anchor at t = 30 s
    expect(zoomOf(v, T)).toBeCloseTo(4);
    expect(v.start + 0.25 * v.span).toBeCloseTo(30);
  });

  it("never zooms out past the whole timeline or in past the minimum span", () => {
    expect(zoomAt(fullView(T), T, 0.2)).toEqual({ start: 0, span: T });
    expect(zoomAt(fullView(T), T, 1e6).span).toBe(MIN_SPAN_S);
  });

  it("clamps panning to the timeline edges", () => {
    const v = zoomAt(fullView(T), T, 4, 0);
    expect(panBy(v, T, -50).start).toBe(0);
    expect(panBy(v, T, 1000).start).toBeCloseTo(T - v.span);
    expect(centerOn(v, T, 60).start).toBeCloseTo(60 - v.span / 2);
  });

  it("pages to follow the playhead only when it leaves the window", () => {
    const v = clampView({ start: 0, span: 20 }, T);
    expect(follow(v, T, 10)).toBe(v);
    expect(follow(v, T, 50).start).toBeGreaterThan(40);
  });

  it("picks readable ruler steps and labels", () => {
    expect(rulerStep(fullView(T), 1200)).toBe(10);
    expect(rulerStep({ start: 0, span: 2 }, 1200)).toBe(0.25);
    expect(fmtRuler(75, 5)).toBe("1:15");
    expect(fmtRuler(1.5, 0.5)).toBe("0:01.5");
  });
});
