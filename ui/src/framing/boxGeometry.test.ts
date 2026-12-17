import { describe, expect, it } from "vitest";
import { acceptResize, fitStage } from "./boxGeometry";

describe("acceptResize", () => {
  // 9:16 photo in a 16:9 project: the start box spans the full photo width.
  const [W, H] = fitStage(1080, 1920, 600, 600);
  const full = { x: 0, y: 100, width: W, height: (W * 9) / 16 };

  it("lets a full-width box shrink from a corner", () => {
    const shrunk = { x: 40, y: 100 + 22.5, width: W - 40, height: ((W - 40) * 9) / 16 };
    expect(acceptResize(full, shrunk, W, H)).toBe(shrunk);
  });

  it("rejects boxes that leave the photo or get too small", () => {
    expect(acceptResize(full, { ...full, x: -5 }, W, H)).toBe(full);
    expect(acceptResize(full, { ...full, width: W + 5 }, W, H)).toBe(full);
    expect(acceptResize(full, { x: 0, y: 0, width: 10, height: 6 }, W, H)).toBe(full);
  });
});
