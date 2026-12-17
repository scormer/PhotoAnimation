import React, { useEffect, useRef, useState } from "react";
import { ActionIcon, Group, Text, Tooltip } from "@mantine/core";
import { Minimize, Pause, Play } from "lucide-react";

interface Props {
  currentTimeS: number;
  totalDurS: number;
  isPlaying: boolean;
  onPlayingChange: (playing: boolean) => void;
  onSeek: (timeS: number) => void;
  onExit: () => void;
}

const HIDE_AFTER_MS = 2500;

/** Play/pause, seek bar and exit, over the full-screen preview; fades out while the mouse is idle. */
export const FullscreenControls: React.FC<Props> = ({
  currentTimeS,
  totalDurS,
  isPlaying,
  onPlayingChange,
  onSeek,
  onExit,
}) => {
  const [visible, setVisible] = useState(true);
  const hideTimer = useRef<number | undefined>(undefined);
  const resumeAfterSeek = useRef(false);

  const poke = () => {
    setVisible(true);
    window.clearTimeout(hideTimer.current);
    hideTimer.current = window.setTimeout(() => setVisible(false), HIDE_AFTER_MS);
  };
  useEffect(() => {
    poke();
    window.addEventListener("mousemove", poke);
    return () => {
      window.removeEventListener("mousemove", poke);
      window.clearTimeout(hideTimer.current);
    };
  }, []);
  const shown = visible || !isPlaying;

  // Playback drives the time every frame, so pause while dragging and resume on release
  const seekStart = () => {
    resumeAfterSeek.current = isPlaying;
    if (isPlaying) onPlayingChange(false);
  };
  const seekEnd = () => {
    if (resumeAfterSeek.current) onPlayingChange(true);
    resumeAfterSeek.current = false;
  };

  return (
    <div
      onDoubleClick={(e) => e.stopPropagation()}
      style={{
        position: "absolute",
        left: 0,
        right: 0,
        bottom: 0,
        padding: "28px 20px 14px",
        background: "linear-gradient(transparent, rgba(0,0,0,0.75))",
        opacity: shown ? 1 : 0,
        transition: "opacity 300ms",
        cursor: shown ? "default" : "none",
      }}
    >
      <Group gap="sm" wrap="nowrap">
        <ActionIcon
          size="lg"
          radius="xl"
          variant="filled"
          aria-label={isPlaying ? "Pause" : "Play"}
          onClick={() => onPlayingChange(!isPlaying)}
        >
          {isPlaying ? <Pause size={18} /> : <Play size={18} />}
        </ActionIcon>
        <Text size="sm" ff="monospace" c="gray.3" style={{ whiteSpace: "nowrap" }}>
          {currentTimeS.toFixed(1)}s / {totalDurS.toFixed(1)}s
        </Text>
        <input
          type="range"
          aria-label="Seek"
          min={0}
          max={Math.max(0.01, totalDurS)}
          step={0.01}
          value={Math.min(currentTimeS, totalDurS)}
          onPointerDown={seekStart}
          onPointerUp={seekEnd}
          onChange={(e) => onSeek(parseFloat(e.target.value))}
          style={{ flex: 1, accentColor: "#38bdf8", cursor: "pointer" }}
        />
        <Tooltip label="Exit full screen (Esc)">
          <ActionIcon size="lg" variant="subtle" color="gray" aria-label="Exit full screen" onClick={onExit}>
            <Minimize size={18} />
          </ActionIcon>
        </Tooltip>
      </Group>
    </div>
  );
};
