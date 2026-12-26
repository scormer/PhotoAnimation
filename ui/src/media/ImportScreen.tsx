import React, { useEffect, useState } from "react";
import {
  Alert,
  Badge,
  Button,
  Card,
  Checkbox,
  Group,
  Menu,
  Select,
  Stack,
  Text,
  TextInput,
  Title,
} from "@mantine/core";
import { ArrowDownUp, FolderOpen, FolderPlus, ImagePlus, Music, Sparkles, Trash2, Wand2, X } from "lucide-react";
import { api } from "../api/client";
import { DEFAULT_ASPECT, OUTPUT_FORMATS } from "../outputFormats";
import { droppedPaths, splitDropped, useWindowFileDrop } from "./fileDrop";
import { SortableGrid } from "./SortableGrid";
import { HardwareBadge, profileLabel, useHardware } from "../common/HardwareBadge";

interface Props {
  profiles: string[];
  busy: boolean;
  errorMessage: string | null;
  onError: (msg: string | null) => void;
  onMake: (args: { photos: string[]; audio: string; profile: string; sortByDate: boolean; aspect: string }) => void;
  onDemo: (profile: string, aspect: string) => void;
  /** Open a saved .beatframe project file. */
  onOpen: () => void;
}

const baseName = (p: string) => p.split(/[\\/]/).pop() ?? p;

