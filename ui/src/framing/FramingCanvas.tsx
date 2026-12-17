import React, { useEffect, useRef, useState } from "react";
import { Arrow, Circle, Image as KonvaImage, Layer, Line, Rect, Stage, Text as KText, Transformer } from "react-konva";
import type Konva from "konva";
import { api } from "../api/client";
import type { ImageAnalysis, ProjectDocument, Shot } from "../types";
import { acceptResize, fitStage, MIN_BOX_PX } from "./boxGeometry";

export { fitStage };

export type BoxKind = "start" | "end";

const START_COLOR = "#22c55e";
const END_COLOR = "#ef4444";

/** Load the proxy image for an asset; returns null until loaded. */
export function useAssetImage(projectId: string, assetId: string): HTMLImageElement | null {
  const [img, setImg] = useState<HTMLImageElement | null>(null);
  useEffect(() => {
    let alive = true;
    setImg(null);
    const el = new window.Image();
    el.crossOrigin = "anonymous";
    el.onload = () => alive && setImg(el);
    el.src = api.proxyUrl(projectId, assetId);
    return () => {
      alive = false;
    };
  }, [projectId, assetId]);
  return img;
}

interface Props {
  project: ProjectDocument;
  shot: Shot;
  analysis?: ImageAnalysis;
  maxW: number;
  maxH: number;
  activeBox: BoxKind;
  onActiveBoxChange: (b: BoxKind) => void;
  onCommit: (which: BoxKind, rect: number[]) => void;
  showAnchors?: boolean;
  showThirds?: boolean;
  /** Draw only one rect (No-motion mode: start == end). */
  single?: boolean;
}

/**
 * Start/End Ken Burns rectangle editor.
 * - Boxes are aspect-locked to the output (the planner already emits output-aspect rects; we keep ratio).
 * - The whole box interior is draggable (not just the 1px stroke), and drags/resizes stay inside the photo.
 * - Corner-to-corner arrows show the motion path, like muvee's magicSpot Manual mode.
 */
