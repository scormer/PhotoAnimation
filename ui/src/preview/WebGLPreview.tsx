import React, { useEffect, useRef, useState } from "react";
import * as twgl from "twgl.js";
import { ActionIcon, Tooltip } from "@mantine/core";
import { Maximize } from "lucide-react";
import { api } from "../api/client";
import type { EaseType, ProjectDocument, Shot, TransitionType } from "../types";

const TRANS_CODE: Record<TransitionType, number> = {
  cut: 0,
  dissolve: 1,
  dip_black: 2,
  dip_white: 3,
  flash: 4,
  wipe_left: 5,
  wipe_right: 6,
  push_left: 7,
  push_right: 8,
  zoom_through: 9,
  iris: 10,
};

export function applyEase(u: number, ease: EaseType): number {
  const t = Math.max(0, Math.min(1, u));
  if (ease === "ease_in") return t * t;
  if (ease === "ease_out") return 1 - (1 - t) * (1 - t);
  if (ease === "ease_in_out") return 3 * t * t - 2 * t * t * t;
  return t;
}

export function interpolateRect(
  start: [number, number, number, number],
  end: [number, number, number, number],
  u: number,
  ease: EaseType
): [number, number, number, number] {
  const t = applyEase(u, ease);
  return [
    start[0] + (end[0] - start[0]) * t,
    start[1] + (end[1] - start[1]) * t,
    start[2] + (end[2] - start[2]) * t,
    start[3] + (end[3] - start[3]) * t,
  ];
}

function transitionWindow(shot: Shot): [number, number] {
  const L = shot.transition_in.frames;
  if (L <= 0 || shot.transition_in.type === "cut") return [shot.in_frame, shot.in_frame];
  if (shot.transition_in.anchor === "end_on_beat") return [shot.in_frame - L, shot.in_frame];
  if (shot.transition_in.anchor === "start_on_beat") return [shot.in_frame, shot.in_frame + L];
  const half = Math.floor(L / 2);
  return [shot.in_frame - half, shot.in_frame - half + L];
}

interface Props {
  project: ProjectDocument;
  currentTimeS: number;
  /** Height budget in the studio layout (px); the preview keeps its aspect inside it. */
  maxHeightPx?: number;
  /** Cover the whole window (the same canvas, so nothing reloads). */
  fullscreen?: boolean;
  onToggleFullscreen?: () => void;
  /** Controls drawn over the picture in full-screen mode. */
  overlay?: React.ReactNode;
}