/** First screen: a media bin to import photos + a song (muvee "Add Pictures" / "Add Music"). */
export const ImportScreen: React.FC<Props> = ({ profiles, busy, errorMessage, onError, onMake, onDemo, onOpen }) => {
  const [photos, setPhotos] = useState<string[]>([]);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [audio, setAudio] = useState("");
  const [profile, setProfile] = useState("auto");
  const hw = useHardware();
  const [sortByDate, setSortByDate] = useState(true);
  const [aspect, setAspect] = useState(DEFAULT_ASPECT);
  const [pathInput, setPathInput] = useState("");
  const desktop = window.pywebview?.api;

  const addPaths = async (paths: string[]) => {
    if (!paths.length) return;
    try {
      const { paths: found } = await api.scanPhotos(paths);
      if (!found.length) {
        onError("No photos found there (supported: JPG, PNG, WebP, TIFF, BMP, HEIC).");
        return;
      }
      setPhotos((prev) => {
        const have = new Set(prev.map((p) => p.toLowerCase()));
        return [...prev, ...found.filter((p) => !have.has(p.toLowerCase()))];
      });
      onError(null);
    } catch (err) {
      onError(err instanceof Error ? err.message : String(err));
    }
  };

  const dragOver = useWindowFileDrop(async () => {
    if (busy) return;
    try {
      const { photos: dropped, song } = splitDropped(await droppedPaths());
      if (song) setAudio(song);
      await addPaths(dropped);
    } catch (err) {
      onError(err instanceof Error ? err.message : String(err));
    }
  });

  const removeSelected = () => {
    setPhotos((prev) => prev.filter((p) => !selected.has(p)));
    setSelected(new Set());
  };

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const tag = (e.target as HTMLElement)?.tagName;
      if (tag === "INPUT" || tag === "TEXTAREA") return;
      if ((e.key === "Delete" || e.key === "Backspace") && selected.size) removeSelected();
      if (e.key === "a" && (e.ctrlKey || e.metaKey)) {
        e.preventDefault();
        setSelected(new Set(photos));
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  });

  const arrange = (by: "name" | "shuffle" | "reverse") => {
    setSortByDate(false);
    setPhotos((prev) => {
      const next = [...prev];
      if (by === "name") next.sort((a, b) => baseName(a).localeCompare(baseName(b), undefined, { numeric: true }));
      else if (by === "reverse") next.reverse();
      else
        for (let i = next.length - 1; i > 0; i--) {
          const j = Math.floor(Math.random() * (i + 1));
          [next[i], next[j]] = [next[j], next[i]];
        }
      return next;
    });
  };

  const panel = { background: "#161a24", borderColor: "#262b38" };

  return (
    <div style={{ maxWidth: 1100, margin: "28px auto", padding: 20 }}>
      <Stack gap="md">
        <Group justify="space-between">
          <div>
            <Group gap="sm" align="center">
              <Title order={2}>BeatFrame Studio</Title>
              <HardwareBadge />
            </Group>
            <Text size="sm" c="dimmed">
              Add your photos and a song, then let BeatFrame cut them to the beat.
            </Text>
          </div>
          <Group gap="xs">
            <Button
              variant="light"
              color="indigo"
              leftSection={<FolderOpen size={15} />}
              disabled={busy}
              onClick={onOpen}
            >
              Open project…
            </Button>
            <Button
              variant="subtle"
              color="violet"
              leftSection={<Sparkles size={15} />}
              disabled={busy}
              onClick={() => onDemo(profile, aspect)}
            >
              Try the demo project
            </Button>
          </Group>
        </Group>

        {errorMessage && (
          <Alert color="red" withCloseButton onClose={() => onError(null)}>
            {errorMessage}
          </Alert>
        )}

        {/* ---- Photos bin */}
        <Card withBorder radius="md" p="md" style={panel}>
          <Group justify="space-between" mb="sm">
            <Group gap="xs">
              <Text fw={600}>1. Photos</Text>
              <Badge variant="light">{photos.length}</Badge>
              {selected.size > 0 && (
                <Badge variant="light" color="blue">
                  {selected.size} selected
                </Badge>
              )}
            </Group>
            <Group gap="xs">
              {desktop && (
                <>
                  <Button
                    size="xs"
                    leftSection={<ImagePlus size={14} />}
                    onClick={async () => addPaths((await desktop.pick_images?.()) ?? [])}
                  >
                    Add Photos…
                  </Button>
                  <Button
                    size="xs"
                    variant="light"
                    leftSection={<FolderPlus size={14} />}
                    onClick={async () => {
                      const f = await desktop.pick_folder();
                      if (f) addPaths([f]);
                    }}
                  >
                    Add Folder…
                  </Button>
                </>
              )}
              <Menu shadow="md" position="bottom-end">
                <Menu.Target>
                  <Button size="xs" variant="default" leftSection={<ArrowDownUp size={14} />} disabled={photos.length < 2}>
                    Arrange
                  </Button>
                </Menu.Target>
                <Menu.Dropdown>
                  <Menu.Item onClick={() => setSortByDate(true)}>By date taken (on Make)</Menu.Item>
                  <Menu.Item onClick={() => arrange("name")}>By file name</Menu.Item>
                  <Menu.Item onClick={() => arrange("reverse")}>Reverse order</Menu.Item>
                  <Menu.Item onClick={() => arrange("shuffle")}>Shuffle</Menu.Item>
                </Menu.Dropdown>
              </Menu>
              <Button
                size="xs"
                variant="light"
                color="red"
                leftSection={<Trash2 size={14} />}
                disabled={!selected.size}
                onClick={removeSelected}
              >
                Remove
              </Button>
              <Button
                size="xs"
                variant="subtle"
                color="gray"
                leftSection={<X size={14} />}
                disabled={!photos.length}
                onClick={() => {
                  setPhotos([]);
                  setSelected(new Set());
                }}
              >
                Clear
              </Button>
            </Group>
          </Group>

          <Group align="flex-end" gap="xs" mb="sm">
            <TextInput
              style={{ flex: 1 }}
              size="xs"
              placeholder="…or paste a photo or folder path, e.g. D:\Photos\Trip2026"
              value={pathInput}
              onChange={(e) => setPathInput(e.currentTarget.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter" && pathInput.trim()) {
                  addPaths([pathInput.trim()]);
                  setPathInput("");
                }
              }}
            />
            <Button
              size="xs"
              variant="default"
              disabled={!pathInput.trim()}
              onClick={() => {
                addPaths([pathInput.trim()]);
                setPathInput("");
              }}
            >
              Add
            </Button>
          </Group>

          <div
            style={{
              minHeight: 150,
              maxHeight: "46vh",
              overflowY: "auto",
              background: "#0f131c",
              borderRadius: 8,
              padding: 8,
              outline: dragOver ? "2px dashed #60a5fa" : undefined,
            }}
          >
            {photos.length === 0 ? (
              <Stack align="center" justify="center" h={140} gap={4}>
                <ImagePlus size={28} color="#64748b" />
                <Text size="sm" c="dimmed">
                  No photos yet. Drag them here (a song too), or use “Add Photos…” / “Add Folder…”.
                </Text>
              </Stack>
            ) : (
              <SortableGrid
                items={photos.map((p) => ({ key: p, thumbUrl: api.localThumbUrl(p, 200), label: baseName(p) }))}
                selected={selected}
                onSelectionChange={(s) => setSelected(s)}
                onReorder={(keys) => {
                  setPhotos(keys);
                  setSortByDate(false);
                }}
                thumb={104}
              />
            )}
          </div>
          <Group justify="space-between" mt="xs">
            <Text size="xs" c="dimmed">
              Drag to reorder · Ctrl/Shift+click to multi-select · Delete removes
            </Text>
            <Checkbox
              size="xs"
              label="Sort by date taken"
              checked={sortByDate}
              onChange={(e) => setSortByDate(e.currentTarget.checked)}
            />
          </Group>
        </Card>

        {/* ---- Music */}
        <Card withBorder radius="md" p="md" style={panel}>
          <Group justify="space-between" mb="xs">
            <Text fw={600}>2. Music</Text>
            {desktop && (
              <Button
                size="xs"
                leftSection={<Music size={14} />}
                onClick={async () => {
                  const p = await desktop.pick_audio();
                  if (p) setAudio(p);
                }}
              >
                {audio ? "Change Song…" : "Add Music…"}
              </Button>
            )}
          </Group>
          <TextInput
            size="xs"
            placeholder="D:\Music\song.mp3"
            value={audio}
            onChange={(e) => setAudio(e.currentTarget.value)}
            leftSection={<Music size={13} />}
          />
          <Text size="xs" c="dimmed" mt={6}>
            You can choose which part of the song to use (start/end) in the studio after analysis.
          </Text>
        </Card>

        <Group justify="space-between" align="flex-end">
          <Group gap="sm">
            <Select
              size="xs"
              w={260}
              label="Video format"
              value={aspect}
              onChange={(v) => v && setAspect(v)}
              data={OUTPUT_FORMATS.map((f) => ({ value: f.aspect, label: f.label }))}
              allowDeselect={false}
            />
            <Select
              size="xs"
              w={220}
              label="Engine profile"
              value={profile}
              onChange={(v) => v && setProfile(v)}
              data={profiles.map((p) => ({ value: p, label: profileLabel(p, hw) }))}
            />
          </Group>
          <Button
            size="md"
            leftSection={<Wand2 size={18} />}
            disabled={busy || !photos.length || !audio.trim()}
            onClick={() => onMake({ photos, audio: audio.trim(), profile, sortByDate, aspect })}
          >
            Make It ({photos.length} photos)
          </Button>
        </Group>
      </Stack>
    </div>
  );
};
