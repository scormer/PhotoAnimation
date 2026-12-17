import React, { useState } from "react";
import { Badge, Button, Drawer, Group, Select, Stack, Text } from "@mantine/core";
import type { RegistryResponse } from "../types";
import { HardwareBadge, profileLabel, useHardware } from "../common/HardwareBadge";

interface Props {
  opened: boolean;
  onClose: () => void;
  registry: RegistryResponse | null;
  activeConfig: Record<string, unknown>;
  onApply: (profile: string, overrides: Record<string, string>, reanalyzeMusic: boolean) => void;
}

const SLOT_GROUPS: Array<{ group: string; slot: string; label: string; affectsMusic?: boolean }> = [
  { group: "music", slot: "beat_tracker", label: "Beat & Downbeat Tracker", affectsMusic: true },
  { group: "music", slot: "section_segmenter", label: "Song Section Segmenter", affectsMusic: true },
  { group: "music", slot: "intensity_model", label: "Pace / Intensity Estimator", affectsMusic: true },
  { group: "music", slot: "clarity_gate", label: "Beat vs. Flow Clarity Gate", affectsMusic: true },
  { group: "planner", slot: "fit_advisor", label: "Photo Count Fit Advisor" },
  { group: "planner", slot: "cut_planner", label: "Non-Even Cut Distribution Algorithm" },
  { group: "planner", slot: "framing_planner", label: "Auto Framing Planner" },
  { group: "planner", slot: "transition_planner", label: "Transition Planner" },
  { group: "vision", slot: "face_detector", label: "Face Detector" },
  { group: "vision", slot: "saliency_detector", label: "Saliency / Subject Detector" },
  { group: "vision", slot: "vlm_grounder", label: "VLM Grounder (Local / Cloud Vendor)" },
  { group: "output", slot: "nle_exporter", label: "DaVinci Resolve Exporter Strategy" },
];

export const EngineConfigDrawer: React.FC<Props> = ({
  opened,
  onClose,
  registry,
  activeConfig,
  onApply,
}) => {
  const hw = useHardware();
  const [profile, setProfile] = useState<string>(String(activeConfig.profile ?? "full_gpu"));
  const [selected, setSelected] = useState<Record<string, string>>({});

  if (!registry) return null;

  const handleApply = () => {
    const overrides: Record<string, string> = {};
    let reanalyzeMusic = false;
    for (const item of SLOT_GROUPS) {
      const key = `${item.group}.${item.slot}.provider`;
      if (selected[key]) {
        overrides[key] = selected[key];
        if (item.affectsMusic) reanalyzeMusic = true;
      }
    }
    onApply(profile, overrides, reanalyzeMusic);
    onClose();
  };

  return (
    <Drawer
      opened={opened}
      onClose={onClose}
      title="Modular Engine & AI Provider Configuration"
      position="right"
      size="md"
    >
      <Stack gap="sm">
        <HardwareBadge />
        <Text size="xs" c="dimmed">
          Swap any underlying AI model vendor or planning algorithm live. Stage caching reuses unaffected analyses automatically.
        </Text>

        <Select
          label="Base Pipeline Profile"
          value={profile}
          onChange={(v) => {
            if (v) {
              setProfile(v);
              setSelected({});
            }
          }}
          data={registry.profiles.map((p) => ({ value: p, label: profileLabel(p, hw) }))}
        />

        {SLOT_GROUPS.map((item) => {
          const providers = registry.slots[item.slot] ?? [];
          const key = `${item.group}.${item.slot}.provider`;
          return (
            <Select
              key={key}
              size="xs"
              label={item.label}
              placeholder="(Profile default)"
              clearable
              value={selected[key] ?? null}
              onChange={(v) =>
                setSelected((prev) => {
                  const next = { ...prev };
                  if (v) next[key] = v;
                  else delete next[key];
                  return next;
                })
              }
              data={providers.map((p) => ({
                value: p.name,
                label: `${p.name} [${p.licence}]${p.available ? "" : " (unavailable)"}`,
                disabled: !p.available,
              }))}
            />
          );
        })}

        <Group justify="space-between" mt="md">
          <Badge variant="light" color="teal">
            Permissive Licence Gate Active
          </Badge>
          <Button onClick={handleApply}>Apply & Re-plan</Button>
        </Group>
      </Stack>
    </Drawer>
  );
};
