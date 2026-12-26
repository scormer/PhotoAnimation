export type PaceMode = "auto" | "relaxed" | "balanced" | "energetic";
export type MovementStyle = "subtle" | "normal" | "dramatic";
export type TransitionStyle = "smooth" | "punchy" | "mixed" | "cuts_only";
export type EaseType = "linear" | "ease_in" | "ease_out" | "ease_in_out";
export type TransitionType =
  | "cut"
  | "dissolve"
  | "dip_black"
  | "dip_white"
  | "flash"
  | "wipe_left"
  | "wipe_right"
  | "push_left"
  | "push_right"
  | "zoom_through"
  | "iris";
export type ExportClass = "compatible" | "bake_only";

export interface OutputSpec {
  aspect: string;
  width: number;
  height: number;
  fps: [number, number];
  colorspace: string;
}

export interface StyleConfig {
  pace: PaceMode;
  movement: MovementStyle;
  transitions: TransitionStyle;
  seed: number;
  licence_profile: "permissive" | "personal";
  sync_offset_ms: number;
}

export interface MusicSection {
  start: number;
  end: number;
  label: string;
  I: number;
  cluster_id: number;
}

export interface BeatPoint {
  t: number;
  frame: number;
  conf: number;
  pos: number;
  s: number;
  impact: number;
  tier: "calm" | "medium" | "high";
  is_offbeat: boolean;
  is_accent: boolean;
}

export interface MusicMap {
  duration_s: number;
  trim_in_s: number;
  trim_out_s: number;
  fade_out_s: number;
  tempo_bpm: number;
  meter: number;
  lufs: number;
  lra: number;
  clarity: number;
  mode: "beat" | "flow";
  I_glob: number;
  beats: BeatPoint[];
  sections: MusicSection[];
  intensity_times: number[];
  intensity_values: number[];
  warnings: string[];
  provider_trace: Record<string, { provider: string; version: string; licence: string }>;
}

export interface FitFix {
  id: string;
  action: string;
  label: string;
  description: string;
  params: Record<string, unknown>;
}

export interface FitReport {
  photo_count: number;
  music_duration_s: number;
  selected_pace: string;
  ideal_counts: Record<string, number>;
  comfort_range: [number, number];
  feasible_range: [number, number];
  state: "too_few" | "good" | "too_many";
  avg_seconds_per_photo: number;
  message: string;
  fixes: FitFix[];
  provider_id: string;
}

export interface MotionWhy {
  pattern: string;
  subjects: string[];
  score: number;
  explanation: string;
}

export interface MotionCandidate {
  start: [number, number, number, number];
  end: [number, number, number, number];
  ease: EaseType;
  why: MotionWhy;
}

export interface MotionPlan {
  start: [number, number, number, number];
  end: [number, number, number, number];
  ease: EaseType;
  export_class: ExportClass;
  source: "ai_auto" | "user";
  locked: boolean;
  why: MotionWhy;
  candidates: MotionCandidate[];
  active_candidate_idx: number;
  soft_zoom_warning: boolean;
}

export interface TransitionPlan {
  type: TransitionType;
  frames: number;
  anchor: "center" | "end_on_beat" | "start_on_beat" | "peak_velocity";
  export_class: ExportClass;
  locked: boolean;
}

export interface Shot {
  id: string;
  asset: string;
  in_frame: number;
  out_frame: number;
  anchor: {
    beat_index: number;
    level: string;
    beat_time_s: number;
    strength: number;
  };
  section_label: string;
  intensity: number;
  archetype: string;
  motion: MotionPlan;
  transition_in: TransitionPlan;
  cut_locked: boolean;
}

export interface PhotoAsset {
  id: string;
  path: string;
  filename: string;
  sha256: string;
  w: number;
  h: number;
  proxy_path?: string;
  excluded: boolean;
  is_hero: boolean;
}

export interface BBox {
  x: number;
  y: number;
  w: number;
  h: number;
}

export interface ImageAnalysis {
  width: number;
  height: number;
  faces: Array<{ id: string; box: BBox; padded_box: BBox; eye_y: number; score: number }>;
  saliency: { box_75?: BBox | null; centroid: [number, number]; confidence: number };
  archetype: string;
  weight_hint: number;
  quality: { blur_score: number; exposure_score: number; overall: number; is_near_duplicate_of?: string | null };
}

export interface ProjectDocument {
  schema: string;
  project_id: string;
  name: string;
  output: OutputSpec;
  style: StyleConfig;
  pipeline_config: Record<string, unknown>;
  music: Array<{
    asset: string;
    wav: string;
    src: string;
    sha256: string;
    range: { in: number; out: number };
    fade_out_s: number;
  }>;
  assets: Record<string, PhotoAsset>;
  asset_order: string[];
  music_map?: MusicMap | null;
  fit_report?: FitReport | null;
  timeline: {
    shots: Shot[];
    total_frames: number;
    planner_trace: Record<string, unknown>;
  };
}

/** Engine hardware report (GET /api/health -> hardware), see engine core/hardware.py. */
export interface HardwareInfo {
  gpus: { name: string; vendor: "nvidia" | "amd" | "intel" | "other" | "software" }[];
  cuda: { torch_installed: boolean; available: boolean; name: string | null };
  onnx: { installed: boolean; providers: string[]; cuda: boolean; directml: boolean };
  gpu_ai: "cuda" | null;
  encoders: Record<string, boolean>;
  video_encoder: string;
  recommended_profile: string;
  reason: string;
  hints: string[];
}

export interface SessionPayload {
  project: ProjectDocument;
  analyses: Record<string, ImageAnalysis>;
  can_undo: boolean;
  can_redo: boolean;
  /** `.beatframe` project file this session was opened from / last saved to. */
  bundle_path?: string | null;
  /** True when there are edits since the last save/open. */
  dirty?: boolean;
  /** Non-fatal notes from opening a project (missing / re-linked media). */
  warnings?: string[];
}

export interface RegistryEntry {
  name: string;
  version: string;
  licence: string;
  requires_gpu: boolean;
  available: boolean;
  status: string;
  description: string;
  tags: string[];
}

export interface RegistryResponse {
  slots: Record<string, RegistryEntry[]>;
  profiles: string[];
}