export const WebGLPreview: React.FC<Props> = ({
  project,
  currentTimeS,
  maxHeightPx,
  fullscreen = false,
  onToggleFullscreen,
  overlay,
}) => {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  // Bumped when a photo texture finishes loading, so a paused preview redraws instead of staying black
  const [texturesLoaded, setTexturesLoaded] = useState(0);
  const glStateRef = useRef<{
    gl: WebGL2RenderingContext;
    programInfo: twgl.ProgramInfo;
    bufferInfo: twgl.BufferInfo;
    textures: Map<string, WebGLTexture>;
    loading: Set<string>;
  } | null>(null);

  // Initialize WebGL2 + fetch exact shared GLSL shaders from engine
  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const gl = canvas.getContext("webgl2", { antialias: true, preserveDrawingBuffer: true });
    if (!gl) return;

    let cancelled = false;
    api.shaders().then(({ vertex, fragment }) => {
      if (cancelled) return;
      const programInfo = twgl.createProgramInfo(gl, [vertex, fragment]);
      const bufferInfo = twgl.createBufferInfoFromArrays(gl, {
        in_pos: { numComponents: 2, data: [-1, -1, 1, -1, -1, 1, 1, 1] },
      });
      glStateRef.current = {
        gl,
        programInfo,
        bufferInfo,
        textures: new Map(),
        loading: new Set(),
      };
      setTexturesLoaded((n) => n + 1); // first draw once the shaders are ready
    });

    return () => {
      cancelled = true;
      const st = glStateRef.current;
      if (st) {
        st.textures.forEach((tex) => st.gl.deleteTexture(tex));
        glStateRef.current = null;
      }
    };
  }, []);

  // Render current frame whenever time or project updates
  useEffect(() => {
    const st = glStateRef.current;
    if (!st) return;
    const shots = project.timeline.shots;
    if (!shots.length) return;

    const { gl, programInfo, bufferInfo, textures, loading } = st;
    const fps = project.output.fps[0] / project.output.fps[1];
    const totalFrames = project.timeline.total_frames || shots[shots.length - 1].out_frame;
    const frame = Math.max(0, Math.min(totalFrames - 1, Math.round(currentTimeS * fps)));

    const ensureTex = (assetId: string): WebGLTexture | null => {
      const key = `${project.project_id}:${assetId}`;
      const existing = textures.get(key);
      if (existing) return existing;
      if (!loading.has(key)) {
        loading.add(key);
        const img = new Image();
        img.crossOrigin = "anonymous";
        img.onload = () => {
          const tex = gl.createTexture();
          if (!tex) return;
          gl.bindTexture(gl.TEXTURE_2D, tex);
          gl.pixelStorei(gl.UNPACK_FLIP_Y_WEBGL, 0);
          gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, img);
          gl.generateMipmap(gl.TEXTURE_2D);
          gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR_MIPMAP_LINEAR);
          gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
          gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
          gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
          textures.set(key, tex);
          loading.delete(key);
          setTexturesLoaded((n) => n + 1);
        };
        img.src = api.proxyUrl(project.project_id, assetId);
      }
      return null;
    };

    let idx = shots.findIndex((s) => frame >= s.in_frame && frame < s.out_frame);
    if (idx < 0) idx = shots.length - 1;

    // Preload neighbors for smooth scrubbing
    if (idx + 1 < shots.length) ensureTex(shots[idx + 1].asset);
    if (idx - 1 >= 0) ensureTex(shots[idx - 1].asset);

    let activeTrans: { ia: number; ib: number; p: number; type: TransitionType } | null = null;
    for (const cand of [idx, idx + 1]) {
      if (cand > 0 && cand < shots.length) {
        const [w0, w1] = transitionWindow(shots[cand]);
        if (frame >= w0 && frame < w1) {
          activeTrans = {
            ia: cand - 1,
            ib: cand,
            p: (frame - w0 + 0.5) / Math.max(1, w1 - w0),
            type: shots[cand].transition_in.type,
          };
          break;
        }
      }
    }

    const fadeFrames = Math.round((project.music[0]?.fade_out_s ?? 0) * fps);
    const fadeBlack =
      fadeFrames > 0 && frame >= totalFrames - fadeFrames
        ? (frame - (totalFrames - fadeFrames)) / Math.max(1, fadeFrames)
        : 0;

    let texA: WebGLTexture | null = null;
    let texB: WebGLTexture | null = null;
    let rectA: [number, number, number, number] = [0, 0, 1, 1];
    let rectB: [number, number, number, number] = [0, 0, 1, 1];
    let hasB = 0;
    let transType = 0;
    let transP = 0;

    if (activeTrans) {
      const sa = shots[activeTrans.ia];
      const sb = shots[activeTrans.ib];
      texA = ensureTex(sa.asset);
      texB = ensureTex(sb.asset);
      const ua = (frame - sa.in_frame) / Math.max(1, sa.out_frame - sa.in_frame - 1);
      const ub = (frame - sb.in_frame) / Math.max(1, sb.out_frame - sb.in_frame - 1);
      rectA = interpolateRect(sa.motion.start, sa.motion.end, ua, sa.motion.ease);
      rectB = interpolateRect(sb.motion.start, sb.motion.end, ub, sb.motion.ease);
      hasB = texB ? 1 : 0;
      transType = TRANS_CODE[activeTrans.type] ?? 1;
      transP = activeTrans.p;
    } else {
      const s = shots[idx];
      texA = ensureTex(s.asset);
      const u = (frame - s.in_frame) / Math.max(1, s.out_frame - s.in_frame - 1);
      rectA = interpolateRect(s.motion.start, s.motion.end, u, s.motion.ease);
      rectB = rectA;
    }

    if (!texA) return;

    gl.viewport(0, 0, gl.canvas.width, gl.canvas.height);
    gl.clearColor(0, 0, 0, 1);
    gl.clear(gl.COLOR_BUFFER_BIT);
    gl.useProgram(programInfo.program);
    twgl.setBuffersAndAttributes(gl, programInfo, bufferInfo);
    twgl.setUniforms(programInfo, {
      u_tex_a: texA,
      u_tex_b: texB ?? texA,
      u_rect_a: rectA,
      u_rect_b: rectB,
      u_has_b: hasB,
      u_trans_type: transType,
      u_trans_p: transP,
      u_fade_black: fadeBlack,
    });
    gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);
  }, [project, currentTimeS, fullscreen, texturesLoaded]);

  const aspect = project.output.width / Math.max(1, project.output.height);
  // Backing store on the long side: 960 px in the studio, 1920 px full screen (proxies are 2048 px)
  const longSide = fullscreen ? 1920 : 960;
  const canvasW = aspect >= 1 ? longSide : Math.round(longSide * aspect);
  const canvasH = aspect >= 1 ? Math.round(longSide / aspect) : longSide;
  const maxH = maxHeightPx ? `${Math.round(maxHeightPx)}px` : "68vh";
  return (
    <div
      style={
        fullscreen
          ? { position: "fixed", inset: 0, zIndex: 300, background: "#000" }
          : {
              position: "relative",
              // Fit inside the column width AND the height budget, keeping the output aspect
              width: `min(100%, calc(${maxH} * ${aspect}))`,
              margin: "0 auto",
              aspectRatio: `${aspect}`,
              background: "#05070b",
              borderRadius: 10,
              overflow: "hidden",
              border: "1px solid #262b38",
            }
      }
      onDoubleClick={onToggleFullscreen}
    >
      <canvas
        ref={canvasRef}
        width={canvasW}
        height={canvasH}
        style={{ width: "100%", height: "100%", display: "block", objectFit: "contain" }}
      />
      {!fullscreen && onToggleFullscreen && (
        <Tooltip label="Full screen (F)">
          <ActionIcon
            variant="filled"
            color="dark"
            size="sm"
            aria-label="Full screen"
            style={{ position: "absolute", top: 6, right: 6, opacity: 0.75 }}
            onClick={onToggleFullscreen}
          >
            <Maximize size={14} />
          </ActionIcon>
        </Tooltip>
      )}
      {fullscreen && overlay}
    </div>
  );
};
