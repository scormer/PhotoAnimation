"""Swappable ClarityGate plugins: rhythmic clarity → Beat mode vs Flow mode (PRD §8.6)."""

from __future__ import annotations

import numpy as np

from beatframe.core.registry import registry
from beatframe.music.protocols import BeatTrackResult, ClarityResult
from beatframe.schema.music import RhythmMode


@registry.register(
    slot="clarity_gate",
    name="peak_ibi_stability",
    version="1.0.0",
    licence="MIT",
    description="Sliding 8-bar beat activation × IBI stability gate (Beat mode vs Flow mode).",
    tags=("clarity", "flow-mode"),
)
class PeakIbiStabilityGate:
    def __init__(self, flow_threshold: float = 0.35, ambient_onset_floor: float = 0.15) -> None:
        self.flow_threshold = float(flow_threshold)
        self.ambient_onset_floor = float(ambient_onset_floor)

    def evaluate(self, beats: BeatTrackResult, duration_s: float) -> ClarityResult:
        warnings = list(beats.warnings)
        if len(beats.beat_times) < 4:
            warnings.append("Ambient track detected — using smooth phrase pacing.")
            return ClarityResult(clarity=0.1, mode=RhythmMode.FLOW, warnings=warnings)

        ibis = np.diff(beats.beat_times)
        mean_ibi = float(np.mean(ibis)) + 1e-6
        cv_ibi = float(np.std(ibis) / mean_ibi)
        stability = float(np.clip(1.0 - cv_ibi, 0.0, 1.0))
        mean_conf = float(np.mean(beats.beat_confidences))
        clarity = float(np.clip(mean_conf * stability, 0.0, 1.0))

        # Identify local low-clarity regions over ~8-bar windows
        low_regions: list[tuple[float, float]] = []
        win_beats = max(8, beats.meter * 4)
        for i in range(0, max(1, len(beats.beat_times) - win_beats), win_beats // 2):
            seg_t = beats.beat_times[i : i + win_beats]
            seg_c = beats.beat_confidences[i : i + win_beats]
            if len(seg_t) < 4:
                continue
            seg_ibis = np.diff(seg_t)
            seg_stab = float(np.clip(1.0 - np.std(seg_ibis) / (np.mean(seg_ibis) + 1e-6), 0.0, 1.0))
            local_clarity = float(np.mean(seg_c)) * seg_stab
            if local_clarity < self.flow_threshold:
                low_regions.append((round(float(seg_t[0]), 3), round(float(seg_t[-1]), 3)))

        mode = RhythmMode.FLOW if clarity < self.flow_threshold else RhythmMode.BEAT
        if mode == RhythmMode.FLOW:
            mean_onset = float(np.mean(beats.onset_env)) if len(beats.onset_env) else 0.0
            if mean_onset < self.ambient_onset_floor:
                warnings.append("Ambient track detected — using smooth phrase pacing.")
            else:
                warnings.append("Low rhythmic clarity — Flow mode recommended.")

        return ClarityResult(
            clarity=round(clarity, 4),
            mode=mode,
            low_clarity_regions=low_regions,
            warnings=warnings,
        )


@registry.register(
    slot="clarity_gate",
    name="always_beat",
    version="1.0.0",
    licence="MIT",
    description="Always enforce Beat mode regardless of rhythmic clarity.",
)
class AlwaysBeatGate:
    def evaluate(self, beats: BeatTrackResult, duration_s: float) -> ClarityResult:
        return ClarityResult(clarity=1.0, mode=RhythmMode.BEAT)
