import React, { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { ActionIcon, Badge, Button, Group, Stack, Text, Tooltip } from "@mantine/core";
import { Pause, Play, ZoomIn, ZoomOut } from "lucide-react";
import { api } from "../api/client";
import type { ProjectDocument, Shot } from "../types";
import {
  centerOn,
  clampView,
  fmtRuler,
  follow,
  fracToT,
  fullView,
  panBy,
  rulerStep,
  tToFrac,
  type View,
  ZOOM_STEP,
  zoomAt,
  zoomOf,
} from "./viewport";

const SECTION_COLORS: Record<string, string> = {
  intro: "#334155",
  verse: "#2563eb",
  chorus: "#e11d48",
  bridge: "#7c3aed",
  outro: "#475569",
};

/** Must match roll_edit_cut(min_shot_frames) in engine/beatframe/core/commands.py */
const MIN_SHOT_FRAMES = 12;
/** A dragged cut snaps to a beat within this many pixels (Alt = no snap). */
const SNAP_PX = 10;
/** Waveform peak pyramid: max |sample| per block of this many samples. */
const PEAK_BLOCK = 256;

const RULER_H = 18;
const SECTION_H = 18;
const MUSIC_H = 74; // intensity ribbon (14) + waveform
const INTENSITY_H = 14;
const SHOT_H = 54;

interface Props {
  project: ProjectDocument;
  selectedShotId: string | null;
  currentTimeS: number;
  isPlaying: boolean;
  onSelectShot: (id: string) => void;
  onOpenShot?: (id: string) => void;
  onSeek: (timeS: number) => void;
  onPlayingChange: (playing: boolean) => void;
  onRollCut: (shotIndex: number, newCutFrame: number) => void;
}

interface Peaks {
  rate: number;
  samples: Float32Array; // mono
  blocks: Float32Array; // max |x| per PEAK_BLOCK samples
}

async function decodePeaks(url: string): Promise<Peaks> {
  const buf = await (await fetch(url)).arrayBuffer();
  const ctx = new AudioContext();
  try {
    const audio = await ctx.decodeAudioData(buf);
    const n = audio.length;
    const samples = new Float32Array(n);
    for (let c = 0; c < audio.numberOfChannels; c++) {
      const ch = audio.getChannelData(c);
      for (let i = 0; i < n; i++) samples[i] += ch[i] / audio.numberOfChannels;
    }
    const blocks = new Float32Array(Math.ceil(n / PEAK_BLOCK));
    for (let b = 0; b < blocks.length; b++) {
      let m = 0;
      const end = Math.min(n, (b + 1) * PEAK_BLOCK);
      for (let i = b * PEAK_BLOCK; i < end; i++) {
        const a = Math.abs(samples[i]);
        if (a > m) m = a;
      }
      blocks[b] = m;
    }
    let max = 0;
    for (const v of blocks) if (v > max) max = v;
    if (max > 0) for (let b = 0; b < blocks.length; b++) blocks[b] /= max; // normalize
    return { rate: audio.sampleRate, samples: samples.map((x) => x / (max || 1)), blocks };
  } finally {
    void ctx.close();
  }
}

export const StudioTimeline: React.FC<Props> = ({
  project,
  selectedShotId,
  currentTimeS,
  isPlaying,
  onSelectShot,
  onOpenShot,
  onSeek,
  onPlayingChange,
  onRollCut,
}) => {
  const audioRef = useRef<HTMLAudioElement | null>(null);
  const bodyRef = useRef<HTMLDivElement | null>(null);
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const scrollRef = useRef<HTMLDivElement | null>(null);

  const musicMap = project.music_map;
  const track = project.music[0];
  const fps = project.output.fps[0] / project.output.fps[1];
  const totalFrames = project.timeline.total_frames || 1;
  const totalDurS = totalFrames / fps;
  const rangeIn = track?.range.in ?? 0;
  const shots = project.timeline.shots;

  const [view, setViewRaw] = useState<View>(() => fullView(totalDurS));
  const viewRef = useRef(view);
  viewRef.current = view;
  const setView = useCallback(
    (next: View | ((v: View) => View)) =>
      setViewRaw((v) => clampView(typeof next === "function" ? next(v) : next, totalDurS)),
    [totalDurS]
  );
  const [widthPx, setWidthPx] = useState(1000);
  const [peaks, setPeaks] = useState<Peaks | null>(null);
  const [drag, setDrag] = useState<{ idx: number; frame: number; snapped: boolean } | null>(null);
  const zoom = zoomOf(view, totalDurS);

  // Re-plans / song trims change the length: keep the window, just clamp it
  useEffect(() => setView((v) => v), [totalDurS, setView]);

  // ---- audio playback (a plain <audio>; the waveform is drawn by us so it shares the zoom)
  const audioUrl = api.audioUrl(project);
  useEffect(() => {
    let alive = true;
    setPeaks(null);
    decodePeaks(audioUrl)
      .then((p) => alive && setPeaks(p))
      .catch(() => alive && setPeaks(null));
    return () => {
      alive = false;
    };
  }, [audioUrl]);

  // Another song (changed, or undone): stop playing the old one and show the whole new one
  const shownAudio = useRef(audioUrl);
  useEffect(() => {
    if (shownAudio.current === audioUrl) return;
    shownAudio.current = audioUrl;
    onPlayingChange(false);
    setView(fullView(totalDurS));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [audioUrl]);

  useEffect(() => {
    const a = audioRef.current;
    if (!a) return;
    if (isPlaying) {
      a.currentTime = rangeIn + currentTimeS;
      void a.play().catch(() => onPlayingChange(false));
      let raf = 0;
      const tick = () => {
        const t = a.currentTime - rangeIn;
        if (t >= totalDurS || a.ended) {
          a.pause();
          onSeek(Math.min(t, totalDurS));
          onPlayingChange(false);
          return;
        }
        onSeek(Math.max(0, t));
        raf = requestAnimationFrame(tick);
      };
      raf = requestAnimationFrame(tick);
      return () => cancelAnimationFrame(raf);
    }
    a.pause();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [isPlaying]);

  // Keep the playhead on screen (playback, shot selection from the bin / preview)
  useEffect(() => {
    setView((v) => follow(v, totalDurS, currentTimeS));
  }, [currentTimeS, totalDurS, setView]);

  // ---- width tracking
  useLayoutEffect(() => {
    const el = bodyRef.current;
    if (!el) return;
    const ro = new ResizeObserver(() => setWidthPx(Math.max(1, el.clientWidth)));
    ro.observe(el);
    setWidthPx(Math.max(1, el.clientWidth));
    return () => ro.disconnect();
  }, []);

  // ---- wheel: zoom at cursor; Shift+wheel / horizontal wheel pans (non-passive to stop page scroll)
  useEffect(() => {
    const el = bodyRef.current;
    if (!el) return;
    const onWheel = (e: WheelEvent) => {
      e.preventDefault();
      const v = viewRef.current;
      const horizontal = Math.abs(e.deltaX) > Math.abs(e.deltaY);
      if (e.shiftKey || horizontal) {
        const d = horizontal ? e.deltaX : e.deltaY;
        setView(panBy(v, totalDurS, (d / el.clientWidth) * v.span));
        return;
      }
      const rect = el.getBoundingClientRect();
      const frac = (e.clientX - rect.left) / Math.max(1, rect.width);
      const factor = Math.pow(ZOOM_STEP, -e.deltaY / 100);
      setView(zoomAt(v, totalDurS, factor, frac));
    };
    el.addEventListener("wheel", onWheel, { passive: false });
    return () => el.removeEventListener("wheel", onWheel);
  }, [totalDurS, setView]);

  useEffect(() => {
    const el = scrollRef.current;
    if (!el) return;
    const onWheel = (e: WheelEvent) => {
      e.preventDefault();
      const v = viewRef.current;
      const d = Math.abs(e.deltaX) > Math.abs(e.deltaY) ? e.deltaX : e.deltaY;
      setView(panBy(v, totalDurS, (d / el.clientWidth) * v.span));
    };
    el.addEventListener("wheel", onWheel, { passive: false });
    return () => el.removeEventListener("wheel", onWheel);
  }, [totalDurS, setView]);

  const zoomButton = (factor: number) => {
    const v = viewRef.current;
    const ph = tToFrac(v, currentTimeS);
    setView(zoomAt(v, totalDurS, factor, ph >= 0 && ph <= 1 ? ph : 0.5));
  };

  // ---- canvas: intensity ribbon, waveform, beat grid
  useEffect(() => {
    const cv = canvasRef.current;
    if (!cv) return;
    const dpr = window.devicePixelRatio || 1;
    const W = widthPx;
    cv.width = Math.round(W * dpr);
    cv.height = Math.round(MUSIC_H * dpr);
    const g = cv.getContext("2d");
    if (!g) return;
    g.setTransform(dpr, 0, 0, dpr, 0, 0);
    g.clearRect(0, 0, W, MUSIC_H);
    g.fillStyle = "#0f131c";
    g.fillRect(0, 0, W, MUSIC_H);
    const xOf = (t: number) => tToFrac(view, t) * W;
    const pxPerS = W / view.span;

    // Intensity ribbon (wav-time samples)
    if (musicMap && musicMap.intensity_values.length) {
      const ts = musicMap.intensity_times;
      const vs = musicMap.intensity_values;
      for (let i = 0; i < vs.length; i++) {
        const t0 = (ts[i] ?? (i / vs.length) * musicMap.duration_s) - rangeIn;
        const t1 = (ts[i + 1] ?? musicMap.duration_s) - rangeIn;
        if (t1 < view.start || t0 > view.start + view.span) continue;
        const v = vs[i];
        g.fillStyle = v >= 0.7 ? "#f43f5e" : v >= 0.35 ? "#f59e0b" : "#38bdf8";
        g.globalAlpha = 0.85;
        const h = Math.max(3, v * (INTENSITY_H - 2));
        g.fillRect(xOf(t0), INTENSITY_H - h, Math.max(1, xOf(t1) - xOf(t0) - 0.5), h);
      }
      g.globalAlpha = 1;
    }

    // Beat grid (downbeats always when bars are > 8 px apart; every beat when > 6 px apart)
    const waveTop = INTENSITY_H + 2;
    const waveH = MUSIC_H - waveTop;
    if (musicMap && musicMap.beats.length > 1) {
      const beatPx = (60 / musicMap.tempo_bpm) * pxPerS;
      for (const b of musicMap.beats) {
        const t = b.t - rangeIn;
        if (t < view.start || t > view.start + view.span) continue;
        const down = b.pos === 1;
        if (!down && beatPx < 6) continue;
        if (down && beatPx * musicMap.meter < 8) continue;
        g.fillStyle = down ? "rgba(250,204,21,0.35)" : "rgba(148,163,184,0.18)";
        g.fillRect(Math.round(xOf(t)), waveTop, 1, waveH);
      }
    }

    // Waveform: min/max envelope per pixel column
    if (peaks) {
      const mid = waveTop + waveH / 2;
      const amp = waveH / 2 - 2;
      const sPerPx = (view.span / W) * peaks.rate;
      g.fillStyle = "#4f6d9a";
      for (let x = 0; x < W; x++) {
        const s0 = Math.floor((rangeIn + view.start) * peaks.rate + x * sPerPx);
        const s1 = Math.max(s0 + 1, Math.floor(s0 + sPerPx));
        if (s1 <= 0 || s0 >= peaks.samples.length) continue;
        let m = 0;
        if (sPerPx >= PEAK_BLOCK) {
          const b1 = Math.min(peaks.blocks.length, Math.ceil(s1 / PEAK_BLOCK));
          for (let b = Math.max(0, Math.floor(s0 / PEAK_BLOCK)); b < b1; b++) {
            if (peaks.blocks[b] > m) m = peaks.blocks[b];
          }
        } else {
          const e = Math.min(peaks.samples.length, s1);
          for (let i = Math.max(0, s0); i < e; i++) {
            const a = Math.abs(peaks.samples[i]);
            if (a > m) m = a;
          }
        }
        const h = Math.max(1, m * amp);
        g.fillRect(x, mid - h, 1, h * 2);
      }
    } else {
      g.fillStyle = "#64748b";
      g.font = "11px sans-serif";
      g.fillText("Loading waveform…", 8, waveTop + waveH / 2 + 4);
    }
  }, [view, widthPx, peaks, musicMap, rangeIn]);

  // ---- seeking by click / scrub on ruler + music rows
  const seekAtClientX = (clientX: number) => {
    const el = bodyRef.current;
    if (!el) return;
    const rect = el.getBoundingClientRect();
    const t = Math.max(0, Math.min(totalDurS, fracToT(viewRef.current, (clientX - rect.left) / rect.width)));
    onSeek(t);
    if (audioRef.current) audioRef.current.currentTime = rangeIn + t;
  };
  const startScrub = (e: React.MouseEvent) => {
    if (e.button !== 0) return;
    seekAtClientX(e.clientX);
    const move = (ev: MouseEvent) => seekAtClientX(ev.clientX);
    const up = () => {
      window.removeEventListener("mousemove", move);
      window.removeEventListener("mouseup", up);
    };
    window.addEventListener("mousemove", move);
    window.addEventListener("mouseup", up);
  };

  // ---- roll-edit cut drag with live preview, beat snap and edge auto-scroll
  const beatFrames = useMemo(
    () => (musicMap?.beats ?? []).map((b) => Math.round((b.t - rangeIn) * fps)),
    [musicMap, rangeIn, fps]
  );
  const frameAtClientX = (clientX: number, idx: number, alt: boolean) => {
    const el = bodyRef.current!;
    const rect = el.getBoundingClientRect();
    const v = viewRef.current;
    const frac = (clientX - rect.left) / Math.max(1, rect.width);
    let frame = Math.round(fracToT(v, frac) * fps);
    let snapped = false;
    if (!alt && beatFrames.length) {
      const tol = (SNAP_PX / rect.width) * v.span * fps;
      let best = frame;
      let bestD = Infinity;
      for (const bf of beatFrames) {
        const d = Math.abs(bf - frame);
        if (d < bestD) {
          bestD = d;
          best = bf;
        }
      }
      if (bestD <= tol) {
        frame = best;
        snapped = true;
      }
    }
    const lo = shots[idx].in_frame + MIN_SHOT_FRAMES;
    const hi = shots[idx + 1].out_frame - MIN_SHOT_FRAMES;
    return { frame: Math.max(lo, Math.min(hi, frame)), snapped, frac };
  };
  const handleCutDrag = (idx: number, e: React.MouseEvent) => {
    e.stopPropagation();
    e.preventDefault();
    const original = shots[idx].out_frame;
    setDrag({ idx, frame: original, snapped: false });
    let last = original;
    const move = (ev: MouseEvent) => {
      const r = frameAtClientX(ev.clientX, idx, ev.altKey);
      // Near the edges of a zoomed view, scroll so the cut can travel off-screen
      if (r.frac < 0.03) setView((v) => panBy(v, totalDurS, -v.span * 0.02));
      else if (r.frac > 0.97) setView((v) => panBy(v, totalDurS, v.span * 0.02));
      last = r.frame;
      setDrag({ idx, frame: r.frame, snapped: r.snapped });
    };
    const up = (ev: MouseEvent) => {
      window.removeEventListener("mousemove", move);
      window.removeEventListener("mouseup", up);
      const r = frameAtClientX(ev.clientX, idx, ev.altKey);
      last = r.frame;
      setDrag(null);
      if (last !== original) onRollCut(idx, last);
    };
    window.addEventListener("mousemove", move);
    window.addEventListener("mouseup", up);
  };

  // ---- scrollbar: drag thumb, click track to jump
  const startThumbDrag = (e: React.MouseEvent, fromStart?: number) => {
    e.stopPropagation();
    e.preventDefault();
    const el = scrollRef.current;
    if (!el) return;
    const x0 = e.clientX;
    const s0 = fromStart ?? viewRef.current.start;
    const move = (ev: MouseEvent) =>
      setView((v) => ({ ...v, start: s0 + ((ev.clientX - x0) / el.clientWidth) * totalDurS }));
    const up = () => {
      window.removeEventListener("mousemove", move);
      window.removeEventListener("mouseup", up);
    };
    window.addEventListener("mousemove", move);
    window.addEventListener("mouseup", up);
  };
  const jumpTrack = (e: React.MouseEvent) => {
    const el = scrollRef.current;
    if (!el) return;
    const rect = el.getBoundingClientRect();
    const next = centerOn(viewRef.current, totalDurS, ((e.clientX - rect.left) / rect.width) * totalDurS);
    setView(next);
    startThumbDrag(e, next.start);
  };

  // ---- layout helpers
  const pct = (t: number) => `${tToFrac(view, t) * 100}%`;
  const visible = (t0: number, t1: number) => t1 >= view.start && t0 <= view.start + view.span;
  const step = rulerStep(view, widthPx);
  const ticks: number[] = [];
  for (let t = Math.ceil(view.start / step) * step; t <= view.start + view.span + 1e-6; t += step) {
    ticks.push(Math.round(t * 1000) / 1000);
  }
  const playheadFrac = tToFrac(view, currentTimeS);
  const pxPerS = widthPx / view.span;

  return (
    <Stack
      gap={6}
      style={{
        background: "#161a24",
        padding: 12,
        borderRadius: 10,
        border: "1px solid #262b38",
        userSelect: "none",
      }}
    >
      <audio ref={audioRef} src={audioUrl} preload="auto" />
      <Group justify="space-between" wrap="nowrap">
        <Group gap="xs">
          {/* Play/pause right next to the playhead, so seeking here never needs a scroll to the toolbar */}
          <Tooltip label={isPlaying ? "Pause (Space)" : "Play from the playhead (Space)"}>
            <ActionIcon
              size="sm"
              variant="filled"
              aria-label={isPlaying ? "Pause" : "Play"}
              onClick={() => onPlayingChange(!isPlaying)}
            >
              {isPlaying ? <Pause size={14} /> : <Play size={14} />}
            </ActionIcon>
          </Tooltip>
          <Text fw={600} size="xs" tt="uppercase" c="dimmed">
            Music Timeline
          </Text>
          {musicMap && (
            <>
              <Badge size="xs" variant="light" color="blue">
                {musicMap.tempo_bpm.toFixed(1)} BPM · {musicMap.meter}/4
              </Badge>
              <Badge size="xs" variant="light" color={musicMap.mode === "beat" ? "teal" : "grape"}>
                {musicMap.mode.toUpperCase()} MODE (clarity {(musicMap.clarity * 100).toFixed(0)}%)
              </Badge>
              <Badge size="xs" variant="outline" color="gray">
                I_glob {musicMap.I_glob.toFixed(2)} · {musicMap.lufs.toFixed(1)} LUFS
              </Badge>
            </>
          )}
        </Group>
        <Group gap={6} wrap="nowrap">
          <Tooltip label="Zoom out (−)">
            <ActionIcon size="sm" variant="light" disabled={zoom <= 1.001} onClick={() => zoomButton(1 / ZOOM_STEP)}>
              <ZoomOut size={14} />
            </ActionIcon>
          </Tooltip>
          <Text size="xs" ff="monospace" w={44} ta="center">
            {zoom < 9.95 ? zoom.toFixed(1) : Math.round(zoom)}×
          </Text>
          <Tooltip label="Zoom in (+)">
            <ActionIcon
              size="sm"
              variant="light"
              disabled={view.span <= 2.001}
              onClick={() => zoomButton(ZOOM_STEP)}
            >
              <ZoomIn size={14} />
            </ActionIcon>
          </Tooltip>
          <Button size="compact-xs" variant="subtle" disabled={zoom <= 1.001} onClick={() => setView(fullView(totalDurS))}>
            Fit
          </Button>
        </Group>
      </Group>

      {/* All rows share one zoomable time axis */}
      <div ref={bodyRef} style={{ position: "relative", overflow: "hidden" }}>
        {/* Ruler */}
        <div
          onMouseDown={startScrub}
          style={{ position: "relative", height: RULER_H, cursor: "text", borderBottom: "1px solid #262b38" }}
        >
          {ticks.map((t) => (
            <div key={t} style={{ position: "absolute", left: pct(t), top: 0, bottom: 0 }}>
              <div style={{ width: 1, height: 5, background: "#475569", position: "absolute", bottom: 0 }} />
              <span style={{ position: "absolute", left: 3, top: 1, fontSize: 10, color: "#94a3b8", whiteSpace: "nowrap" }}>
                {fmtRuler(t, step)}
              </span>
            </div>
          ))}
        </div>

        {/* Sections (song time -> timeline time) */}
        {musicMap && musicMap.sections.length > 0 && (
          <div style={{ position: "relative", height: SECTION_H, marginTop: 3 }}>
            {musicMap.sections.map((sec, idx) => {
              const t0 = sec.start - rangeIn;
              const t1 = sec.end - rangeIn;
              if (!visible(t0, t1)) return null;
              const wPx = (t1 - t0) * pxPerS;
              return (
                <Tooltip key={idx} label={`${sec.label} (intensity ${sec.I.toFixed(2)})`}>
                  <div
                    onMouseDown={startScrub}
                    style={{
                      position: "absolute",
                      left: pct(t0),
                      width: `calc(${((t1 - t0) / view.span) * 100}% - 1px)`,
                      top: 0,
                      bottom: 0,
                      borderRadius: 3,
                      background: SECTION_COLORS[sec.label] ?? "#3b82f6",
                      fontSize: 10,
                      fontWeight: 700,
                      textTransform: "uppercase",
                      display: "flex",
                      alignItems: "center",
                      justifyContent: "center",
                      color: "#fff",
                      overflow: "hidden",
                      whiteSpace: "nowrap",
                    }}
                  >
                    {wPx > 36 ? sec.label : ""}
                  </div>
                </Tooltip>
              );
            })}
          </div>
        )}

        {/* Intensity + waveform + beat grid */}
        <canvas
          ref={canvasRef}
          onMouseDown={startScrub}
          style={{ display: "block", width: "100%", height: MUSIC_H, marginTop: 3, borderRadius: 6, cursor: "text" }}
        />

        {/* Shot blocks + roll-edit cut handles */}
        <div
          style={{
            position: "relative",
            height: SHOT_H,
            marginTop: 4,
            background: "#0b0e14",
            borderRadius: 6,
            overflow: "hidden",
            border: "1px solid #262b38",
          }}
        >
          {shots.map((shot: Shot, idx: number) => {
            const inF = drag && drag.idx + 1 === idx ? drag.frame : shot.in_frame;
            const outF = drag && drag.idx === idx ? drag.frame : shot.out_frame;
            const t0 = inF / fps;
            const t1 = outF / fps;
            const hasCut = idx < shots.length - 1;
            if (!visible(t0, t1)) return null;
            const selected = shot.id === selectedShotId;
            const wPx = (t1 - t0) * pxPerS;
            const durS = (t1 - t0).toFixed(wPx > 70 && zoom > 3 ? 2 : 1);
            return (
              <React.Fragment key={shot.id}>
                <Tooltip label={`${shot.id}: ${durS}s · ${shot.section_label} · ${shot.anchor.level} · ${shot.transition_in.type}`}>
                  <div
                    onDoubleClick={() => onOpenShot?.(shot.id)}
                    onClick={() => {
                      onSelectShot(shot.id);
                      const t = shot.in_frame / fps;
                      onSeek(t);
                      if (audioRef.current) audioRef.current.currentTime = rangeIn + t;
                    }}
                    style={{
                      position: "absolute",
                      left: pct(t0),
                      width: `calc(${((t1 - t0) / view.span) * 100}% - 2px)`,
                      top: 3,
                      bottom: 3,
                      borderRadius: 5,
                      background: selected ? "#1d4ed8" : "#1e293b",
                      border: selected ? "2px solid #60a5fa" : "1px solid #334155",
                      cursor: "pointer",
                      display: "flex",
                      flexDirection: "column",
                      justifyContent: "space-between",
                      padding: wPx > 24 ? "3px 5px" : 0,
                      overflow: "hidden",
                    }}
                  >
                    {wPx > 24 && (
                      <>
                        <Text size="10px" fw={700} c="white" truncate>
                          {shot.id} {shot.motion.locked ? "🔒" : ""}
                        </Text>
                        <Text size="10px" c="gray.3" truncate>
                          {durS}s
                        </Text>
                      </>
                    )}
                  </div>
                </Tooltip>

                {hasCut && (
                  <div
                    onMouseDown={(ev) => handleCutDrag(idx, ev)}
                    title="Drag to roll-edit cut"
                    style={{
                      position: "absolute",
                      left: `calc(${pct(t1)} - 6px)`,
                      top: 0,
                      bottom: 0,
                      width: 12,
                      cursor: "col-resize",
                      display: "flex",
                      alignItems: "center",
                      justifyContent: "center",
                      zIndex: 5,
                    }}
                  >
                    <div
                      style={{
                        width: 6,
                        height: 18,
                        borderRadius: 2,
                        background:
                          drag?.idx === idx
                            ? "#facc15"
                            : shots[idx + 1].transition_in.type === "cut"
                              ? "#94a3b8"
                              : "#f59e0b",
                        boxShadow: shot.cut_locked ? "0 0 0 1px #e2e8f0" : undefined,
                      }}
                    />
                  </div>
                )}
              </React.Fragment>
            );
          })}
        </div>

        {/* Live cut position while dragging (spans all rows) */}
        {drag && (
          <div
            style={{
              position: "absolute",
              left: pct(drag.frame / fps),
              top: 0,
              bottom: 0,
              width: 1,
              background: drag.snapped ? "#facc15" : "#f8fafc",
              pointerEvents: "none",
              zIndex: 11,
            }}
          >
            <span
              style={{
                position: "absolute",
                top: RULER_H + 2,
                left: 4,
                fontSize: 10,
                fontFamily: "monospace",
                background: "#0b0e14",
                color: drag.snapped ? "#facc15" : "#f8fafc",
                padding: "0 3px",
                borderRadius: 3,
                whiteSpace: "nowrap",
              }}
            >
              {(drag.frame / fps).toFixed(2)}s · f{drag.frame}
              {drag.snapped ? " · beat" : ""}
            </span>
          </div>
        )}

        {/* Playhead across all rows */}
        {playheadFrac >= 0 && playheadFrac <= 1 && (
          <div
            style={{
              position: "absolute",
              left: `${playheadFrac * 100}%`,
              top: 0,
              bottom: 0,
              width: 2,
              background: "#facc15",
              pointerEvents: "none",
              zIndex: 10,
            }}
          />
        )}
      </div>

      {/* Position scrollbar with a whole-song overview */}
      <div
        ref={scrollRef}
        onMouseDown={jumpTrack}
        title="Drag to scroll the zoomed timeline; click to jump"
        style={{
          position: "relative",
          height: 16,
          background: "#0b0e14",
          borderRadius: 8,
          border: "1px solid #262b38",
          overflow: "hidden",
          cursor: zoom > 1.001 ? "pointer" : "default",
        }}
      >
        {musicMap?.sections.map((sec, idx) => {
          const t0 = Math.max(0, sec.start - rangeIn);
          const t1 = Math.min(totalDurS, sec.end - rangeIn);
          if (t1 <= t0) return null;
          return (
            <div
              key={idx}
              style={{
                position: "absolute",
                left: `${(t0 / totalDurS) * 100}%`,
                width: `${((t1 - t0) / totalDurS) * 100}%`,
                top: 5,
                height: 5,
                background: SECTION_COLORS[sec.label] ?? "#3b82f6",
                opacity: 0.6,
              }}
            />
          );
        })}
        {selectedShotId &&
          (() => {
            const s = shots.find((x) => x.id === selectedShotId);
            return s ? (
              <div
                style={{
                  position: "absolute",
                  left: `${(s.in_frame / totalFrames) * 100}%`,
                  width: `max(2px, ${((s.out_frame - s.in_frame) / totalFrames) * 100}%)`,
                  top: 2,
                  bottom: 2,
                  background: "#60a5fa",
                  opacity: 0.8,
                }}
              />
            ) : null;
          })()}
        <div
          style={{
            position: "absolute",
            left: `${(currentTimeS / totalDurS) * 100}%`,
            top: 0,
            bottom: 0,
            width: 2,
            background: "#facc15",
            pointerEvents: "none",
          }}
        />
        {zoom > 1.001 && (
          <div
            onMouseDown={(e) => startThumbDrag(e)}
            style={{
              position: "absolute",
              left: `${(view.start / totalDurS) * 100}%`,
              width: `max(18px, ${(view.span / totalDurS) * 100}%)`,
              top: 1,
              bottom: 1,
              borderRadius: 6,
              background: "rgba(148,163,184,0.25)",
              border: "1px solid rgba(226,232,240,0.7)",
              cursor: "grab",
            }}
          />
        )}
      </div>
    </Stack>
  );
};
