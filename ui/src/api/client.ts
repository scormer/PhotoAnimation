import type {
  EaseType,
  HardwareInfo,
  MovementStyle,
  PaceMode,
  ProjectDocument,
  RegistryResponse,
  SessionPayload,
  TransitionStyle,
  TransitionType,
} from "../types";

async function jsonFetch<T>(url: string, init?: RequestInit): Promise<T> {
  const resp = await fetch(url, {
    headers: { "Content-Type": "application/json" },
    ...init,
  });
  if (!resp.ok) {
    const text = await resp.text();
    let msg = text;
    try {
      const j = JSON.parse(text);
      if (typeof j.detail === "string") msg = j.detail;
      else if (Array.isArray(j.detail)) msg = j.detail.map((d: { msg?: string }) => d.msg ?? String(d)).join("; ");
    } catch {
      /* not JSON */
    }
    throw new Error(msg || `HTTP ${resp.status}`);
  }
  return resp.json() as Promise<T>;
}

export const api = {
  health: () =>
    jsonFetch<{ status: string; profiles: string[]; hardware?: HardwareInfo }>("/api/health"),
  registry: () => jsonFetch<RegistryResponse>("/api/registry"),
  shaders: () => jsonFetch<{ vertex: string; fragment: string }>("/api/shaders"),

  createDemo: (profile = "fast_dev", aspect = "16:9") =>
    jsonFetch<SessionPayload>(
      `/api/projects/demo?profile=${encodeURIComponent(profile)}&aspect=${encodeURIComponent(aspect)}`,
      { method: "POST" }
    ),

  createProject: (body: {
    name: string;
    photo_paths: string[];
    audio_path: string;
    profile: string;
    overrides?: Record<string, unknown>;
    output?: { aspect: string; width: number; height: number; fps: [number, number] };
    style?: { pace: PaceMode; movement: MovementStyle; transitions: TransitionStyle; seed: number };
    sort_by_exif?: boolean;
    progress_id?: string;
  }) =>
    jsonFetch<SessionPayload>("/api/projects", {
      method: "POST",
      body: JSON.stringify(body),
    }),

  replan: (
    projectId: string,
    body: {
      pace?: PaceMode;
      movement?: MovementStyle;
      transitions?: TransitionStyle;
      seed?: number;
      profile?: string;
      overrides?: Record<string, unknown>;
      reanalyze_music?: boolean;
      range_in_s?: number;
      range_out_s?: number;
      aspect?: string;
    }
  ) =>
    jsonFetch<SessionPayload>(`/api/projects/${projectId}/replan`, {
      method: "POST",
      body: JSON.stringify(body),
    }),

  applyFitFix: (projectId: string, fixId: string) =>
    jsonFetch<SessionPayload>(`/api/projects/${projectId}/fit-fix/${fixId}`, { method: "POST" }),

  updateMotion: (
    projectId: string,
    shotId: string,
    body: { start?: number[]; end?: number[]; ease?: EaseType; locked?: boolean }
  ) =>
    jsonFetch<SessionPayload>(`/api/projects/${projectId}/shots/${shotId}/motion`, {
      method: "POST",
      body: JSON.stringify(body),
    }),

  motionMode: (projectId: string, shotId: string, mode: "auto" | "static") =>
    jsonFetch<SessionPayload>(`/api/projects/${projectId}/shots/${shotId}/motion-mode`, {
      method: "POST",
      body: JSON.stringify({ mode }),
    }),

  swapMotion: (projectId: string, shotId: string) =>
    jsonFetch<SessionPayload>(`/api/projects/${projectId}/shots/${shotId}/swap`, { method: "POST" }),

  nextSuggestion: (projectId: string, shotId: string) =>
    jsonFetch<SessionPayload>(`/api/projects/${projectId}/shots/${shotId}/next-suggestion`, {
      method: "POST",
    }),

  updateTransition: (
    projectId: string,
    shotId: string,
    body: { type?: TransitionType; frames?: number; locked?: boolean }
  ) =>
    jsonFetch<SessionPayload>(`/api/projects/${projectId}/shots/${shotId}/transition`, {
      method: "POST",
      body: JSON.stringify(body),
    }),

  transitionAuto: (projectId: string, shotId: string) =>
    jsonFetch<SessionPayload>(`/api/projects/${projectId}/shots/${shotId}/transition/auto`, { method: "POST" }),

  transitionAll: (projectId: string, type: TransitionType, frames: number) =>
    jsonFetch<SessionPayload>(`/api/projects/${projectId}/transitions/apply-all`, {
      method: "POST",
      body: JSON.stringify({ type, frames }),
    }),

  rollCut: (projectId: string, shotIndex: number, newCutFrame: number) =>
    jsonFetch<SessionPayload>(`/api/projects/${projectId}/cuts/${shotIndex}/roll`, {
      method: "POST",
      body: JSON.stringify({ new_cut_frame: newCutFrame }),
    }),

  // ---- project folder (.beatframe): save in place (no path) / save as (path) / open
  saveProject: (projectId: string, path?: string) =>
    jsonFetch<SessionPayload>(`/api/projects/${projectId}/save`, {
      method: "POST",
      body: JSON.stringify({ path: path ?? "" }),
    }),

  openProject: (path: string) =>
    jsonFetch<SessionPayload>("/api/projects/open", { method: "POST", body: JSON.stringify({ path }) }),

  undo: (projectId: string) =>
    jsonFetch<SessionPayload>(`/api/projects/${projectId}/undo`, { method: "POST" }),

  redo: (projectId: string) =>
    jsonFetch<SessionPayload>(`/api/projects/${projectId}/redo`, { method: "POST" }),

  exportMp4: (projectId: string, outPath: string) =>
    jsonFetch<{ job_id: string; state: string; progress: number; message: string }>(
      `/api/projects/${projectId}/export/mp4`,
      { method: "POST", body: JSON.stringify({ out_path: outPath }) }
    ),

  exportResolve: (projectId: string, outPath: string, exporter: string) =>
    jsonFetch<{ package_dir: string; fcpxml_path: string; mode: string; warnings: string[] }>(
      `/api/projects/${projectId}/export/resolve`,
      { method: "POST", body: JSON.stringify({ out_path: outPath, exporter }) }
    ),

  // ---- photo bin (each call re-plans the whole timeline on the server)
  addPhotos: (projectId: string, paths: string[], insertAt?: number, progressId?: string) =>
    jsonFetch<SessionPayload>(`/api/projects/${projectId}/assets/add`, {
      method: "POST",
      body: JSON.stringify({ paths, insert_at: insertAt ?? null, progress_id: progressId ?? null }),
    }),

  /** Use another song: only the song is analyzed; photos and locked edits are kept. */
  changeSong: (projectId: string, path: string, progressId?: string) =>
    jsonFetch<SessionPayload>(`/api/projects/${projectId}/song`, {
      method: "POST",
      body: JSON.stringify({ path, progress_id: progressId ?? null }),
    }),

  /** Progress of a running createProject / addPhotos / changeSong call started with the same progress id. */
  progress: (progressId: string) =>
    jsonFetch<{ message: string | null; fraction: number | null }>(
      `/api/progress/${encodeURIComponent(progressId)}`
    ),

  removePhotos: (projectId: string, assetIds: string[]) =>
    jsonFetch<SessionPayload>(`/api/projects/${projectId}/assets/remove`, {
      method: "POST",
      body: JSON.stringify({ asset_ids: assetIds }),
    }),

  reorderPhotos: (projectId: string, order: string[]) =>
    jsonFetch<SessionPayload>(`/api/projects/${projectId}/assets/order`, {
      method: "POST",
      body: JSON.stringify({ order }),
    }),

  arrangePhotos: (projectId: string, by: "date" | "filename" | "shuffle", seed?: number) =>
    jsonFetch<SessionPayload>(`/api/projects/${projectId}/assets/arrange`, {
      method: "POST",
      body: JSON.stringify({ by, seed: seed ?? null }),
    }),

  scanPhotos: (paths: string[]) =>
    jsonFetch<{ paths: string[] }>("/api/scan-photos", { method: "POST", body: JSON.stringify({ paths }) }),

  localThumbUrl: (path: string, size = 240) =>
    `/api/local-thumb?path=${encodeURIComponent(path)}&size=${size}`,

  proxyUrl: (projectId: string, assetId: string) =>
    `/api/projects/${projectId}/assets/${assetId}/proxy`,

  /** The song's hash is part of the URL, so changing the song (or undoing that) reloads the audio. */
  audioUrl: (project: ProjectDocument) =>
    `/api/projects/${project.project_id}/audio?v=${project.music[0]?.sha256.slice(0, 16) ?? ""}`,
};
