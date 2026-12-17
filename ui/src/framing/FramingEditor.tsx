import React, { useState } from "react";
import { ActionIcon, Badge, Button, Group, Stack, Text, Tooltip } from "@mantine/core";
import { ArrowLeftRight, ChevronLeft, ChevronRight, Lock, Maximize2, Sparkles, Unlock } from "lucide-react";
import type { ImageAnalysis, ProjectDocument, Shot } from "../types";
import { type BoxKind, FramingCanvas } from "./FramingCanvas";
import { motionModeOf } from "./MotionEditorModal";

interface Props {
  project: ProjectDocument;
  shot: Shot;
  analysis?: ImageAnalysis;
  onUpdateMotion: (patch: { start?: number[]; end?: number[]; locked?: boolean }) => void;
  onSwap: () => void;
  onNextSuggestion: () => void;
  onPrev: () => void;
  onNext: () => void;
  onOpenEditor: () => void;
  /** Canvas height cap, so the panel isn't taller than the preview beside it. */
  canvasMaxH?: number;
}

/** Compact start/end panel in the studio; the full editor is MotionEditorModal. */
export const FramingEditor: React.FC<Props> = ({
  project,
  shot,
  analysis,
  onUpdateMotion,
  onSwap,
  onNextSuggestion,
  onPrev,
  onNext,
  onOpenEditor,
  canvasMaxH = 290,
}) => {
  const [activeBox, setActiveBox] = useState<BoxKind>("end");
  const asset = project.assets[shot.asset];
  const shots = project.timeline.shots;
  const idx = shots.findIndex((s) => s.id === shot.id);
  const mode = motionModeOf(shot);

  const s = shot.motion.start;
  const e = shot.motion.end;
  const ratio = Math.sqrt(s[2] * s[3]) / Math.max(1e-4, Math.sqrt(e[2] * e[3]));
  const zoomLabel =
    mode === "static" ? "No motion" : ratio > 1.03 ? `Zoom in ${ratio.toFixed(2)}×` : ratio < 0.97 ? `Zoom out ${(1 / ratio).toFixed(2)}×` : "Pan";

  return (
    <Stack gap="xs" style={{ background: "#161a24", padding: 12, borderRadius: 10, border: "1px solid #262b38" }}>
      <Group justify="space-between" wrap="nowrap">
        <Group gap={4} wrap="nowrap" style={{ minWidth: 0 }}>
          <ActionIcon variant="subtle" onClick={onPrev} aria-label="Previous photo">
            <ChevronLeft size={16} />
          </ActionIcon>
          <Text fw={600} size="sm" truncate>
            {idx + 1}/{shots.length} · {asset?.filename}
          </Text>
          <ActionIcon variant="subtle" onClick={onNext} aria-label="Next photo">
            <ChevronRight size={16} />
          </ActionIcon>
        </Group>
        <Group gap={4} wrap="nowrap">
          <Badge size="xs" color="teal" variant="light">
            {zoomLabel}
          </Badge>
          <Tooltip label={shot.motion.locked ? "Locked: Re-plan keeps your framing" : "Auto: Re-plan may change it"}>
            <ActionIcon
              variant={shot.motion.locked ? "filled" : "subtle"}
              color={shot.motion.locked ? "yellow" : "gray"}
              onClick={() => onUpdateMotion({ locked: !shot.motion.locked })}
            >
              {shot.motion.locked ? <Lock size={15} /> : <Unlock size={15} />}
            </ActionIcon>
          </Tooltip>
        </Group>
      </Group>

      <div
        data-framing-canvas
        style={{ display: "flex", justifyContent: "center", background: "#0b0e14", borderRadius: 8, padding: 6 }}
        onDoubleClick={onOpenEditor}
      >
        <FramingCanvas
          project={project}
          shot={shot}
          analysis={analysis}
          maxW={460}
          maxH={canvasMaxH}
          activeBox={activeBox}
          onActiveBoxChange={setActiveBox}
          onCommit={(which, rect) => onUpdateMotion(which === "start" ? { start: rect } : { end: rect })}
          showThirds={false}
          single={mode === "static"}
        />
      </div>

      <Group justify="space-between" gap="xs">
        <Group gap={6}>
          <Button size="xs" variant="light" leftSection={<ArrowLeftRight size={13} />} onClick={onSwap}>
            Swap
          </Button>
          <Button size="xs" variant="light" color="violet" leftSection={<Sparkles size={13} />} onClick={onNextSuggestion}>
            Suggest
          </Button>
        </Group>
        <Button size="xs" leftSection={<Maximize2 size={13} />} onClick={onOpenEditor}>
          Open editor
        </Button>
      </Group>
      <Text size="xs" c="dimmed">
        <span style={{ color: "#22c55e" }}>■ Start</span> · <span style={{ color: "#ef4444" }}>■ End</span> · double-click for the full editor
      </Text>
    </Stack>
  );
};
