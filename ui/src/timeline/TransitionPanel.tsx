import React from "react";
import { Badge, Button, Group, SegmentedControl, Select, Stack, Text, Tooltip } from "@mantine/core";
import { Wand2 } from "lucide-react";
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

  if (idx <= 0) {
    return (
      <Text size="xs" c="dimmed">
        First photo — no incoming transition.
      </Text>
    );
  }
  const opt = TRANSITION_OPTIONS.find((o) => o.value === tr.type);

  return (
    <Stack gap={6}>
      <Group justify="space-between">
        <Text size="sm" fw={600}>
          Transition into photo {idx + 1}
        </Text>
        <Group gap={4}>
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
      </Group>
      <Group gap="xs" align="flex-end" wrap="nowrap">
        <Select
          size="xs"
          style={{ flex: 1 }}
          value={tr.type}
          disabled={busy}
          allowDeselect={false}
          data={TRANSITION_OPTIONS.map((o) => ({ value: o.value, label: o.label }))}
          onChange={(v) => v && onSet(shot.id, v as TransitionType, v === "cut" ? 0 : framesFor(nearestBeats))}
        />
        <Tooltip label="Let BeatFrame choose from the music (loudness & sections)">
          <Button size="xs" variant="light" leftSection={<Wand2 size={13} />} disabled={busy || !tr.locked} onClick={() => onAuto(shot.id)}>
            Auto
          </Button>
        </Tooltip>
      </Group>
      {tr.type !== "cut" && (
        <Group gap="xs" wrap="nowrap">
          <Text size="xs" c="dimmed" w={60}>
            Beats
          </Text>
          <SegmentedControl
            size="xs"
            disabled={busy}
            value={nearestBeats}
            data={BEAT_LENGTHS}
            onChange={(b) => onSet(shot.id, tr.type, framesFor(b))}
          />
          <Text size="xs" c="dimmed">
            {(tr.frames / fps).toFixed(2)}s
          </Text>
        </Group>
      )}
      <Group justify="flex-end">
        <Button
          size="compact-xs"
          variant="subtle"
          disabled={busy}
          onClick={() => onApplyAll(tr.type, tr.type === "cut" ? 0 : Math.round(parseFloat(nearestBeats) * beatFrames))}
        >
          Apply to all photos
        </Button>
      </Group>
    </Stack>
  );
};
