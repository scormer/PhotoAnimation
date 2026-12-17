import { describe, expect, it } from "vitest";
import { moveKeys } from "./SortableGrid";

describe("moveKeys", () => {
  const k = ["a", "b", "c", "d", "e"];
  it("moves one item forward", () => expect(moveKeys(k, ["a"], 3)).toEqual(["b", "c", "a", "d", "e"]));
  it("moves one item to the end", () => expect(moveKeys(k, ["b"], 5)).toEqual(["a", "c", "d", "e", "b"]));
  it("moves one item backward", () => expect(moveKeys(k, ["d"], 1)).toEqual(["a", "d", "b", "c", "e"]));
  it("moves a non-contiguous selection, keeping relative order", () =>
    expect(moveKeys(k, ["e", "b"], 0)).toEqual(["b", "e", "a", "c", "d"]));
  it("dropping onto itself is a no-op", () => expect(moveKeys(k, ["c"], 2)).toEqual(k));
});
