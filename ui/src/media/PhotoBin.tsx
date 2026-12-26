import React, { useEffect, useState } from "react";
import { ActionIcon, Badge, Button, Group, Menu, Text, Tooltip } from "@mantine/core";
import { ArrowDownUp, ChevronDown, ChevronUp, FolderPlus, ImagePlus, Trash2 } from "lucide-react";
import { api } from "../api/client";
import type { ProjectDocument } from "../types";
import { SortableGrid } from "./SortableGrid";

interface Props {
  project: ProjectDocument;
  currentAssetId: string | null;
  busy: boolean;
  onSelectAsset: (assetId: string) => void;
  onOpenAsset: (assetId: string) => void;
  onReorder: (order: string[]) => void;
  onRemove: (assetIds: string[]) => void;
  /** paths to add, inserted after `insertAt` index (or at the end). */
  onAdd: (paths: string[], insertAt?: number) => void;
  /** Files dropped between photos: insert them before index `insertAt`. */
  onDropFiles: (insertAt: number) => void;
  onArrange: (by: "date" | "filename" | "shuffle") => void;
}

/**
 * Studio photo bin (muvee's picture list): drag to reorder, add after the selection,
 * remove, arrange. Every change re-plans the beat-synced timeline on the server;
 * your locked framing/transition edits stay attached to their photos.
 */
export const PhotoBin: React.FC<Props> = ({
  project,
  currentAssetId,
  busy,
  onSelectAsset,
  onOpenAsset,
  onReorder,
  onRemove,
  onAdd,
  onDropFiles,
  onArrange,
}) => {
  const [expanded, setExpanded] = useState(false);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const order = project.asset_order.filter((a) => project.assets[a]);
  const lockedAssets = new Set(project.timeline.shots.filter((s) => s.motion.locked).map((s) => s.asset));
  const desktop = window.pywebview?.api;

  // Drop selections that no longer exist (after remove/undo)
  useEffect(() => {
    setSelected((prev) => new Set([...prev].filter((a) => project.assets[a])));
  }, [project]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const tag = (e.target as HTMLElement)?.tagName;
      if (tag === "INPUT" || tag === "TEXTAREA" || busy) return;
      if (e.key === "Delete" && selected.size && selected.size < order.length) onRemove([...selected]);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  });

  const insertAt = () => {
    const idxs = order.map((a, i) => (selected.has(a) ? i : -1)).filter((i) => i >= 0);
    return idxs.length ? Math.max(...idxs) + 1 : undefined;
  };

  return (
    <div style={{ background: "#161a24", padding: "8px 12px", borderRadius: 10, border: "1px solid #262b38" }}>
      <Group justify="space-between" mb={6}>
        <Group gap="xs">
          <Text fw={600} size="sm">
            Photos
          </Text>
          <Badge size="sm" variant="light">
            {order.length}
          </Badge>
          {selected.size > 1 && (
            <Badge size="sm" variant="light" color="blue">
              {selected.size} selected
            </Badge>
          )}
        </Group>
        <Group gap={6}>
          {desktop && (
            <>
              <Tooltip label={selected.size ? "Insert after the selected photo" : "Add at the end"}>
                <Button
                  size="compact-xs"
                  leftSection={<ImagePlus size={13} />}
                  disabled={busy}
                  onClick={async () => {
                    const files = (await desktop.pick_images?.()) ?? [];
                    if (files.length) onAdd(files, insertAt());
                  }}
                >
                  Add Photos
                </Button>
              </Tooltip>
              <Button
                size="compact-xs"
                variant="light"
                leftSection={<FolderPlus size={13} />}
                disabled={busy}
                onClick={async () => {
                  const f = await desktop.pick_folder();
                  if (f) onAdd([f], insertAt());
                }}
              >
                Add Folder
              </Button>
            </>
          )}
          <Menu shadow="md" position="bottom-end">
            <Menu.Target>
              <Button size="compact-xs" variant="default" leftSection={<ArrowDownUp size={13} />} disabled={busy}>
                Arrange
              </Button>
            </Menu.Target>
            <Menu.Dropdown>
              <Menu.Item onClick={() => onArrange("date")}>By date taken</Menu.Item>
              <Menu.Item onClick={() => onArrange("filename")}>By file name</Menu.Item>
              <Menu.Item onClick={() => onArrange("shuffle")}>Shuffle</Menu.Item>
            </Menu.Dropdown>
          </Menu>
          <Button
            size="compact-xs"
            variant="light"
            color="red"
            leftSection={<Trash2 size={13} />}
            disabled={busy || !selected.size || selected.size >= order.length}
            onClick={() => onRemove([...selected])}
          >
            Remove
          </Button>
          <Tooltip label={expanded ? "Collapse" : "Expand grid"}>
            <ActionIcon variant="subtle" onClick={() => setExpanded(!expanded)}>
              {expanded ? <ChevronUp size={16} /> : <ChevronDown size={16} />}
            </ActionIcon>
          </Tooltip>
        </Group>
      </Group>
      <div
        style={{
          maxHeight: expanded ? "52vh" : 104,
          overflowY: "auto",
          background: "#0f131c",
          borderRadius: 8,
          padding: 6,
        }}
      >
        <SortableGrid
          items={order.map((a) => ({
            key: a,
            thumbUrl: api.proxyUrl(project.project_id, a),
            label: project.assets[a].filename,
            badge: lockedAssets.has(a) ? "🔒" : undefined,
          }))}
          selected={selected}
          currentKey={currentAssetId}
          onSelectionChange={(sel, primary) => {
            setSelected(sel);
            if (primary && sel.size === 1) onSelectAsset(primary);
          }}
          onReorder={onReorder}
          onOpen={onOpenAsset}
          onDropFiles={onDropFiles}
          thumb={expanded ? 128 : 84}
          disabled={busy}
        />
      </div>
    </div>
  );
};
