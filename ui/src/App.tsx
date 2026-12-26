import React, { useEffect, useState } from "react";
import {
  ActionIcon,
  Alert,
  Button,
  Badge,
  Collapse,
  Group,
  Menu,
  Modal,
  Progress,
  Select,
  Stack,
  Text,
  TextInput,
  Tooltip,
} from "@mantine/core";
import {
  ChevronDown,
  CircleHelp,
  Download,
  FilePlus2,
  FolderOpen,
  Gauge,
  Music,
  Music2,
  PanelLeftClose,
  PanelLeftOpen,
  Pause,
  Play,
  Redo2,
  RefreshCw,
  Save,
  Settings2,
  SlidersHorizontal,
  Undo2,
} from "lucide-react";
import { api } from "./api/client";
import { BusyOverlay } from "./common/BusyOverlay";
import { HelpTips } from "./common/HelpTips";
import { ImportScreen } from "./media/ImportScreen";
import { droppedPaths, splitDropped, useWindowFileDrop } from "./media/fileDrop";
import { PhotoBin } from "./media/PhotoBin";
import { fmtTime, MusicTrimModal } from "./music/MusicTrimModal";
import { TransitionPanel } from "./timeline/TransitionPanel";
import { FramingEditor } from "./framing/FramingEditor";
import { MotionEditorModal, type MotionMode } from "./framing/MotionEditorModal";
import { FullscreenControls } from "./preview/FullscreenControls";
import { WebGLPreview } from "./preview/WebGLPreview";
import { useProjectStore } from "./store/useProjectStore";
import { StudioTimeline } from "./timeline/StudioTimeline";
import type { EaseType, MovementStyle, PaceMode, TransitionStyle } from "./types";
import { EngineConfigDrawer } from "./wizard/EngineConfigDrawer";
import { OUTPUT_FORMATS, outputSpecFor } from "./outputFormats";

declare global {
  interface Window {
    pywebview?: {
      api?: {
        pick_folder: () => Promise<string | null>;
        pick_images?: () => Promise<string[]>;
        pick_audio: () => Promise<string | null>;
        pick_save_mp4: () => Promise<string | null>;
        pick_save_project?: (name: string) => Promise<string | null>;
        pick_open_project?: () => Promise<string | null>;
        set_fullscreen?: (on: boolean) => Promise<boolean>;
      };
    };
  }
}

