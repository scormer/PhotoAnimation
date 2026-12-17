import React, { useEffect, useState } from "react";
import { Badge, Stack, Text, Tooltip } from "@mantine/core";
import { Cpu, Zap } from "lucide-react";
import { api } from "../api/client";
import type { HardwareInfo } from "../types";

const ENCODER_LABEL: Record<string, string> = {
  h264_nvenc: "NVENC",
  h264_amf: "AMD AMF",
  h264_qsv: "Intel QSV",
  libx264: "CPU x264",
};

let cached: Promise<HardwareInfo | null> | null = null;
/** Hardware detected by the engine (fetched once per page load; detection runs at engine start). */
export function useHardware(): HardwareInfo | null {
  const [hw, setHw] = useState<HardwareInfo | null>(null);
  useEffect(() => {
    cached ??= api
      .health()
      .then((h) => h.hardware ?? null)
      .catch(() => null);
    let alive = true;
    void cached.then((h) => alive && setHw(h));
    return () => {
      alive = false;
    };
  }, []);
  return hw;
}

/** "GPU · RTX 4070 Ti · NVENC" / "CPU AI · QSV" with details and install hints on hover. */
export const HardwareBadge: React.FC = () => {
  const hw = useHardware();
  if (!hw) return null;
  const gpuAi = hw.gpu_ai === "cuda";
  const enc = ENCODER_LABEL[hw.video_encoder] ?? hw.video_encoder;
  const gpuName = hw.cuda.name ?? hw.gpus.find((g) => g.vendor !== "software")?.name;
  return (
    <Tooltip
      multiline
      w={340}
      label={
        <Stack gap={4}>
          <Text size="xs" fw={600}>
            {hw.reason}
          </Text>
          <Text size="xs">Graphics: {hw.gpus.map((g) => g.name).join(", ") || "none detected"}</Text>
          <Text size="xs">AI models: {gpuAi ? `GPU (CUDA, ${hw.cuda.name})` : "CPU"}</Text>
          <Text size="xs">Video encoder: {enc}</Text>
          <Text size="xs">"auto" engine profile → {hw.recommended_profile}</Text>
          {hw.hints.map((h) => (
            <Text key={h} size="xs" c="yellow">
              {h}
            </Text>
          ))}
        </Stack>
      }
    >
      <Badge
        variant="light"
        color={gpuAi ? "teal" : hw.hints.length ? "yellow" : "gray"}
        leftSection={gpuAi ? <Zap size={11} /> : <Cpu size={11} />}
        style={{ cursor: "help", textTransform: "none" }}
      >
        {gpuAi ? `GPU · ${gpuName ?? "CUDA"}` : "CPU AI"} · {enc}
      </Badge>
    </Tooltip>
  );
};

/** Profile select label: "auto (→ full_gpu)". */
export const profileLabel = (p: string, hw: HardwareInfo | null) =>
  p === "auto" && hw ? `auto (→ ${hw.recommended_profile})` : p;
