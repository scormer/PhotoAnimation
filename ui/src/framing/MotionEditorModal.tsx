import React, { useEffect, useRef, useState } from "react";
import {
  ActionIcon,
  Badge,
  Button,
  Group,
  Modal,
  Radio,
  SegmentedControl,
  Select,
  Stack,
  Switch,
  Text,
  Tooltip,
} from "@mantine/core";
import { ArrowLeftRight, ChevronLeft, ChevronRight, CircleHelp, Lock, Sparkles } from "lucide-react";
import { api } from "../api/client";
import type { EaseType, ImageAnalysis, ProjectDocument, Shot } from "../types";
import { type BoxKind, FramingCanvas } from "./FramingCanvas";
import { MotionPreview } from "./MotionPreview";

export type MotionMode = "auto" | "manual" | "static";

const rectEq = (a: number[], b: number[]) => a.every((v, i) => Math.abs(v - b[i]) < 1e-4);

export function motionModeOf(shot: Shot): MotionMode {
  if (!shot.motion.locked) return "auto";
  return rectEq(shot.motion.start, shot.motion.end) ? "static" : "manual";
}

interface Props {
  opened: boolean;
  onClose: () => void;
  project: ProjectDocument;
  analyses: Record<string, ImageAnalysis>;
  selectedShotId: string | null;
  onSelectShot: (id: string) => void;
  onCommitRect: (shotId: string, which: BoxKind, rect: number[]) => void;
  onMode: (shotId: string, mode: MotionMode) => void;
  onSwap: (shotId: string) => void;
  onNextSuggestion: (shotId: string) => void;
  onEase: (shotId: string, ease: EaseType) => void;
}

/**
 * muvee-style "Preview & magicSpot" dialog: filmstrip + prev/next navigation across every photo,
 * a large start/end editor, Auto / Manual / No-motion modes and a live motion preview.
 */