export const App: React.FC = () => {
  const {
    project,
    analyses,
    registry,
    selectedShotId,
    currentTimeS,
    isPlaying,
    canUndo,
    canRedo,
    bundlePath,
    dirty,
    loadingMessage,
    errorMessage,
    setRegistry,
    applySession,
    selectShot,
    setCurrentTimeS,
    setIsPlaying,
    setLoading,
    setError,
    exportRunning,
    setExportRunning,
  } = useProjectStore();

  const [trimOpen, setTrimOpen] = useState(false);
  const [configOpen, setConfigOpen] = useState(false);
  const [exportOpen, setExportOpen] = useState(false);
  const [motionEditorOpen, setMotionEditorOpen] = useState(false);
  const [exportOut, setExportOut] = useState("output/beatframe_export");
  const [resolveMode, setResolveMode] = useState("fcpxml_a1_pan_rect");
  const [exportStatus, setExportStatus] = useState<{ progress: number; message: string } | null>(null);
  const [openWarnings, setOpenWarnings] = useState<string[]>([]);
  const [busyProgress, setBusyProgress] = useState<number | null>(null);
  const [previewFullscreen, setPreviewFullscreen] = useState(false);
  const [helpOpen, setHelpOpen] = useState(false);
  const [railOpen, setRailOpenState] = useState(() => localStorage.getItem("beatframe.rail") !== "closed");
  const setRailOpen = (open: boolean) => {
    setRailOpenState(open);
    localStorage.setItem("beatframe.rail", open ? "open" : "closed");
  };
  // Studio height budget, so the preview row + photo bin + timeline fit the window (9:16 especially)
  const studioRef = React.useRef<HTMLDivElement | null>(null);
  const previewRowRef = React.useRef<HTMLDivElement | null>(null);
  const sidePanelRef = React.useRef<HTMLDivElement | null>(null);
  const [layout, setLayout] = useState({ previewMaxH: 0, canvasMaxH: 290 });

  useEffect(() => {
    api.registry().then(setRegistry).catch((err) => setError(String(err)));
  }, []);

  const runAction = async (label: string, fn: () => Promise<void>) => {
    setLoading(label);
    setError(null);
    try {
      await fn();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setLoading(null);
    }
  };

  /**
   * Run a long engine request while polling its progress (e.g. "Analyzing photo 12 of 80")
   * into the busy overlay. The request receives the progress id to pass to the server.
   */
  const withProgress = async <T,>(call: (progressId: string) => Promise<T>): Promise<T> => {
    const progressId =
      typeof crypto !== "undefined" && "randomUUID" in crypto
        ? crypto.randomUUID()
        : `p${Date.now()}${Math.random().toString(36).slice(2)}`;
    let polling = false;
    const timer = window.setInterval(async () => {
      if (polling) return;
      polling = true;
      try {
        const p = await api.progress(progressId);
        if (p.message) setLoading(p.message);
        if (p.fraction != null) setBusyProgress(p.fraction);
      } catch {
        // progress is best-effort; the request itself reports errors
      } finally {
        polling = false;
      }
    }, 500);
    try {
      return await call(progressId);
    } finally {
      window.clearInterval(timer);
      setBusyProgress(null);
    }
  };

  const busy = Boolean(loadingMessage);

  // ---- project file (.beatframe, a zip) save / open
  const desktop = window.pywebview?.api;
  const confirmDiscard = (what: string) =>
    !project || !dirty || window.confirm(`${what}? Your unsaved edits to "${project.name}" will be lost.`);

  const handleSave = (saveAs: boolean) => {
    if (!project || busy) return;
    void runAction("Saving project...", async () => {
      let target: string | undefined;
      if (saveAs || !bundlePath) {
        const picked = desktop?.pick_save_project
          ? await desktop.pick_save_project(project.name)
          : window.prompt("Save project as (full path, e.g. D:\\Videos\\Trip.beatframe):", bundlePath ?? "");
        if (!picked) return;
        target = picked;
      }
      applySession(await api.saveProject(project.project_id, target));
    });
  };

  const handleOpen = () => {
    if (busy || !confirmDiscard("Open another project")) return;
    void runAction("Opening project...", async () => {
      const picked = desktop?.pick_open_project
        ? await desktop.pick_open_project()
        : window.prompt("Open project (full path to a .beatframe file):");
      if (!picked) return;
      const payload = await api.openProject(picked);
      useProjectStore.setState({ selectedShotId: null, currentTimeS: 0, isPlaying: false });
      applySession(payload);
      setOpenWarnings(payload.warnings ?? []);
    });
  };

  // Ctrl+S save, Ctrl+Shift+S save as, Ctrl+O open
  const shortcuts = React.useRef({ handleSave, handleOpen });
  shortcuts.current = { handleSave, handleOpen };
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (!(e.ctrlKey || e.metaKey) || e.altKey) return;
      const k = e.key.toLowerCase();
      if (k === "s") {
        e.preventDefault();
        shortcuts.current.handleSave(e.shiftKey);
      } else if (k === "o" && !e.shiftKey) {
        e.preventDefault();
        shortcuts.current.handleOpen();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  // Full-screen preview: in the desktop app the window itself goes full screen (WebView2 alone only
  // fills the window); in a browser, the page does. The preview canvas then covers the viewport.
  const setFullscreen = React.useCallback(async (on: boolean) => {
    setPreviewFullscreen(on);
    const bridge = window.pywebview?.api?.set_fullscreen;
    try {
      if (bridge) await bridge(on);
      else if (on && !document.fullscreenElement) await document.documentElement.requestFullscreen();
      else if (!on && document.fullscreenElement) await document.exitFullscreen();
    } catch {
      // Window-sized overlay still works without real full screen
    }
  }, []);
  useEffect(() => {
    // Browser: Esc leaves page full screen by itself; follow it
    const onChange = () => {
      if (!document.fullscreenElement && !window.pywebview?.api?.set_fullscreen) setPreviewFullscreen(false);
    };
    document.addEventListener("fullscreenchange", onChange);
    return () => document.removeEventListener("fullscreenchange", onChange);
  }, []);

  // Space = play/pause, F = full-screen preview, Esc = leave it (not while typing or in a dialog)
  const playKeys = React.useRef({ isPlaying, previewFullscreen, setIsPlaying, setFullscreen });
  playKeys.current = { isPlaying, previewFullscreen, setIsPlaying, setFullscreen };
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.ctrlKey || e.metaKey || e.altKey || e.repeat) return;
      const st = playKeys.current;
      if (!useProjectStore.getState().project) return;
      const el = e.target as HTMLElement | null;
      if (el?.closest("input, textarea, select, [contenteditable='true'], [role='dialog'], [role='listbox']")) return;
      // Mantine keeps empty roots of closed dialogs mounted; only an open one has content
      if (document.querySelector(".mantine-Modal-content, .mantine-Drawer-content")) return;
      if (e.key === " " || e.code === "Space") {
        e.preventDefault();
        if (el instanceof HTMLButtonElement) el.blur(); // else the focused button would also click
        st.setIsPlaying(!st.isPlaying);
      } else if (e.key === "f" || e.key === "F") {
        e.preventDefault();
        void st.setFullscreen(!st.previewFullscreen);
      } else if (e.key === "Escape" && st.previewFullscreen) {
        e.preventDefault();
        void st.setFullscreen(false);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  // Everything else in the studio (toolbar, alerts, photo bin, timeline) keeps its natural height;
  // the preview row gets the rest of the window, and the start/end canvas shrinks to match it.
  useEffect(() => {
    const measure = () => {
      const studio = studioRef.current;
      const row = previewRowRef.current;
      if (!studio || !row) return;
      const others = studio.offsetHeight - row.offsetHeight;
      const previewMaxH = Math.max(280, window.innerHeight - others);
      let canvasMaxH = 290;
      const side = sidePanelRef.current;
      const canvasBox = side?.querySelector<HTMLElement>("[data-framing-canvas]");
      if (side && canvasBox) {
        // Height of the side-panel column holding the canvas (panels may sit side by side or stack)
        const top = side.getBoundingClientRect().top;
        const left = canvasBox.getBoundingClientRect().left;
        let bottom = top;
        for (const item of Array.from(side.children) as HTMLElement[]) {
          const r = item.getBoundingClientRect();
          if (left >= r.left && left < r.right) bottom = Math.max(bottom, r.bottom);
        }
        const nonCanvas = bottom - top - canvasBox.offsetHeight;
        canvasMaxH = Math.max(140, Math.min(290, previewMaxH - nonCanvas - 12));
      }
      setLayout((old) =>
        Math.abs(old.previewMaxH - previewMaxH) < 2 && Math.abs(old.canvasMaxH - canvasMaxH) < 2
          ? old
          : { previewMaxH, canvasMaxH }
      );
    };
    const ro = new ResizeObserver(measure);
    const observe = () => {
      ro.disconnect();
      for (const el of [studioRef.current, previewRowRef.current, sidePanelRef.current]) if (el) ro.observe(el);
    };
    observe();
    measure();
    window.addEventListener("resize", measure);
    return () => {
      ro.disconnect();
      window.removeEventListener("resize", measure);
    };
  }, [project !== null, project?.output.aspect]);

  const handleLaunchDemo = (profile: string, aspect: string) =>
    runAction("Generating demo project...", async () => {
      applySession(await api.createDemo(profile, aspect));
    });

  const handleMakeProject = (args: {
    photos: string[];
    audio: string;
    profile: string;
    sortByDate: boolean;
    aspect: string;
  }) =>
    runAction(`Analyzing the song and ${args.photos.length} photos, planning the beat-synced timeline...`, async () => {
      const payload = await withProgress((progressId) =>
        api.createProject({
          name: "My BeatFrame Video",
          photo_paths: args.photos,
          audio_path: args.audio,
          profile: args.profile,
          sort_by_exif: args.sortByDate,
          output: outputSpecFor(args.aspect),
          progress_id: progressId,
        })
      );
      applySession(payload);
    });

  const failExport = (err: unknown) => {
    setExportRunning(false);
    setExportStatus({ progress: 0, message: `Export failed: ${err instanceof Error ? err.message : String(err)}` });
  };

  const handleExportMp4 = async () => {
    if (!project || exportRunning) return;
    const mp4Path = exportOut.endsWith(".mp4") ? exportOut : `${exportOut}.mp4`;
    setExportRunning(true);
    setExportStatus({ progress: 0.02, message: "Starting MP4 render..." });
    try {
      const job = await api.exportMp4(project.project_id, mp4Path);
      const proto = window.location.protocol === "https:" ? "wss" : "ws";
      const ws = new WebSocket(`${proto}://${window.location.host}/ws/jobs/${job.job_id}`);
      let finished = false;
      const onStatus = (data: { state: string; progress?: number; message?: string; error?: string }) => {
        setExportStatus({ progress: data.progress ?? 0, message: data.message ?? data.state });
        if (data.state === "done" || data.state === "error") {
          finished = true;
          setExportRunning(false);
          ws.close();
        }
      };
      ws.onmessage = (ev) => onStatus(JSON.parse(ev.data));
      // If the socket drops, fall back to polling so the buttons never stay disabled forever
      ws.onclose = () => {
        if (finished) return;
        const poll = window.setInterval(async () => {
          try {
            const r = await fetch(`/api/jobs/${job.job_id}`);
            const data = await r.json();
            setExportStatus({ progress: data.progress ?? 0, message: data.message ?? data.state });
            if (data.state !== "running") {
              window.clearInterval(poll);
              setExportRunning(false);
            }
          } catch (err) {
            window.clearInterval(poll);
            failExport(err);
          }
        }, 1000);
      };
    } catch (err) {
      failExport(err);
    }
  };

  const handleExportResolve = async () => {
    if (!project || exportRunning) return;
    setExportRunning(true);
    setExportStatus({ progress: 0.4, message: `Exporting Resolve package (${resolveMode})...` });
    try {
      const res = await api.exportResolve(project.project_id, `${exportOut}_Resolve`, resolveMode);
      setExportStatus({ progress: 1, message: `Exported Resolve package (${res.mode}) -> ${res.fcpxml_path}` });
      setExportRunning(false);
    } catch (err) {
      failExport(err);
    }
  };

  // Files dropped on the studio, handled below once a project is open
  const dropRef = React.useRef<(insertAt?: number) => void>(() => {});
  const fileDragOver = useWindowFileDrop(() => dropRef.current());

  // First screen: media bin import (photos + song)
  if (!project) {
    dropRef.current = () => {}; // the import screen handles its own drops
    return (
      <>
        <ImportScreen
          profiles={registry?.profiles ?? ["auto", "full_gpu", "lite_cpu", "fast_dev"]}
          busy={busy}
          errorMessage={errorMessage}
          onError={setError}
          onMake={handleMakeProject}
          onDemo={handleLaunchDemo}
          onOpen={handleOpen}
        />
        <BusyOverlay message={loadingMessage} progress={busyProgress} />
      </>
    );
  }

  const shots = project.timeline.shots;
  const selectedShot = shots.find((s) => s.id === selectedShotId) ?? shots[0];
  const pid = project.project_id;

  // Selecting a photo also moves the playhead to it so preview & timeline stay in sync
  const goToShot = (id: string) => {
    const s = shots.find((x) => x.id === id);
    selectShot(id);
    if (s) setCurrentTimeS(s.in_frame / (project.output.fps[0] / project.output.fps[1]));
  };
  const stepShot = (delta: number) => {
    if (!shots.length) return;
    const i = Math.max(0, shots.findIndex((s) => s.id === selectedShot?.id));
    goToShot(shots[(i + delta + shots.length) % shots.length].id);
  };

  // Framing edits apply silently (no global loading banner) so dragging feels immediate
  const quiet = async (fn: () => Promise<Parameters<typeof applySession>[0]>) => {
    try {
      applySession(await fn());
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
  };
  const motion = {
    update: (id: string, patch: { start?: number[]; end?: number[]; ease?: EaseType; locked?: boolean }) =>
      quiet(() => api.updateMotion(pid, id, patch)),
    swap: (id: string) => quiet(() => api.swapMotion(pid, id)),
    suggest: (id: string) => quiet(() => api.nextSuggestion(pid, id)),
    mode: (id: string, mode: MotionMode) =>
      quiet(async () => {
        if (mode === "manual") {
          const s = shots.find((x) => x.id === id);
          // Coming from "No motion": restore the AI's start/end first, then lock it as Manual
          if (s && s.motion.start.every((v, k) => Math.abs(v - s.motion.end[k]) < 1e-4)) {
            await api.motionMode(pid, id, "auto");
          }
          return api.updateMotion(pid, id, { locked: true });
        }
        return api.motionMode(pid, id, mode);
      }),
  };
  // Photo-bin edits renumber shots; keep the selection on the same PHOTO afterwards
  const keepPhoto = async (fn: () => Promise<Parameters<typeof applySession>[0]>) => {
    const asset = selectedShot?.asset;
    const payload = await fn();
    applySession(payload);
    const s = payload.project.timeline.shots.find((x) => x.asset === asset);
    if (s) {
      selectShot(s.id);
      setCurrentTimeS(s.in_frame / (payload.project.output.fps[0] / payload.project.output.fps[1]));
    }
  };
  const bin = {
    reorder: (order: string[]) =>
      runAction("Re-cutting the video to the new photo order...", async () =>
        keepPhoto(() => api.reorderPhotos(pid, order))
      ),
    remove: (ids: string[]) =>
      runAction(`Removing ${ids.length} photo(s) and re-cutting...`, async () =>
        keepPhoto(() => api.removePhotos(pid, ids))
      ),
    add: (paths: string[], insertAt?: number) =>
      runAction("Adding photos: analyzing faces & framing, re-cutting...", async () =>
        keepPhoto(() => withProgress((progressId) => api.addPhotos(pid, paths, insertAt, progressId)))
      ),
    arrange: (by: "date" | "filename" | "shuffle") =>
      runAction("Arranging photos and re-cutting...", async () =>
        keepPhoto(() => api.arrangePhotos(pid, by, by === "shuffle" ? Math.floor(Math.random() * 1e6) : undefined))
      ),
  };
  const changeSong = (path: string) =>
    runAction("Analyzing the new song (photos are kept)...", async () => {
      applySession(await withProgress((progressId) => api.changeSong(pid, path, progressId)));
      setCurrentTimeS(0);
    });
  const pickSong = async () => {
    const path = desktop ? await desktop.pick_audio() : window.prompt("Song (full path, e.g. D:\\Music\\song.mp3):");
    if (path?.trim()) await changeSong(path.trim());
  };
  const dropFiles = async (insertAt?: number) => {
    if (busy) return;
    try {
      const { photos, song } = splitDropped(await droppedPaths());
      if (photos.length) await bin.add(photos, insertAt);
      // A failed add shows its message; changing the song now would clear it
      if (song && !useProjectStore.getState().errorMessage) await changeSong(song);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
  };
  dropRef.current = (insertAt) => void dropFiles(insertAt);
  const shotOfAsset = (assetId: string) => shots.find((s) => s.asset === assetId);
  const songRange = project.music[0]?.range;
  const songTrimmed =
    songRange && project.music_map
      ? songRange.in > 0.05 || songRange.out < project.music_map.duration_s - 0.05
      : false;
  const fit = project.fit_report;
  const fps = project.output.fps[0] / project.output.fps[1];
  const totalDurS = (project.timeline.total_frames || 0) / fps;
  const outAspect = project.output.width / Math.max(1, project.output.height);
  const isPortrait = outAspect < 1;

  const fitColor = fit ? (fit.state === "good" ? "teal" : "yellow") : "gray";
  const replan = (label: string, body: Parameters<typeof api.replan>[1]) =>
    runAction(label, async () => applySession(await api.replan(project.project_id, body)));
  const changeAspect = (v: string | null) => {
    if (!v || v === project.output.aspect) return;
    const hasManual = shots.some((s) => s.motion.locked);
    if (
      hasManual &&
      !window.confirm(
        `Switch to ${v}? Every photo will be re-framed for the new shape, and your manual start/end edits will be reset (Undo restores them).`
      )
    )
      return;
    replan(`Re-framing for ${v}...`, { aspect: v });
  };
  const songName = project.music[0]?.src.split(/[\\/]/).pop() ?? "No song";
  const songLabel = songRange ? `${fmtTime(songRange.in)}–${fmtTime(songRange.out)}` : "Whole song";

  /** Project settings that change rarely: a collapsible left rail, so the work area gets the width. */
  const projectRail = railOpen ? (
    <Stack gap="sm">
      <Group justify="space-between" wrap="nowrap">
        <Text size="xs" fw={700} tt="uppercase" c="dimmed">
          Project settings
        </Text>
        <Tooltip label="Collapse">
          <ActionIcon size="sm" variant="subtle" color="gray" aria-label="Collapse settings" onClick={() => setRailOpen(false)}>
            <PanelLeftClose size={15} />
          </ActionIcon>
        </Tooltip>
      </Group>
      <Select
        size="xs"
        label="Video format"
        description="Re-frames every photo"
        disabled={busy}
        value={project.output.aspect}
        allowDeselect={false}
        onChange={changeAspect}
        data={OUTPUT_FORMATS.map((f) => ({ value: f.aspect, label: f.label }))}
      />
      <Select
        size="xs"
        label="Pace"
        disabled={busy}
        value={project.style.pace}
        allowDeselect={false}
        onChange={(v) => v && replan("Re-planning pace...", { pace: v as PaceMode })}
        data={[
          { value: "auto", label: "Auto (follows the music)" },
          { value: "relaxed", label: "Relaxed" },
          { value: "balanced", label: "Balanced" },
          { value: "energetic", label: "Energetic" },
        ]}
      />
      <Select
        size="xs"
        label="Movement"
        disabled={busy}
        value={project.style.movement}
        allowDeselect={false}
        onChange={(v) => v && replan("Re-planning movement...", { movement: v as MovementStyle })}
        data={[
          { value: "subtle", label: "Subtle" },
          { value: "normal", label: "Normal" },
          { value: "dramatic", label: "Dramatic" },
        ]}
      />
      <Select
        size="xs"
        label="Transitions"
        disabled={busy}
        value={project.style.transitions}
        allowDeselect={false}
        onChange={(v) => v && replan("Re-planning transitions...", { transitions: v as TransitionStyle })}
        data={[
          { value: "smooth", label: "Smooth" },
          { value: "mixed", label: "Mixed" },
          { value: "punchy", label: "Punchy" },
          { value: "cuts_only", label: "Cuts only" },
        ]}
      />
      <Button
        size="xs"
        variant="light"
        leftSection={<RefreshCw size={13} />}
        disabled={busy}
        onClick={() => replan("Re-planning with new seed...", { seed: project.style.seed + 1 })}
      >
        Re-plan (new variation)
      </Button>
      <Stack gap={4}>
        <Text size="xs" fw={500}>
          Song
        </Text>
        <Text size="xs" c="dimmed" truncate title={project.music[0]?.src}>
          {songName}
        </Text>
        <Button
          size="xs"
          variant="light"
          color="grape"
          leftSection={<Music2 size={13} />}
          disabled={busy}
          onClick={() => void pickSong()}
        >
          Change song…
        </Button>
        <Button
          size="xs"
          variant={songTrimmed ? "filled" : "light"}
          color="grape"
          leftSection={<Music size={13} />}
          disabled={busy}
          onClick={() => setTrimOpen(true)}
        >
          {songLabel}
        </Button>
      </Stack>
      <Button
        size="xs"
        variant="outline"
        leftSection={<Settings2 size={13} />}
        disabled={busy}
        onClick={() => setConfigOpen(true)}
      >
        Algorithms & AI
      </Button>
      {fit && (
        <Stack
          gap={6}
          p="xs"
          style={{
            borderRadius: 8,
            background: fit.state === "good" ? "rgba(20,184,166,0.10)" : "rgba(234,179,8,0.12)",
            border: `1px solid ${fit.state === "good" ? "rgba(20,184,166,0.35)" : "rgba(234,179,8,0.4)"}`,
          }}
        >
          <Badge size="sm" variant="light" color={fitColor}>
            Fit: {fit.state.replace("_", " ")}
          </Badge>
          <Text size="xs">{fit.message}</Text>
          {fit.fixes.map((fix) => (
            <Button
              key={fix.id}
              size="compact-xs"
              variant="light"
              styles={{ root: { height: "auto", paddingBlock: 4 }, label: { whiteSpace: "normal", textAlign: "left" } }}
              onClick={() =>
                runAction(fix.label, async () => applySession(await api.applyFitFix(project.project_id, fix.id)))
              }
            >
              {fix.label}
            </Button>
          ))}
        </Stack>
      )}
      <div style={{ borderTop: "1px solid #262b38", paddingTop: 8 }}>
        <Button
          size="xs"
          variant="subtle"
          color="gray"
          fullWidth
          justify="space-between"
          leftSection={<CircleHelp size={14} />}
          rightSection={<ChevronDown size={13} style={{ transform: helpOpen ? "rotate(180deg)" : undefined }} />}
          onClick={() => setHelpOpen(!helpOpen)}
        >
          Tips & shortcuts
        </Button>
        <Collapse in={helpOpen}>
          <div style={{ padding: "8px 4px 4px" }}>
            <HelpTips />
          </div>
        </Collapse>
      </div>
    </Stack>
  ) : (
    <Stack gap="xs" align="center">
      <Tooltip label="Project settings" position="right">
        <ActionIcon variant="subtle" color="gray" aria-label="Expand settings" onClick={() => setRailOpen(true)}>
          <PanelLeftOpen size={16} />
        </ActionIcon>
      </Tooltip>
      <Tooltip label={`Format ${project.output.aspect} · Pace ${project.style.pace} · Move ${project.style.movement}`} position="right">
        <ActionIcon variant="light" onClick={() => setRailOpen(true)} aria-label="Style settings">
          <SlidersHorizontal size={15} />
        </ActionIcon>
      </Tooltip>
      <Tooltip label="Re-plan (new variation)" position="right">
        <ActionIcon
          variant="light"
          disabled={busy}
          aria-label="Re-plan"
          onClick={() => replan("Re-planning with new seed...", { seed: project.style.seed + 1 })}
        >
          <RefreshCw size={15} />
        </ActionIcon>
      </Tooltip>
      <Tooltip label={`Change song (${songName})`} position="right">
        <ActionIcon variant="light" color="grape" disabled={busy} aria-label="Change song" onClick={() => void pickSong()}>
          <Music2 size={15} />
        </ActionIcon>
      </Tooltip>
      <Tooltip label={`Song: ${songLabel}`} position="right">
        <ActionIcon variant={songTrimmed ? "filled" : "light"} color="grape" disabled={busy} aria-label="Song range" onClick={() => setTrimOpen(true)}>
          <Music size={15} />
        </ActionIcon>
      </Tooltip>
      <Tooltip label="Algorithms & AI" position="right">
        <ActionIcon variant="outline" disabled={busy} aria-label="Algorithms & AI" onClick={() => setConfigOpen(true)}>
          <Settings2 size={15} />
        </ActionIcon>
      </Tooltip>
      {fit && (
        <Tooltip label={`Fit: ${fit.message}`} position="right" multiline maw={320}>
          <ActionIcon variant="light" color={fitColor} aria-label="Fit advisor" onClick={() => setRailOpen(true)}>
            <Gauge size={15} />
          </ActionIcon>
        </Tooltip>
      )}
      <Tooltip label="Tips & shortcuts" position="right">
        <ActionIcon
          variant="subtle"
          color="gray"
          aria-label="Tips & shortcuts"
          onClick={() => {
            setHelpOpen(true);
            setRailOpen(true);
          }}
        >
          <CircleHelp size={15} />
        </ActionIcon>
      </Tooltip>
    </Stack>
  );

  return (
    <div style={{ display: "flex", alignItems: "flex-start" }}>
    <aside
      style={{
        position: "sticky",
        top: 0,
        height: "100vh",
        overflowY: "auto",
        flex: "none",
        width: railOpen ? 230 : 48,
        padding: railOpen ? "14px 12px" : "14px 0",
        background: "#11151e",
        borderRight: "1px solid #262b38",
        zIndex: 21,
      }}
    >
      {projectRail}
    </aside>
    <Stack ref={studioRef} gap="sm" p="md" style={{ flex: 1, minWidth: 0 }}>
      {/* Top toolbar, pinned: project | transport (centre) | export & save */}
      <div
        style={{
          display: "grid",
          gridTemplateColumns: "1fr auto 1fr",
          alignItems: "center",
          gap: 12,
          background: "#161a24",
          padding: "8px 14px",
          borderRadius: 10,
          border: "1px solid #262b38",
          position: "sticky",
          top: 0,
          zIndex: 20,
          boxShadow: "0 6px 12px -6px rgba(0,0,0,0.6)",
        }}
      >
        <Group gap="xs" wrap="nowrap" style={{ minWidth: 0 }}>
          <Tooltip label={bundlePath ?? "Not saved yet"}>
            <Text size="sm" fw={600} maw={220} truncate="end">
              {project.name}
              {dirty ? " •" : ""}
            </Text>
          </Tooltip>
          <Button
            size="xs"
            variant="subtle"
            disabled={!canUndo || busy}
            onClick={() => runAction("Undo", async () => applySession(await api.undo(project.project_id)))}
          >
            <Undo2 size={14} />
          </Button>
          <Button
            size="xs"
            variant="subtle"
            disabled={!canRedo || busy}
            onClick={() => runAction("Redo", async () => applySession(await api.redo(project.project_id)))}
          >
            <Redo2 size={14} />
          </Button>
        </Group>

        <Group gap="sm" wrap="nowrap">
          <Tooltip label={isPlaying ? "Pause (Space)" : "Play (Space)"}>
            <Button
              size="sm"
              radius="xl"
              miw={110}
              leftSection={isPlaying ? <Pause size={16} /> : <Play size={16} />}
              onClick={() => setIsPlaying(!isPlaying)}
            >
              {isPlaying ? "Pause" : "Play"}
            </Button>
          </Tooltip>
          <Text size="sm" ff="monospace" style={{ whiteSpace: "nowrap" }}>
            {currentTimeS.toFixed(2)}s / {totalDurS.toFixed(2)}s
          </Text>
        </Group>

        <Group gap="xs" justify="flex-end" wrap="nowrap">
          <Button
            size="xs"
            color="teal"
            leftSection={<Download size={13} />}
            loading={exportRunning}
            loaderProps={{ type: "dots" }}
            onClick={() => setExportOpen(true)}
          >
            Export
          </Button>
          {exportRunning && exportStatus && (
            <Text size="xs" c="teal" ff="monospace" style={{ cursor: "pointer" }} onClick={() => setExportOpen(true)}>
              {Math.round(exportStatus.progress * 100)}%
            </Text>
          )}
          <Button.Group>
            <Tooltip label={bundlePath ? `Save (Ctrl+S) to ${bundlePath}` : "Save project (Ctrl+S)"}>
              <Button
                size="xs"
                variant={dirty ? "filled" : "light"}
                color="indigo"
                leftSection={<Save size={13} />}
                disabled={busy}
                onClick={() => handleSave(false)}
              >
                Save
              </Button>
            </Tooltip>
            <Menu position="bottom-end" withinPortal>
              <Menu.Target>
                <Button size="xs" variant={dirty ? "filled" : "light"} color="indigo" px={6} disabled={busy}>
                  <ChevronDown size={13} />
                </Button>
              </Menu.Target>
              <Menu.Dropdown>
                <Menu.Item leftSection={<Save size={14} />} onClick={() => handleSave(true)}>
                  Save As… (Ctrl+Shift+S)
                </Menu.Item>
                <Menu.Item leftSection={<FolderOpen size={14} />} onClick={handleOpen}>
                  Open project… (Ctrl+O)
                </Menu.Item>
                <Menu.Divider />
                <Menu.Item
                  leftSection={<FilePlus2 size={14} />}
                  onClick={() => {
                    if (confirmDiscard("Close this project and start a new one")) {
                      useProjectStore.setState({
                        project: null,
                        analyses: {},
                        selectedShotId: null,
                        currentTimeS: 0,
                        bundlePath: null,
                        dirty: false,
                      });
                      setOpenWarnings([]);
                    }
                  }}
                >
                  New project
                </Menu.Item>
              </Menu.Dropdown>
            </Menu>
          </Button.Group>
        </Group>
      </div>

      {errorMessage && (
        <Alert color="red" onClose={() => setError(null)} withCloseButton>
          {errorMessage}
        </Alert>
      )}
      {openWarnings.length > 0 && (
        <Alert color="yellow" variant="light" p="xs" withCloseButton onClose={() => setOpenWarnings([])}>
          {openWarnings.map((w) => (
            <Text key={w} size="xs">
              {w}
            </Text>
          ))}
        </Alert>
      )}

      {/* Preview (sized by its height budget) + side panel taking the rest of the width */}
      <div ref={previewRowRef} style={{ display: "flex", flexWrap: "wrap", gap: 10, alignItems: "flex-start" }}>
        <div
          style={{
            flex: "0 0 auto",
            width: `min(${isPortrait ? 45 : 62}%, ${Math.round((layout.previewMaxH || 560) * outAspect)}px)`,
            minWidth: 240,
          }}
        >
          <WebGLPreview
            project={project}
            currentTimeS={currentTimeS}
            maxHeightPx={layout.previewMaxH || undefined}
            fullscreen={previewFullscreen}
            onToggleFullscreen={() => void setFullscreen(!previewFullscreen)}
            overlay={
              <FullscreenControls
                currentTimeS={currentTimeS}
                totalDurS={totalDurS}
                isPlaying={isPlaying}
                onPlayingChange={setIsPlaying}
                onSeek={setCurrentTimeS}
                onExit={() => void setFullscreen(false)}
              />
            }
          />
        </div>
        {/* Wide windows: start/end editor and transitions side by side; narrow: stacked */}
        <div
          ref={sidePanelRef}
          style={{
            flex: "1 1 340px",
            minWidth: 340,
            display: "grid",
            gridTemplateColumns: "repeat(auto-fit, minmax(380px, 1fr))",
            gap: 8,
            alignItems: "start",
          }}
        >
          {selectedShot && (
            <FramingEditor
              project={project}
              shot={selectedShot}
              analysis={analyses[selectedShot.asset]}
              onUpdateMotion={(patch) => motion.update(selectedShot.id, patch)}
              onSwap={() => motion.swap(selectedShot.id)}
              onNextSuggestion={() => motion.suggest(selectedShot.id)}
              onPrev={() => stepShot(-1)}
              onNext={() => stepShot(1)}
              onOpenEditor={() => setMotionEditorOpen(true)}
              canvasMaxH={layout.canvasMaxH}
            />
          )}
          {selectedShot && (
            <div style={{ background: "#161a24", padding: 12, borderRadius: 10, border: "1px solid #262b38" }}>
              <TransitionPanel
                project={project}
                shot={selectedShot}
                busy={busy}
                onSet={(id, type, frames) =>
                  runAction("Setting transition...", async () =>
                    applySession(await api.updateTransition(pid, id, { type, frames }))
                  )
                }
                onAuto={(id) =>
                  runAction("Choosing transition from the music...", async () =>
                    applySession(await api.transitionAuto(pid, id))
                  )
                }
                onApplyAll={(type, frames) =>
                  runAction("Applying transition to all photos...", async () =>
                    applySession(await api.transitionAll(pid, type, frames))
                  )
                }
              />
            </div>
          )}
        </div>
      </div>

      {/* Photo bin: reorder / add / remove / arrange (each re-cuts the video) */}
      <PhotoBin
        project={project}
        currentAssetId={selectedShot?.asset ?? null}
        busy={busy}
        onSelectAsset={(a) => {
          const s = shotOfAsset(a);
          if (s) goToShot(s.id);
        }}
        onOpenAsset={(a) => {
          const s = shotOfAsset(a);
          if (s) {
            goToShot(s.id);
            setMotionEditorOpen(true);
          }
        }}
        onReorder={bin.reorder}
        onRemove={bin.remove}
        onAdd={bin.add}
        onDropFiles={(insertAt) => void dropFiles(insertAt)}
        onArrange={bin.arrange}
      />

      {/* Music & Shot Timeline */}
      <StudioTimeline
        project={project}
        selectedShotId={selectedShotId}
        currentTimeS={currentTimeS}
        isPlaying={isPlaying}
        onSelectShot={selectShot}
        onOpenShot={(id) => {
          goToShot(id);
          setMotionEditorOpen(true);
        }}
        onSeek={setCurrentTimeS}
        onPlayingChange={setIsPlaying}
        onRollCut={(shotIndex, newCutFrame) =>
          runAction("Rolling cut...", async () =>
            applySession(await api.rollCut(project.project_id, shotIndex, newCutFrame))
          )
        }
      />

      <MotionEditorModal
        opened={motionEditorOpen}
        onClose={() => setMotionEditorOpen(false)}
        project={project}
        analyses={analyses}
        selectedShotId={selectedShot?.id ?? null}
        onSelectShot={goToShot}
        onCommitRect={(id, which, rect) => motion.update(id, which === "start" ? { start: rect } : { end: rect })}
        onMode={motion.mode}
        onSwap={motion.swap}
        onNextSuggestion={motion.suggest}
        onEase={(id, ease) => motion.update(id, { ease })}
      />

      {/* Modular AI / Algorithm Config Drawer */}
      <EngineConfigDrawer
        opened={configOpen}
        onClose={() => setConfigOpen(false)}
        registry={registry}
        activeConfig={project.pipeline_config}
        onApply={(profile, overrides, reanalyzeMusic) =>
          runAction("Applying modular algorithm config...", async () =>
            applySession(
              await api.replan(project.project_id, {
                profile,
                overrides,
                reanalyze_music: reanalyzeMusic,
              })
            )
          )
        }
      />

      <MusicTrimModal
        opened={trimOpen}
        onClose={() => setTrimOpen(false)}
        project={project}
        busy={busy}
        onApply={(inS, outS) => {
          setTrimOpen(false);
          runAction("Re-cutting to the selected part of the song...", async () => {
            applySession(await api.replan(pid, { range_in_s: inS, range_out_s: outS }));
            setCurrentTimeS(0);
          });
        }}
      />

      <BusyOverlay message={loadingMessage} progress={busyProgress} />
      {fileDragOver && !busy && (
        <div
          style={{ position: "fixed", inset: 0, zIndex: 9000, pointerEvents: "none", border: "3px dashed #60a5fa" }}
        />
      )}

      {/* Export Modal */}
      <Modal opened={exportOpen} onClose={() => setExportOpen(false)} title="Export Video / DaVinci Resolve">
        <Stack gap="sm">
          {exportRunning && (
            <Alert color="teal" variant="light" p="xs">
              An export is running. You can keep editing; changes apply to the next export.
            </Alert>
          )}
          <TextInput
            label="Output Base Path"
            disabled={exportRunning}
            value={exportOut}
            onChange={(e) => setExportOut(e.currentTarget.value)}
          />
          <Select
            label="DaVinci Resolve Strategy"
            value={resolveMode}
            onChange={(v) => v && setResolveMode(v)}
            data={[
              { value: "fcpxml_a1_pan_rect", label: "Editable FCPXML — Path A1 (Dynamic Zoom pan-rect)" },
              { value: "fcpxml_a2_transform", label: "Editable FCPXML — Path A2 (Keyframed Transform)" },
              { value: "resolve_baked", label: "Exact Baked Clips (ProRes 422 HQ + Timeline)" },
            ]}
          />
          <Group grow>
            <Button onClick={handleExportMp4} disabled={exportRunning} loading={exportRunning}>
              Render MP4 (GPU NVENC)
            </Button>
            <Button variant="light" color="teal" onClick={handleExportResolve} disabled={exportRunning}>
              Export Resolve Package
            </Button>
          </Group>
          {exportStatus && (
            <Stack gap={4}>
              <Progress value={Math.round(exportStatus.progress * 100)} />
              <Text size="xs" c="dimmed">
                {exportStatus.message}
              </Text>
            </Stack>
          )}
        </Stack>
      </Modal>
    </Stack>
    </div>
  );
};
