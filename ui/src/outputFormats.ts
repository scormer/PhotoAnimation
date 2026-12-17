/** Output format presets. Mirrors OUTPUT_FORMATS in engine/beatframe/schema/project.py. */
export interface OutputFormat {
  aspect: string;
  width: number;
  height: number;
  label: string;
}

export const OUTPUT_FORMATS: OutputFormat[] = [
  { aspect: "16:9", width: 1920, height: 1080, label: "16:9 Landscape (YouTube, TV)" },
  { aspect: "9:16", width: 1080, height: 1920, label: "9:16 Vertical (Reels, TikTok, Shorts)" },
  { aspect: "1:1", width: 1080, height: 1080, label: "1:1 Square" },
  { aspect: "4:5", width: 1080, height: 1350, label: "4:5 Portrait (feed post)" },
];

export const DEFAULT_ASPECT = "16:9";

export const outputSpecFor = (aspect: string, fps: [number, number] = [60, 1]) => {
  const f = OUTPUT_FORMATS.find((x) => x.aspect === aspect) ?? OUTPUT_FORMATS[0];
  return { aspect: f.aspect, width: f.width, height: f.height, fps };
};
