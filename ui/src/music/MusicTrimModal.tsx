import React, { useEffect, useRef, useState } from "react";
import { Button, Checkbox, Group, Modal, RangeSlider, Stack, Text, Tooltip } from "@mantine/core";
import { Pause, Play } from "lucide-react";
import { api } from "../api/client";
import type { ProjectDocument } from "../types";

const SECTION_COLORS: Record<string, string> = {
  intro: "#475569",
  verse: "#2563eb",
  chorus: "#db2777",
  bridge: "#7c3aed",
  outro: "#475569",
  main: "#0d9488",
};

export const fmtTime = (s: number) => {
  const m = Math.floor(s / 60);
  const r = s - m * 60;
  return `${m}:${r.toFixed(1).padStart(4, "0")}`;
};

/** Snap t to the nearest bar start (downbeat), if any is within 1.5 s. */
export function snapToBar(t: number, downbeats: number[]): number {
  let best = t;
  let bestD = 1.5;
  for (const d of downbeats) {
    const dd = Math.abs(d - t);
    if (dd < bestD) {
      bestD = dd;
      best = d;
    }
  }
  return best;
}

interface Props {
  opened: boolean;
  onClose: () => void;
  project: ProjectDocument;
  busy: boolean;
  onApply: (inS: number, outS: number) => void;
}

/** Choose which part of the song to use (muvee "trim music"); re-plans the cuts to the new range. */
export const MusicTrimModal: React.FC<Props> = ({ opened, onClose, project, busy, onApply }) => {
  const mm = project.music_map;
  const track = project.music[0];
  const dur = mm?.duration_s ?? track?.range.out ?? 60;
  const [range, setRange] = useState<[number, number]>([track?.range.in ?? 0, track?.range.out ?? dur]);
  const [snap, setSnap] = useState(true);
  const [playing, setPlaying] = useState(false);
  const [playT, setPlayT] = useState<number | null>(null);
  const audioRef = useRef<HTMLAudioElement | null>(null);
  const downbeats = (mm?.beats ?? []).filter((b) => b.pos === 1).map((b) => b.t);

  useEffect(() => {
    if (opened) setRange([track?.range.in ?? 0, track?.range.out ?? dur]);
    if (!opened) stop();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [opened]);

  const stop = () => {
    audioRef.current?.pause();
    setPlaying(false);
    setPlayT(null);
  };

  const play = (from: number) => {
    const a = audioRef.current;
    if (!a) return;
    a.currentTime = from;
    a.play();
    setPlaying(true);
  };

  const len = range[1] - range[0];
  const changed = Math.abs(range[0] - (track?.range.in ?? 0)) > 0.05 || Math.abs(range[1] - (track?.range.out ?? dur)) > 0.05;

  return (
    <Modal opened={opened} onClose={onClose} title="Song start & end" size="xl" centered>
      <Stack gap="md">
        <Text size="sm" c="dimmed">
          Use only part of the song: drag the two handles. The video is re-cut to the beat of the selected part.
        </Text>

        {/* Section bands so it's easy to start on a verse or end after a chorus */}
        <div style={{ position: "relative", height: 26, borderRadius: 4, overflow: "hidden", background: "#0f131c" }}>
          {(mm?.sections ?? []).map((sec, i) => (
            <Tooltip key={i} label={`${sec.label} ${fmtTime(sec.start)}–${fmtTime(sec.end)}`}>
              <div
                onClick={() => setRange([sec.start, range[1] > sec.start + 5 ? range[1] : Math.min(dur, sec.end)])}
                style={{
                  position: "absolute",
                  left: `${(sec.start / dur) * 100}%`,
                  width: `calc(${((sec.end - sec.start) / dur) * 100}% - 1px)`,
                  top: 0,
                  bottom: 0,
                  background: SECTION_COLORS[sec.label] ?? "#3b82f6",
                  color: "#fff",
                  fontSize: 10,
                  fontWeight: 700,
                  textTransform: "uppercase",
                  display: "flex",
                  alignItems: "center",
                  justifyContent: "center",
                  cursor: "pointer",
                  overflow: "hidden",
                }}
              >
                {sec.label}
              </div>
            </Tooltip>
          ))}
          {/* dim the parts outside the selection */}
          <div style={{ position: "absolute", left: 0, width: `${(range[0] / dur) * 100}%`, top: 0, bottom: 0, background: "rgba(0,0,0,0.65)" }} />
          <div style={{ position: "absolute", left: `${(range[1] / dur) * 100}%`, right: 0, top: 0, bottom: 0, background: "rgba(0,0,0,0.65)" }} />
          {playT !== null && (
            <div style={{ position: "absolute", left: `${(playT / dur) * 100}%`, top: 0, bottom: 0, width: 2, background: "#facc15" }} />
          )}
        </div>

        <RangeSlider
          min={0}
          max={dur}
          step={0.1}
          minRange={5}
          value={range}
          label={fmtTime}
          onChange={(v) => setRange(v as [number, number])}
          onChangeEnd={(v) => {
            if (!snap) return;
            const a = snapToBar(v[0], downbeats);
            const b = Math.abs(v[1] - dur) < 0.5 ? dur : snapToBar(v[1], downbeats);
            if (b - a >= 5) setRange([a, b]);
          }}
        />

        <Group justify="space-between">
          <Text size="sm" ff="monospace">
            {fmtTime(range[0])} → {fmtTime(range[1])} · {fmtTime(len)} used of {fmtTime(dur)}
          </Text>
          <Group gap="xs">
            <Checkbox size="xs" label="Snap to bars" checked={snap} onChange={(e) => setSnap(e.currentTarget.checked)} />
            <Button
              size="xs"
              variant="light"
              leftSection={playing ? <Pause size={13} /> : <Play size={13} />}
              onClick={() => (playing ? stop() : play(range[0]))}
            >
              {playing ? "Stop" : "Play from start"}
            </Button>
            <Button size="xs" variant="light" disabled={playing} onClick={() => play(Math.max(range[0], range[1] - 6))}>
              Hear the ending
            </Button>
          </Group>
        </Group>

        <audio
          ref={audioRef}
          src={track ? api.audioUrl(project.project_id) : undefined}
          preload="auto"
          onTimeUpdate={(e) => {
            const t = e.currentTarget.currentTime;
            setPlayT(t);
            if (t >= range[1]) stop();
          }}
          onEnded={stop}
        />

        <Group justify="space-between">
          <Button variant="subtle" color="gray" size="xs" onClick={() => setRange([0, dur])}>
            Use whole song
          </Button>
          <Group gap="xs">
            <Button variant="default" onClick={onClose}>
              Cancel
            </Button>
            <Button
              disabled={busy || !changed || len < 5}
              onClick={() => {
                stop();
                onApply(Math.round(range[0] * 1000) / 1000, Math.round(range[1] * 1000) / 1000);
              }}
            >
              Apply & re-cut
            </Button>
          </Group>
        </Group>
      </Stack>
    </Modal>
  );
};
