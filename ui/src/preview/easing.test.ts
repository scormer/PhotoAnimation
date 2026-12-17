import { describe, expect, it } from "vitest";
import { applyEase, interpolateRect } from "./WebGLPreview";

describe("shared easing & rect interpolation parity", () => {
  it("matches NLE-compatible ease curves at endpoints and midpoint", () => {
    expect(applyEase(0, "linear")).toBe(0);
    expect(applyEase(0.5, "linear")).toBe(0.5);
    expect(applyEase(1, "linear")).toBe(1);
    expect(applyEase(0.5, "ease_in")).toBeCloseTo(0.25, 5);
    expect(applyEase(0.5, "ease_out")).toBeCloseTo(0.75, 5);
    expect(applyEase(0.5, "ease_in_out")).toBeCloseTo(0.5, 5);
  });

  it("interpolates rect edges linearly so faces inside both endpoints stay inside everywhere", () => {
    const start: [number, number, number, number] = [0.0, 0.0, 1.0, 0.75];
    const end: [number, number, number, number] = [0.2, 0.1, 0.6, 0.45];
    const mid = interpolateRect(start, end, 0.5, "linear");
    expect(mid[0]).toBeCloseTo(0.1, 5);
    expect(mid[1]).toBeCloseTo(0.05, 5);
    expect(mid[2]).toBeCloseTo(0.8, 5);
    expect(mid[3]).toBeCloseTo(0.6, 5);
  });
});
