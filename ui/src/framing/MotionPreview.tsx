import React, { useEffect, useRef, useState } from "react";
import { ActionIcon, Group, Text } from "@mantine/core";
import { Pause, Play } from "lucide-react";
import { interpolateRect } from "../preview/WebGLPreview";
import type { ProjectDocument, Shot } from "../types";
import { useAssetImage } from "./FramingCanvas";

interface Props {
  project: ProjectDocument;
  shot: Shot;
  /** Long side of the preview in px (width for landscape output, height for vertical). */
  size: number;
}

/** Loops this shot's start->end motion at real speed (shot duration, shot ease), output aspect. */
export const MotionPreview: React.FC<Props> = ({ project, shot, size }) => {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const img = useAssetImage(project.project_id, shot.asset);
  const [playing, setPlaying] = useState(true);
  const [progress, setProgress] = useState(0);
  const fps = project.output.fps[0] / project.output.fps[1];
  const durS = Math.max(0.3, (shot.out_frame - shot.in_frame) / fps);
  // `size` is the long side: landscape fills the width, vertical formats fill the height
  const outAspect = project.output.width / Math.max(1, project.output.height);
  const width = outAspect >= 1 ? size : Math.round(size * outAspect);
  const height = outAspect >= 1 ? Math.round(size / outAspect) : size;

  useEffect(() => {
    if (!img) return;
    const ctx = canvasRef.current?.getContext("2d");
    if (!ctx) return;
    let raf = 0;
    const t0 = performance.now() - progress * durS * 1000;
    const draw = (now: number) => {
      // Loop with a short hold at the end so the final framing is readable
      const cycle = durS + 0.6;
      const tt = playing ? ((now - t0) / 1000) % cycle : progress * durS;
      const u = Math.min(1, tt / durS);
      const [x, y, w, h] = interpolateRect(
        shot.motion.start as [number, number, number, number],
        shot.motion.end as [number, number, number, number],
        u,
        shot.motion.ease
      );
      ctx.fillStyle = "#000";
      ctx.fillRect(0, 0, width, height);
      ctx.drawImage(img, x * img.naturalWidth, y * img.naturalHeight, w * img.naturalWidth, h * img.naturalHeight, 0, 0, width, height);
      if (playing) {
        setProgress(u);
        raf = requestAnimationFrame(draw);
      }
    };
    raf = requestAnimationFrame(draw);
    return () => cancelAnimationFrame(raf);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [img, playing, shot.id, shot.motion.start, shot.motion.end, shot.motion.ease, durS, width, height]);

  return (
    <div>
      <canvas ref={canvasRef} width={width} height={height} style={{ display: "block", margin: "0 auto", borderRadius: 6, background: "#000" }} />
      <Group gap={6} mt={4} justify="space-between">
        <ActionIcon size="sm" variant="light" onClick={() => setPlaying((p) => !p)} aria-label={playing ? "Pause preview" : "Play preview"}>
          {playing ? <Pause size={13} /> : <Play size={13} />}
        </ActionIcon>
        <div style={{ flex: 1, height: 3, background: "#262b38", borderRadius: 2 }}>
          <div style={{ width: `${progress * 100}%`, height: 3, background: "#38bdf8", borderRadius: 2 }} />
        </div>
        <Text size="xs" c="dimmed" ff="monospace">
          {durS.toFixed(1)}s
        </Text>
      </Group>
    </div>
  );
};
