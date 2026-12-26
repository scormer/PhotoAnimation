import { useEffect, useRef, useState } from "react";

const AUDIO_EXTS = new Set(["mp3", "wav", "flac", "m4a", "aac", "ogg"]);

/** A drop can mix photos, folders and a song; anything that isn't audio is left to the photo scan. */
export function splitDropped(paths: string[]): { photos: string[]; song: string | null } {
  const isAudio = (p: string) => AUDIO_EXTS.has(p.split(".").pop()?.toLowerCase() ?? "");
  return { photos: paths.filter((p) => !isAudio(p)), song: paths.find(isAudio) ?? null };
}

/** True for files dragged in from Explorer (not for a thumbnail being reordered). */
export const isFileDrag = (dt: DataTransfer | null) => Boolean(dt && Array.from(dt.types).includes("Files"));

/**
 * Full paths of the files of a drop event being handled right now. A page never sees them, so the
 * desktop shell (`_enable_file_drop` in engine/app.py) sends them in a `beatframe:dropped` event.
 */
export function droppedPaths(): Promise<string[]> {
  if (!window.pywebview?.api) {
    return Promise.reject(new Error("Dropping files works in the BeatFrame desktop app only."));
  }
  return new Promise((resolve, reject) => {
    const done = (ev: Event) => {
      window.clearTimeout(timer);
      window.removeEventListener("beatframe:dropped", done);
      const paths = (ev as CustomEvent<string[]>).detail;
      if (paths.length) resolve(paths);
      else reject(new Error("Could not read the dropped files. Use the Add buttons instead."));
    };
    const timer = window.setTimeout(() => done(new CustomEvent("beatframe:dropped", { detail: [] })), 5000);
    window.addEventListener("beatframe:dropped", done);
  });
}

/**
 * Accept files dropped anywhere on the window (also stops the browser from opening them in place
 * of the app). A drop zone that handled the drop itself calls preventDefault() and is skipped here.
 * Returns whether files are being dragged over the window.
 */
export function useWindowFileDrop(onDrop: () => void): boolean {
  const [over, setOver] = useState(false);
  const cb = useRef(onDrop);
  cb.current = onDrop;
  useEffect(() => {
    let leave = 0;
    const dragover = (e: DragEvent) => {
      if (!isFileDrag(e.dataTransfer)) return;
      e.preventDefault();
      e.dataTransfer!.dropEffect = "copy";
      setOver(true);
      // dragover repeats while over the window; when it stops, the drag has left or was cancelled
      window.clearTimeout(leave);
      leave = window.setTimeout(() => setOver(false), 400);
    };
    const drop = (e: DragEvent) => {
      if (!isFileDrag(e.dataTransfer)) return;
      window.clearTimeout(leave);
      setOver(false);
      if (e.defaultPrevented) return;
      e.preventDefault();
      cb.current();
    };
    window.addEventListener("dragover", dragover);
    window.addEventListener("drop", drop);
    return () => {
      window.clearTimeout(leave);
      window.removeEventListener("dragover", dragover);
      window.removeEventListener("drop", drop);
    };
  }, []);
  return over;
}
