import React from "react";
import { Kbd, Stack, Text } from "@mantine/core";

/** How-to hints, kept out of the work area: shown in the "Tips & shortcuts" section of the left rail. */
const SECTIONS: { title: string; tips: [React.ReactNode, string][] }[] = [
  {
    title: "Playback",
    tips: [
      [<Kbd key="k">Space</Kbd>, "play / pause"],
      [<Kbd key="k">F</Kbd>, "full-screen preview (or double-click it)"],
      [<Kbd key="k">Esc</Kbd>, "leave full screen"],
      ["Click / drag", "the ruler or waveform to seek"],
    ],
  },
  {
    title: "Music timeline",
    tips: [
      ["Wheel", "zoom at the mouse"],
      ["Shift+wheel", "scroll along the song"],
      ["Drag ◆", "move a cut (snaps to beats; hold Alt for free)"],
      ["Double-click", "a shot to open the start/end editor"],
      ["Drop a song", "on the window to change the music; photos and locked edits are kept"],
    ],
  },
  {
    title: "Photos",
    tips: [
      ["Drag", "to reorder (the video is re-cut)"],
      ["Drop files", "from Explorer to add them at that spot; only new photos are analyzed"],
      ["Ctrl / Shift+click", "select several"],
      [<Kbd key="k">Del</Kbd>, "remove the selected photos"],
      ["Double-click", "a photo to edit its framing"],
    ],
  },
  {
    title: "Start / end framing",
    tips: [
      ["Green / red box", "where the shot starts / ends"],
      ["Drag a box", "move it; drag its corners to resize"],
      ["Double-click", "the picture for the full editor"],
      ["Lock", "keeps your framing when you re-plan"],
    ],
  },
  {
    title: "Project",
    tips: [
      [<Kbd key="k">Ctrl+S</Kbd>, "save"],
      [<Kbd key="k">Ctrl+Shift+S</Kbd>, "save as"],
      [<Kbd key="k">Ctrl+O</Kbd>, "open"],
    ],
  },
];

export const HelpTips: React.FC = () => (
  <Stack gap={10}>
    {SECTIONS.map((sec) => (
      <Stack key={sec.title} gap={3}>
        <Text size="xs" fw={600} c="gray.4">
          {sec.title}
        </Text>
        {sec.tips.map(([what, does], i) => (
          <Text key={i} size="xs" c="dimmed" lh={1.35}>
            <Text span size="xs" c="gray.3" fw={500}>
              {what}
            </Text>{" "}
            {does}
          </Text>
        ))}
      </Stack>
    ))}
  </Stack>
);
