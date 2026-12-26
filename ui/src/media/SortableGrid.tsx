import React, { useState } from "react";
import { Text } from "@mantine/core";
import { isFileDrag } from "./fileDrop";

export interface GridItem {
  key: string;
  thumbUrl: string;
  label: string;
  badge?: string;
}

interface Props {
  items: GridItem[];
  selected: Set<string>;
  onSelectionChange: (sel: Set<string>, primary: string | null) => void;
  /** Called with the complete new key order after a drag-and-drop. */
  onReorder: (keys: string[]) => void;
  onOpen?: (key: string) => void;
  /** Files from Explorer were dropped before index `idx` (called during the drop event). */
  onDropFiles?: (idx: number) => void;
  thumb?: number;
  disabled?: boolean;
  /** Key of the item to outline as "current" (e.g. the photo under the playhead). */
  currentKey?: string | null;
}

/** Move `moving` keys (kept in their relative order) so they land before index `dropIdx` of `keys`. */
export function moveKeys(keys: string[], moving: string[], dropIdx: number): string[] {
  const mv = new Set(moving);
  const before = keys.slice(0, dropIdx).filter((k) => !mv.has(k));
  const after = keys.slice(dropIdx).filter((k) => !mv.has(k));
  const ordered = keys.filter((k) => mv.has(k));
  return [...before, ...ordered, ...after];
}

/**
 * Thumbnail grid with muvee-style selection (click, Ctrl+click, Shift+click) and
 * drag-and-drop reordering (dragging a selected photo moves the whole selection).
 */
export const SortableGrid: React.FC<Props> = ({
  items,
  selected,
  onSelectionChange,
  onReorder,
  onOpen,
  onDropFiles,
  thumb = 96,
  disabled,
  currentKey,
}) => {
  const [dragKeys, setDragKeys] = useState<string[] | null>(null);
  const [dropIdx, setDropIdx] = useState<number | null>(null);
  const [anchor, setAnchor] = useState<string | null>(null);
  const keys = items.map((i) => i.key);

  const click = (ev: React.MouseEvent, key: string) => {
    if (ev.shiftKey && anchor) {
      const a = keys.indexOf(anchor);
      const b = keys.indexOf(key);
      const [lo, hi] = a < b ? [a, b] : [b, a];
      onSelectionChange(new Set(keys.slice(lo, hi + 1)), key);
    } else if (ev.ctrlKey || ev.metaKey) {
      const next = new Set(selected);
      if (next.has(key)) next.delete(key);
      else next.add(key);
      setAnchor(key);
      onSelectionChange(next, key);
    } else {
      setAnchor(key);
      onSelectionChange(new Set([key]), key);
    }
  };

  const accepts = (ev: React.DragEvent) => Boolean(dragKeys || (onDropFiles && isFileDrag(ev.dataTransfer)));

  const finish = () => {
    setDragKeys(null);
    setDropIdx(null);
  };

  return (
    <div
      style={{
        display: "flex",
        flexWrap: "wrap",
        gap: 6,
        alignContent: "flex-start",
        opacity: disabled ? 0.55 : 1,
        pointerEvents: disabled ? "none" : "auto",
      }}
      onDragOver={(ev) => {
        // dropping in the empty space after the last thumbnail -> move to end
        if (accepts(ev) && ev.target === ev.currentTarget) {
          ev.preventDefault();
          setDropIdx(items.length);
        }
      }}
      onDragLeave={(ev) => {
        if (!dragKeys && !ev.currentTarget.contains(ev.relatedTarget as Node | null)) setDropIdx(null);
      }}
      onDrop={(ev) => {
        if (!dragKeys && !accepts(ev)) return; // left to the window's file drop
        ev.preventDefault();
        if (!dragKeys) onDropFiles?.(dropIdx ?? items.length);
        if (dragKeys && dropIdx !== null) {
          const next = moveKeys(keys, dragKeys, dropIdx);
          if (next.join("|") !== keys.join("|")) onReorder(next);
        }
        finish();
      }}
    >
      {items.map((it, idx) => {
        const isSel = selected.has(it.key);
        const isDragging = dragKeys?.includes(it.key);
        return (
          <div
            key={it.key}
            draggable={!disabled}
            onDragStart={(ev) => {
              const moving = isSel ? keys.filter((k) => selected.has(k)) : [it.key];
              if (!isSel) onSelectionChange(new Set([it.key]), it.key);
              setDragKeys(moving);
              ev.dataTransfer.effectAllowed = "move";
              ev.dataTransfer.setData("text/plain", moving.join(","));
            }}
            onDragOver={(ev) => {
              if (!accepts(ev)) return;
              ev.preventDefault();
              const r = (ev.currentTarget as HTMLDivElement).getBoundingClientRect();
              setDropIdx(ev.clientX < r.left + r.width / 2 ? idx : idx + 1);
            }}
            onDragEnd={finish}
            onClick={(ev) => click(ev, it.key)}
            onDoubleClick={() => onOpen?.(it.key)}
            title={it.label}
            style={{
              position: "relative",
              width: thumb,
              cursor: "grab",
              opacity: isDragging ? 0.35 : 1,
              userSelect: "none",
            }}
          >
            {dropIdx === idx && <DropBar side="left" />}
            {dropIdx === idx + 1 && idx === items.length - 1 && <DropBar side="right" />}
            <div
              style={{
                width: thumb,
                height: Math.round(thumb * 0.66),
                borderRadius: 6,
                overflow: "hidden",
                background: "#0b0e14",
                border: isSel
                  ? "2px solid #60a5fa"
                  : currentKey === it.key
                    ? "2px solid #facc15"
                    : "1px solid #2b3242",
                boxSizing: "border-box",
              }}
            >
              <img
                src={it.thumbUrl}
                alt=""
                loading="lazy"
                draggable={false}
                style={{ width: "100%", height: "100%", objectFit: "cover", display: "block" }}
              />
            </div>
            <div
              style={{
                position: "absolute",
                top: 3,
                left: 4,
                fontSize: 10,
                fontWeight: 700,
                color: "#fff",
                textShadow: "0 0 3px #000",
              }}
            >
              {idx + 1}
              {it.badge ? ` ${it.badge}` : ""}
            </div>
            <Text size="10px" c="dimmed" truncate mt={2}>
              {it.label}
            </Text>
          </div>
        );
      })}
    </div>
  );
};

const DropBar: React.FC<{ side: "left" | "right" }> = ({ side }) => (
  <div
    style={{
      position: "absolute",
      top: 0,
      bottom: 14,
      [side]: -5,
      width: 4,
      borderRadius: 2,
      background: "#facc15",
      zIndex: 3,
    }}
  />
);