export const MotionEditorModal: React.FC<Props> = ({
  opened,
  onClose,
  project,
  analyses,
  selectedShotId,
  onSelectShot,
  onCommitRect,
  onMode,
  onSwap,
  onNextSuggestion,
  onEase,
}) => {
  const shots = project.timeline.shots;
  const idx = Math.max(0, shots.findIndex((s) => s.id === selectedShotId));
  const shot = shots[idx];
  const [activeBox, setActiveBox] = useState<BoxKind>("end");
  const [showAnchors, setShowAnchors] = useState(true);
  const [showThirds, setShowThirds] = useState(false);
  const stripRef = useRef<HTMLDivElement | null>(null);

  const go = (delta: number) => {
    if (!shots.length) return;
    const n = (idx + delta + shots.length) % shots.length;
    onSelectShot(shots[n].id);
  };

  // Keyboard: Left/Right = previous/next photo, S/E = edit start/end box
  useEffect(() => {
    if (!opened) return;
    const onKey = (ev: KeyboardEvent) => {
      const tag = (ev.target as HTMLElement | null)?.tagName;
      if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return;
      if (ev.key === "ArrowLeft") {
        ev.preventDefault();
        go(-1);
      } else if (ev.key === "ArrowRight") {
        ev.preventDefault();
        go(1);
      } else if (ev.key === "s" || ev.key === "S") setActiveBox("start");
      else if (ev.key === "e" || ev.key === "E") setActiveBox("end");
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  });

  // Keep the selected thumbnail centred in the filmstrip
  useEffect(() => {
    const el = stripRef.current?.querySelector<HTMLElement>(`[data-shot="${shot?.id}"]`);
    el?.scrollIntoView({ behavior: "smooth", inline: "center", block: "nearest" });
  }, [shot?.id, opened]);

  if (!shot) return null;
  const asset = project.assets[shot.asset];
  const mode = motionModeOf(shot);
  const fps = project.output.fps[0] / project.output.fps[1];
  const durS = (shot.out_frame - shot.in_frame) / fps;

  return (
    <Modal
      opened={opened}
      onClose={onClose}
      size="min(1400px, 96vw)"
      centered
      title={
        <Group gap="xs">
          <Text fw={700}>Start &amp; End Framing</Text>
          <Badge variant="light" color="gray">
            {idx + 1} / {shots.length}
          </Badge>
          <Text size="sm" c="dimmed" truncate maw={420}>
            {asset?.filename} · {asset?.w}×{asset?.h}
          </Text>
        </Group>
      }
      styles={{ body: { paddingTop: 4 } }}
    >
      <Stack gap="sm">
        {/* Filmstrip with prev/next */}
        <Group gap={6} wrap="nowrap" align="center">
          <ActionIcon size="xl" radius="xl" variant="light" onClick={() => go(-1)} aria-label="Previous photo">
            <ChevronLeft />
          </ActionIcon>
          <div
            ref={stripRef}
            style={{ flex: 1, display: "flex", gap: 6, overflowX: "auto", padding: "4px 2px", scrollbarWidth: "thin" }}
          >
            {shots.map((s, i) => {
              const sel = s.id === shot.id;
              const m = motionModeOf(s);
              return (
                <div
                  key={s.id}
                  data-shot={s.id}
                  onClick={() => onSelectShot(s.id)}
                  title={`${i + 1}. ${project.assets[s.asset]?.filename}`}
                  style={{
                    position: "relative",
                    flex: "0 0 auto",
                    width: sel ? 132 : 104,
                    height: sel ? 76 : 60,
                    borderRadius: 6,
                    overflow: "hidden",
                    cursor: "pointer",
                    outline: sel ? "3px solid #38bdf8" : "1px solid #262b38",
                    opacity: sel ? 1 : 0.75,
                    transition: "all 120ms",
                    background: "#0b0e14",
                  }}
                >
                  <img
                    src={api.proxyUrl(project.project_id, s.asset)}
                    loading="lazy"
                    alt=""
                    style={{ width: "100%", height: "100%", objectFit: "cover", display: "block" }}
                  />
                  <span style={{ position: "absolute", left: 4, top: 2, fontSize: 10, fontWeight: 700, color: "#fff", textShadow: "0 0 3px #000" }}>
                    {i + 1}
                  </span>
                  {m !== "auto" && (
                    <span style={{ position: "absolute", right: 4, top: 2, fontSize: 10, color: "#facc15", textShadow: "0 0 3px #000" }}>
                      {m === "static" ? "■" : <Lock size={10} />}
                    </span>
                  )}
                </div>
              );
            })}
          </div>
          <ActionIcon size="xl" radius="xl" variant="light" onClick={() => go(1)} aria-label="Next photo">
            <ChevronRight />
          </ActionIcon>
        </Group>

        <Group align="flex-start" gap="md" wrap="nowrap">
          {/* Large editor */}
          <div style={{ flex: 1, display: "flex", justifyContent: "center", background: "#0b0e14", borderRadius: 8, padding: 8, minHeight: 300 }}>
            <FramingCanvas
              project={project}
              shot={shot}
              analysis={analyses[shot.asset]}
              maxW={Math.min(900, Math.round(window.innerWidth * 0.62))}
              maxH={Math.round(window.innerHeight * 0.55)}
              activeBox={activeBox}
              onActiveBoxChange={setActiveBox}
              onCommit={(which, rect) => onCommitRect(shot.id, which, rect)}
              showAnchors={showAnchors}
              showThirds={showThirds}
              single={mode === "static"}
            />
          </div>

          {/* Controls */}
          <Stack gap="sm" w={300} style={{ flexShrink: 0 }}>
            <Radio.Group
              label="Motion"
              value={mode}
              onChange={(v) => onMode(shot.id, v as MotionMode)}
            >
              <Stack gap={6} mt={4}>
                <Radio value="auto" label="Auto (AI)" description="Face/subject-aware zoom, updates on Re-plan" />
                <Radio value="manual" label="Manual" description="Your start & end areas (locked)" />
                <Radio value="static" label="No motion" description="Hold one framing, no zoom or pan" />
              </Stack>
            </Radio.Group>

            {mode !== "static" && (
              <SegmentedControl
                fullWidth
                size="xs"
                value={activeBox}
                onChange={(v) => setActiveBox(v as BoxKind)}
                data={[
                  { value: "start", label: "Edit START (S)" },
                  { value: "end", label: "Edit END (E)" },
                ]}
              />
            )}

            <Group gap={6} grow>
              <Tooltip label="Reverse direction (zoom in ↔ zoom out)">
                <Button size="xs" variant="light" leftSection={<ArrowLeftRight size={13} />} onClick={() => onSwap(shot.id)} disabled={mode === "static"}>
                  Swap
                </Button>
              </Tooltip>
              <Tooltip label="Try the next AI framing idea for this photo">
                <Button size="xs" variant="light" color="violet" leftSection={<Sparkles size={13} />} onClick={() => onNextSuggestion(shot.id)}>
                  Suggest
                </Button>
              </Tooltip>
            </Group>

            <Select
              size="xs"
              label="Ease"
              value={shot.motion.ease}
              onChange={(v) => v && onEase(shot.id, v as EaseType)}
              data={[
                { value: "linear", label: "Linear" },
                { value: "ease_in", label: "Ease In" },
                { value: "ease_out", label: "Ease Out" },
                { value: "ease_in_out", label: "Ease In-Out" },
              ]}
            />

            <Text size="xs" fw={600} c="dimmed" tt="uppercase" mt={4}>
              Preview
            </Text>
            <MotionPreview project={project} shot={shot} size={300} />

            <Group gap="sm">
              <Switch size="xs" label="Faces" checked={showAnchors} onChange={(ev) => setShowAnchors(ev.currentTarget.checked)} />
              <Switch size="xs" label="Thirds" checked={showThirds} onChange={(ev) => setShowThirds(ev.currentTarget.checked)} />
            </Group>
            <Text size="xs" c="dimmed">
              {durS.toFixed(1)}s · {shot.section_label} · {shot.motion.why?.explanation || "Auto-framed"}
            </Text>
          </Stack>
        </Group>

        <Group justify="space-between">
          <Tooltip
            multiline
            maw={360}
            label="← / → previous / next photo · drag a box to move it, drag its corners to resize · S / E switch box"
          >
            <ActionIcon variant="subtle" color="gray" aria-label="Editor tips">
              <CircleHelp size={16} />
            </ActionIcon>
          </Tooltip>
          <Group gap="xs">
            <Button variant="default" leftSection={<ChevronLeft size={14} />} onClick={() => go(-1)}>
              Previous
            </Button>
            <Button variant="default" rightSection={<ChevronRight size={14} />} onClick={() => go(1)}>
              Next
            </Button>
            <Button onClick={onClose}>Done</Button>
          </Group>
        </Group>
      </Stack>
    </Modal>
  );
};
