import React, { useEffect, useState } from "react";
import {
  Alert,
  Button,
  Grid,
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
  Download,
  FilePlus2,
  FolderOpen,
  Music,
  Pause,
  Play,
  Redo2,
  RefreshCw,
  Save,
  Settings2,
  Undo2,
} from "lucide-react";
import { api } from "./api/client";
import { BusyOverlay } from "./common/BusyOverlay";
import { ImportScreen } from "./media/ImportScreen";
import { PhotoBin } from "./media/PhotoBin";
import { fmtTime, MusicTrimModal } from "./music/MusicTrimModal";
import { TransitionPanel } from "./timeline/TransitionPanel";
import { FramingEditor } from "./framing/FramingEditor";
import { MotionEditorModal, type MotionMode } from "./framing/MotionEditorModal";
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

  // First screen: media bin import (photos + song)
  if (!project) {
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
  const shotOfAsset = (assetId: string) => shots.find((s) => s.asset === assetId);
  const songRange = project.music[0]?.range;
  const songTrimmed =
    songRange && project.music_map
      ? songRange.in > 0.05 || songRange.out < project.music_map.duration_s - 0.05
      : false;
  const fit = project.fit_report;
  const fps = project.output.fps[0] / project.output.fps[1];
  const totalDurS = (project.timeline.total_frames || 0) / fps;

  return (
    <Stack gap="sm" p="md" style={{ maxWidth: 1440, margin: "0 auto" }}>
      {/* Top Studio Transport & Style Toolbar */}
      <Group
        justify="space-between"
        style={{ background: "#161a24", padding: "8px 14px", borderRadius: 10, border: "1px solid #262b38" }}
      >
        <Group gap="xs">
          <Button
            size="xs"
            leftSection={isPlaying ? <Pause size={14} /> : <Play size={14} />}
            onClick={() => setIsPlaying(!isPlaying)}
          >
            {isPlaying ? "Pause" : "Play"}
          </Button>
          <Text size="sm" ff="monospace">
            {currentTimeS.toFixed(2)}s / {totalDurS.toFixed(2)}s
          </Text>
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

        <Group gap="xs">
          <Tooltip label="Video format. Changing it re-frames every photo (manual start/end edits are reset).">
            <Select
              size="xs"
              disabled={busy}
              w={92}
              value={project.output.aspect}
              allowDeselect={false}
              onChange={(v) => {
                if (!v || v === project.output.aspect) return;
                const hasManual = shots.some((s) => s.motion.locked);
                if (
                  hasManual &&
                  !window.confirm(
                    `Switch to ${v}? Every photo will be re-framed for the new shape, and your manual start/end edits will be reset (Undo restores them).`
                  )
                )
                  return;
                runAction(`Re-framing for ${v}...`, async () =>
                  applySession(await api.replan(project.project_id, { aspect: v }))
                );
              }}
              data={OUTPUT_FORMATS.map((f) => ({ value: f.aspect, label: f.aspect }))}
            />
          </Tooltip>
          <Select
            size="xs"
            disabled={busy}
            w={125}
            value={project.style.pace}
            onChange={(v) =>
              v &&
              runAction("Re-planning pace...", async () =>
                applySession(await api.replan(project.project_id, { pace: v as PaceMode }))
              )
            }
            data={[
              { value: "auto", label: "Pace: Auto" },
              { value: "relaxed", label: "Pace: Relaxed" },
              { value: "balanced", label: "Pace: Balanced" },
              { value: "energetic", label: "Pace: Energetic" },
            ]}
          />
          <Select
            size="xs"
            disabled={busy}
            w={140}
            value={project.style.movement}
            onChange={(v) =>
              v &&
              runAction("Re-planning movement...", async () =>
                applySession(await api.replan(project.project_id, { movement: v as MovementStyle }))
              )
            }
            data={[
              { value: "subtle", label: "Move: Subtle" },
              { value: "normal", label: "Move: Normal" },
              { value: "dramatic", label: "Move: Dramatic" },
            ]}
          />
          <Select
            size="xs"
            disabled={busy}
            w={140}
            value={project.style.transitions}
            onChange={(v) =>
              v &&
              runAction("Re-planning transitions...", async () =>
                applySession(await api.replan(project.project_id, { transitions: v as TransitionStyle }))
              )
            }
            data={[
              { value: "smooth", label: "Trans: Smooth" },
              { value: "mixed", label: "Trans: Mixed" },
              { value: "punchy", label: "Trans: Punchy" },
              { value: "cuts_only", label: "Trans: Cuts Only" },
            ]}
          />
          <Button
            size="xs"
            variant="light"
            leftSection={<RefreshCw size={13} />}
            disabled={busy}
            onClick={() =>
              runAction("Re-planning with new seed...", async () =>
                applySession(await api.replan(project.project_id, { seed: project.style.seed + 1 }))
              )
            }
          >
            Re-plan
          </Button>
          <Tooltip label="Choose which part of the song to use">
            <Button
              size="xs"
              variant={songTrimmed ? "filled" : "light"}
              color="grape"
              leftSection={<Music size={13} />}
              disabled={busy}
              onClick={() => setTrimOpen(true)}
            >
              {songRange ? `Song ${fmtTime(songRange.in)}–${fmtTime(songRange.out)}` : "Song"}
            </Button>
          </Tooltip>
          <Button
            size="xs"
            variant="outline"
            leftSection={<Settings2 size={13} />}
            disabled={busy}
            onClick={() => setConfigOpen(true)}
          >
            Algorithms & AI
          </Button>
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
      </Group>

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

      {/* Fit Advisor Meter Bar */}
      {fit && (
        <Alert
          color={fit.state === "good" ? "teal" : "yellow"}
          variant="light"
          p="xs"
          title={`Fit Advisor (${fit.state.replace("_", " ").toUpperCase()})`}
        >
          <Group justify="space-between" gap="xs">
            <Text size="xs">{fit.message}</Text>
            <Group gap={6}>
              {fit.fixes.map((fix) => (
                <Button
                  key={fix.id}
                  size="compact-xs"
                  variant="light"
                  onClick={() =>
                    runAction(fix.label, async () =>
                      applySession(await api.applyFitFix(project.project_id, fix.id))
                    )
                  }
                >
                  {fix.label}
                </Button>
              ))}
            </Group>
          </Group>
        </Alert>
      )}

      {/* Studio Preview + Framing Editor */}
      <Grid gutter="sm">
        <Grid.Col span={{ base: 12, md: 7 }}>
          <WebGLPreview project={project} currentTimeS={currentTimeS} />
        </Grid.Col>
        <Grid.Col span={{ base: 12, md: 5 }}>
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
            />
          )}
          {selectedShot && (
            <div style={{ background: "#161a24", padding: 12, borderRadius: 10, border: "1px solid #262b38", marginTop: 8 }}>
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
        </Grid.Col>
      </Grid>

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
  );
};
