import { describe, expect, it } from "vitest";
import { splitDropped } from "./fileDrop";

describe("splitDropped", () => {
  it("separates a song from photos and folders", () =>
    expect(splitDropped(["D:\\a.JPG", "D:\\Song.MP3", "D:\\Trip 2026"])).toEqual({
      photos: ["D:\\a.JPG", "D:\\Trip 2026"],
      song: "D:\\Song.MP3",
    }));
  it("has no song when only photos are dropped", () =>
    expect(splitDropped(["D:\\a.heic"])).toEqual({ photos: ["D:\\a.heic"], song: null }));
});
