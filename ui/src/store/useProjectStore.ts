import { create } from "zustand";
import type { ImageAnalysis, ProjectDocument, RegistryResponse, SessionPayload } from "../types";

interface StudioState {
  project: ProjectDocument | null;
  analyses: Record<string, ImageAnalysis>;
  registry: RegistryResponse | null;
  selectedShotId: string | null;
  currentTimeS: number;
  isPlaying: boolean;
  canUndo: boolean;
  canRedo: boolean;
  /** Project folder on disk (null = never saved). */
  bundlePath: string | null;
  /** Unsaved edits since the last save/open. */
  dirty: boolean;
  loadingMessage: string | null;
  errorMessage: string | null;
  /** An MP4/Resolve export is running: export buttons are disabled until it finishes. */
  exportRunning: boolean;

  setRegistry: (r: RegistryResponse) => void;
  applySession: (payload: SessionPayload) => void;
  selectShot: (id: string | null) => void;
  setCurrentTimeS: (t: number) => void;
  setIsPlaying: (playing: boolean) => void;
  setLoading: (msg: string | null) => void;
  setError: (msg: string | null) => void;
  setExportRunning: (running: boolean) => void;
}

export const useProjectStore = create<StudioState>((set) => ({
  project: null,
  analyses: {},
  registry: null,
  selectedShotId: null,
  currentTimeS: 0,
  isPlaying: false,
  canUndo: false,
  canRedo: false,
  bundlePath: null,
  dirty: false,
  loadingMessage: null,
  errorMessage: null,
  exportRunning: false,

  setRegistry: (registry) => set({ registry }),
  applySession: (payload) =>
    set((state) => {
      const shots = payload.project.timeline.shots;
      const keepSelection =
        state.selectedShotId && shots.some((s) => s.id === state.selectedShotId)
          ? state.selectedShotId
          : shots[0]?.id ?? null;
      return {
        project: payload.project,
        analyses: payload.analyses,
        canUndo: payload.can_undo,
        canRedo: payload.can_redo,
        bundlePath: payload.bundle_path ?? null,
        dirty: payload.dirty ?? true,
        selectedShotId: keepSelection,
        errorMessage: null,
      };
    }),
  selectShot: (selectedShotId) => set({ selectedShotId }),
  setCurrentTimeS: (currentTimeS) => set({ currentTimeS }),
  setIsPlaying: (isPlaying) => set({ isPlaying }),
  setLoading: (loadingMessage) => set({ loadingMessage }),
  setError: (errorMessage) => set({ errorMessage }),
  setExportRunning: (exportRunning) => set({ exportRunning }),
}));
