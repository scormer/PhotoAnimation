import React from "react";
import { Badge, Button, Group, SegmentedControl, Stack, Text, Tooltip, UnstyledButton } from "@mantine/core";
import {
  Aperture,
  ArrowLeftToLine,
  ArrowRightToLine,
  Blend,
  ChevronsLeft,
  ChevronsRight,
  type LucideIcon,
  Moon,
  Scissors,
  Sun,
  Wand2,
  Zap,
  ZoomIn,
} from "lucide-react";
import type { ProjectDocument, Shot, TransitionType } from "../types";

export const TRANSITION_OPTIONS: { value: TransitionType; label: string; nle: boolean }[] = [
  { value: "cut", label: "Cut", nle: true },
  { value: "dissolve", label: "Cross dissolve", nle: true },
  { value: "dip_black", label: "Dip to black", nle: true },
  { value: "dip_white", label: "Dip to white", nle: true },
  { value: "flash", label: "White flash", nle: false },
  { value: "wipe_left", label: "Wipe ←", nle: false },
  { value: "wipe_right", label: "Wipe →", nle: false },
  { value: "push_left", label: "Push ←", nle: false },
  { value: "push_right", label: "Push →", nle: false },
  { value: "zoom_through", label: "Zoom through", nle: false },
  { value: "iris", label: "Iris open", nle: false },
];

const TRANSITION_ICONS: Record<TransitionType, LucideIcon> = {
  cut: Scissors,
  dissolve: Blend,
  dip_black: Moon,
  dip_white: Sun,
  flash: Zap,
  wipe_left: ArrowLeftToLine,
  wipe_right: ArrowRightToLine,
  push_left: ChevronsLeft,
  push_right: ChevronsRight,
  zoom_through: ZoomIn,
  iris: Aperture,
};

const BEAT_LENGTHS = ["0.25", "0.5", "1", "1.5", "2"];

interface Props {
  project: ProjectDocument;
  shot: Shot;
  busy: boolean;
  onSet: (shotId: string, type: TransitionType, frames: number) => void;
  onAuto: (shotId: string) => void;
  onApplyAll: (type: TransitionType, frames: number) => void;
}

/** Transition INTO the selected photo, chosen from a predefined list, with length in beats. */
export const TransitionPanel: React.FC<Props> = ({ project, shot, busy, onSet, onAuto, onApplyAll }) => {
  const shots = project.timeline.shots;
  const idx = shots.findIndex((s) => s.id === shot.id);
  const fps = project.output.fps[0] / project.output.fps[1];
  const bpm = project.music_map?.tempo_bpm ?? 120;
  const beatFrames = (60 / bpm) * fps;
  const tr = shot.transition_in;
  const curBeats = tr.frames > 0 ? tr.frames / beatFrames : 1;
  const nearestBeats = BEAT_LENGTHS.reduce((a, b) =>
    Math.abs(parseFloat(b) - curBeats) < Math.abs(parseFloat(a) - curBeats) ? b : a
  );
  // A transition can't be longer than ~45% of the shorter neighbouring shot
  const prev = idx > 0 ? shots[idx - 1] : null;
  const maxFrames = prev
    ? Math.floor(0.45 * Math.min(shot.out_frame - shot.in_frame, prev.out_frame - prev.in_frame))
    : 0;
  const framesFor = (beats: string) => Math.max(2, Math.min(maxFrames, Math.round(parseFloat(beats) * beatFrames)));

  const first = idx <= 0;
  const opt = TRANSITION_OPTIONS.find((o) => o.value === tr.type);
  const pick = (v: TransitionType) => onSet(shot.id, v, v === "cut" ? 0 : framesFor(nearestBeats));

  return (
    <Stack gap={8}>
      <Group justify="space-between" wrap="nowrap">
        <Text size="sm" fw={600}>
          {first ? "Transition" : `Transition into photo ${idx + 1}`}
        </Text>
        {!first && (
          <Group gap={4} wrap="nowrap">
            <Badge size="xs" variant="light" color={tr.locked ? "yellow" : "gray"}>
              {tr.locked ? "Manual" : "Auto"}
            </Badge>
            {opt && !opt.nle && (
              <Tooltip label="Rendered in MP4; Resolve FCPXML gets a Cross Dissolve instead">
                <Badge size="xs" variant="light" color="orange">
                  MP4 only
                </Badge>
              </Tooltip>
            )}
          </Group>
        )}
      </Group>
      {first && (
        <Text size="xs" c="dimmed">
          The first photo has no incoming transition. Select another photo to choose one.
        </Text>
      )}

      {/* Every transition visible at once: one click to choose */}
      <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fill, minmax(112px, 1fr))", gap: 5 }}>
        {TRANSITION_OPTIONS.map((o) => {
          const Icon = TRANSITION_ICONS[o.value];
          const active = !first && tr.type === o.value;
          const disabled = first || busy;
          return (
            <Tooltip key={o.value} label={o.nle ? o.label : `${o.label} (MP4 only)`} openDelay={500}>
              <UnstyledButton
                disabled={disabled}
                aria-pressed={active}
                onClick={() => pick(o.value)}
                style={{
                  display: "flex",
                  alignItems: "center",
                  gap: 6,
                  height: 30,
                  padding: "0 8px",
                  borderRadius: 8,
                  border: `1px solid ${active ? "#38bdf8" : "#262b38"}`,
                  background: active ? "rgba(56,189,248,0.14)" : "#0f131c",
                  color: active ? "#e0f2fe" : "#cbd5e1",
                  opacity: disabled && !active ? 0.45 : 1,
                  cursor: disabled ? "default" : "pointer",
                  position: "relative",
                }}
              >
                <Icon size={15} style={{ flex: "none" }} />
                <Text size="xs" lh={1} truncate>
                  {o.label}
                </Text>
                {!o.nle && (
                  <span
                    style={{ position: "absolute", top: 4, right: 4, width: 5, height: 5, borderRadius: 3, background: "#fb923c" }}
                  />
                )}
              </UnstyledButton>
            </Tooltip>
          );
        })}
      </div>

      {!first && (
        <Group gap="xs" justify="space-between">
          <Group gap="xs" wrap="nowrap" style={{ visibility: tr.type === "cut" ? "hidden" : "visible" }}>
            <Text size="xs" c="dimmed">
              Beats
            </Text>
            <SegmentedControl
              size="xs"
              disabled={busy}
              value={nearestBeats}
              data={BEAT_LENGTHS}
              onChange={(b) => onSet(shot.id, tr.type, framesFor(b))}
            />
            <Text size="xs" c="dimmed" ff="monospace">
              {(tr.frames / fps).toFixed(2)}s
            </Text>
          </Group>
          <Group gap={6} wrap="nowrap">
            <Tooltip label="Let BeatFrame choose from the music (loudness & sections)">
              <Button
                size="compact-xs"
                variant="light"
                leftSection={<Wand2 size={12} />}
                disabled={busy || !tr.locked}
                onClick={() => onAuto(shot.id)}
              >
                Auto
              </Button>
            </Tooltip>
            <Button
              size="compact-xs"
              variant="subtle"
              disabled={busy}
              onClick={() => onApplyAll(tr.type, tr.type === "cut" ? 0 : Math.round(parseFloat(nearestBeats) * beatFrames))}
            >
              Apply to all photos
            </Button>
          </Group>
        </Group>
      )}
    </Stack>
  );
};
