import React, { useEffect, useState } from "react";
import { Loader, Progress, Stack, Text } from "@mantine/core";

interface Props {
  message: string | null;
  /** Optional 0..1 progress for long jobs. */
  progress?: number | null;
}

/**
 * Full-window blocking overlay with a spinner while the engine is computing
 * (re-plan, photo add/remove/reorder, analysis, ...). Shown after a short delay
 * so that very fast operations don't flicker.
 */
export const BusyOverlay: React.FC<Props> = ({ message, progress }) => {
  const [visible, setVisible] = useState(false);
  useEffect(() => {
    if (!message) {
      setVisible(false);
      return;
    }
    const t = window.setTimeout(() => setVisible(true), 180);
    return () => window.clearTimeout(t);
  }, [message]);

  if (!message) return null;
  return (
    <div
      role="alertdialog"
      aria-busy="true"
      aria-label={message}
      // Always capture input while busy (even during the short pre-show delay)
      onMouseDown={(e) => e.stopPropagation()}
      onKeyDown={(e) => e.stopPropagation()}
      style={{
        position: "fixed",
        inset: 0,
        zIndex: 10000,
        display: "flex",
        alignItems: "center",
        justifyContent: "center",
        background: visible ? "rgba(5, 8, 14, 0.55)" : "transparent",
        backdropFilter: visible ? "blur(1px)" : undefined,
        cursor: "progress",
        transition: "background 120ms",
      }}
    >
      {visible && (
        <Stack
          align="center"
          gap="sm"
          style={{
            background: "#161a24",
            border: "1px solid #2b3242",
            borderRadius: 12,
            padding: "22px 30px",
            minWidth: 280,
            boxShadow: "0 10px 40px rgba(0,0,0,0.5)",
          }}
        >
          <Loader size="lg" />
          <Text size="sm" ta="center">
            {message}
          </Text>
          {progress != null && <Progress value={Math.round(progress * 100)} w={220} />}
        </Stack>
      )}
    </div>
  );
};