export const FramingCanvas: React.FC<Props> = ({
  project,
  shot,
  analysis,
  maxW,
  maxH,
  activeBox,
  onActiveBoxChange,
  onCommit,
  showAnchors = true,
  showThirds = true,
  single = false,
}) => {
  const asset = project.assets[shot.asset];
  const img = useAssetImage(project.project_id, shot.asset);
  const [stageW, stageH] = fitStage(asset?.w ?? 16, asset?.h ?? 9, maxW, maxH);

  const startRef = useRef<Konva.Rect | null>(null);
  const endRef = useRef<Konva.Rect | null>(null);
  const trRef = useRef<Konva.Transformer | null>(null);

  const effectiveBox: BoxKind = single ? "start" : activeBox;

  useEffect(() => {
    const tr = trRef.current;
    const node = effectiveBox === "start" ? startRef.current : endRef.current;
    if (tr && node) {
      tr.nodes([node]);
      tr.getLayer()?.batchDraw();
    }
  }, [effectiveBox, shot.id, shot.motion.start, shot.motion.end, img, stageW, stageH]);

  const s = shot.motion.start;
  const e = single ? shot.motion.start : shot.motion.end;
  const px = (r: number[]) => ({ x: r[0] * stageW, y: r[1] * stageH, w: r[2] * stageW, h: r[3] * stageH });
  const S = px(s);
  const E = px(e);

  const commitNode = (which: BoxKind, node: Konva.Rect) => {
    const w = Math.max(MIN_BOX_PX, Math.min(stageW, node.width() * node.scaleX()));
    const h = Math.max(MIN_BOX_PX, Math.min(stageH, node.height() * node.scaleY()));
    node.scaleX(1);
    node.scaleY(1);
    const x = Math.max(0, Math.min(stageW - w, node.x()));
    const y = Math.max(0, Math.min(stageH - h, node.y()));
    node.position({ x, y });
    node.size({ width: w, height: h });
    onCommit(which, [x / stageW, y / stageH, w / stageW, h / stageH]);
  };

  // Keep drags inside the photo
  const dragBound = (which: BoxKind) => (pos: Konva.Vector2d) => {
    const node = which === "start" ? startRef.current : endRef.current;
    const w = (node?.width() ?? 0) * (node?.scaleX() ?? 1);
    const h = (node?.height() ?? 0) * (node?.scaleY() ?? 1);
    return {
      x: Math.max(0, Math.min(stageW - w, pos.x)),
      y: Math.max(0, Math.min(stageH - h, pos.y)),
    };
  };

  const corners = (r: { x: number; y: number; w: number; h: number }) => [
    [r.x, r.y],
    [r.x + r.w, r.y],
    [r.x, r.y + r.h],
    [r.x + r.w, r.y + r.h],
  ];
  const cs = corners(S);
  const ce = corners(E);
  const moving = !single && cs.some((c, i) => Math.hypot(c[0] - ce[i][0], c[1] - ce[i][1]) > 6);

  const boxProps = (which: BoxKind) => {
    const r = which === "start" ? S : E;
    const color = which === "start" ? START_COLOR : END_COLOR;
    const active = effectiveBox === which;
    return {
      x: r.x,
      y: r.y,
      width: r.w,
      height: r.h,
      stroke: color,
      strokeWidth: active ? 3 : 1.5,
      dash: active ? undefined : [6, 4],
      // Near-invisible fill makes the whole interior grabbable
      fill: active ? "rgba(255,255,255,0.04)" : "rgba(0,0,0,0.001)",
      hitStrokeWidth: 12,
      draggable: active,
      onMouseDown: () => onActiveBoxChange(which),
      onTap: () => onActiveBoxChange(which),
      onDragEnd: (ev: Konva.KonvaEventObject<DragEvent>) => commitNode(which, ev.target as Konva.Rect),
      onTransformEnd: (ev: Konva.KonvaEventObject<Event>) => commitNode(which, ev.target as Konva.Rect),
    };
  };

  // Draw the inactive box first so the active one is on top and receives clicks
  const order: BoxKind[] = single ? ["start"] : effectiveBox === "start" ? ["end", "start"] : ["start", "end"];

  return (
    <Stage width={stageW} height={stageH} style={{ cursor: "default" }}>
      <Layer>
        {img ? (
          <KonvaImage image={img} width={stageW} height={stageH} />
        ) : (
          <Rect width={stageW} height={stageH} fill="#0f131c" />
        )}

        {/* Dim everything outside the active box */}
        {(() => {
          const r = effectiveBox === "start" ? S : E;
          const dim = "rgba(0,0,0,0.38)";
          return (
            <>
              <Rect x={0} y={0} width={stageW} height={r.y} fill={dim} listening={false} />
              <Rect x={0} y={r.y + r.h} width={stageW} height={stageH - r.y - r.h} fill={dim} listening={false} />
              <Rect x={0} y={r.y} width={r.x} height={r.h} fill={dim} listening={false} />
              <Rect x={r.x + r.w} y={r.y} width={stageW - r.x - r.w} height={r.h} fill={dim} listening={false} />
            </>
          );
        })()}

        {showThirds &&
          [1, 2].map((k) => (
            <React.Fragment key={k}>
              <Line points={[(k * stageW) / 3, 0, (k * stageW) / 3, stageH]} stroke="rgba(255,255,255,0.14)" strokeWidth={1} listening={false} />
              <Line points={[0, (k * stageH) / 3, stageW, (k * stageH) / 3]} stroke="rgba(255,255,255,0.14)" strokeWidth={1} listening={false} />
            </React.Fragment>
          ))}

        {showAnchors &&
          analysis?.faces.map((f) => (
            <Rect
              key={f.id}
              x={f.box.x * stageW}
              y={f.box.y * stageH}
              width={f.box.w * stageW}
              height={f.box.h * stageH}
              stroke="#38bdf8"
              strokeWidth={1.5}
              dash={[4, 3]}
              listening={false}
            />
          ))}
        {showAnchors && analysis?.saliency?.centroid && (
          <Circle
            x={analysis.saliency.centroid[0] * stageW}
            y={analysis.saliency.centroid[1] * stageH}
            radius={4}
            fill="#facc15"
            listening={false}
          />
        )}

        {/* Corner-to-corner motion arrows (start -> end) */}
        {moving &&
          cs.map((c, i) => (
            <Arrow
              key={i}
              points={[c[0], c[1], ce[i][0], ce[i][1]]}
              stroke="rgba(255,255,255,0.85)"
              fill="rgba(255,255,255,0.85)"
              strokeWidth={1.5}
              pointerLength={8}
              pointerWidth={8}
              listening={false}
            />
          ))}

        {order.map((which) => (
          <Rect key={which} ref={which === "start" ? startRef : endRef} {...boxProps(which)} dragBoundFunc={dragBound(which)} />
        ))}

        {!single && (
          <>
            <KText x={S.x + 4} y={S.y + 4} text="START" fontSize={11} fontStyle="bold" fill={START_COLOR} listening={false} />
            <KText x={E.x + 4} y={E.y + E.h - 16} text="END" fontSize={11} fontStyle="bold" fill={END_COLOR} listening={false} />
          </>
        )}

        <Transformer
          ref={trRef}
          keepRatio
          rotateEnabled={false}
          flipEnabled={false}
          enabledAnchors={["top-left", "top-right", "bottom-left", "bottom-right"]}
          anchorSize={10}
          borderEnabled={false}
          ignoreStroke
          boundBoxFunc={(oldBox, newBox) => acceptResize(oldBox, newBox, stageW, stageH)}
        />
      </Layer>
    </Stage>
  );
};
