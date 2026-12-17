"""Music analysis schemas (MusicMap and supporting structures)."""

from __future__ import annotations

from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field


class RhythmMode(StrEnum):
    BEAT = "beat"
    FLOW = "flow"


class EnergyTier(StrEnum):
    CALM = "calm"
    MEDIUM = "medium"
    HIGH = "high"


class BeatPoint(BaseModel):
    t: float = Field(..., ge=0.0, description="Time in seconds relative to canonical WAV start")
    frame: int = Field(0, ge=0, description="Quantized frame index at target fps")
    conf: float = Field(1.0, ge=0.0, le=1.0, description="Beat activation confidence")
    pos: int = Field(1, ge=1, description="Beat position within bar (1 = downbeat)")
    s: float = Field(0.5, ge=0.0, le=1.0, description="Metrical candidate strength")
    impact: float = Field(0.0, ge=0.0, le=1.0, description="Local percussive onset impact")
    tier: EnergyTier = Field(EnergyTier.MEDIUM, description="UI energy tier label")
    is_offbeat: bool = Field(False, description="True for half-beat / off-beat candidates")
    is_accent: bool = Field(False, description="True when adaptive onset accent is present")


class MusicSection(BaseModel):
    start: float = Field(..., ge=0.0)
    end: float = Field(..., ge=0.0)
    label: str = Field("section", description="Section label (intro/verse/chorus/bridge/outro/A/B)")
    intensity: float = Field(..., ge=0.0, le=1.0, alias="I")
    cluster_id: int = Field(0, ge=0)

    model_config = {"populate_by_name": True}


class MusicEvent(BaseModel):
    t: float = Field(..., ge=0.0)
    type: str = Field(..., description="drop | break | fade_out | silence_start | silence_end")
    strength: float = Field(1.0, ge=0.0, le=1.0)


# Alias for clarity
BeatEvent = MusicEvent


class MusicMap(BaseModel):
    schema_version: str = "beatframe.music_map/1.0"
    audio_sha256: str = ""
    duration_s: float = Field(..., gt=0.0)
    trim_in_s: float = Field(0.0, ge=0.0)
    trim_out_s: float = Field(..., gt=0.0)
    fade_out_s: float = Field(0.0, ge=0.0)
    tempo_bpm: float = Field(..., gt=0.0)
    meter: int = Field(4, ge=2, le=12)
    lufs: float = Field(-14.0)
    lra: float = Field(6.0, ge=0.0)
    clarity: float = Field(0.8, ge=0.0, le=1.0)
    mode: RhythmMode = RhythmMode.BEAT
    I_glob: float = Field(0.5, ge=0.0, le=1.0)
    beats: list[BeatPoint] = Field(default_factory=list)
    candidates: list[BeatPoint] = Field(
        default_factory=list,
        description="Full cut candidate grid (section starts, downbeats, beats, offbeats, accents)",
    )
    sections: list[MusicSection] = Field(default_factory=list)
    phrase_starts: list[float] = Field(default_factory=list)
    intensity_times: list[float] = Field(default_factory=list)
    intensity_values: list[float] = Field(default_factory=list)
    intensity_per_beat: list[float] = Field(default_factory=list)
    events: list[MusicEvent] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    provider_trace: dict[str, Any] = Field(
        default_factory=dict,
        description="Records exact provider IDs and versions that produced each sub-stage",
    )

    def intensity_at(self, t: float) -> float:
        """Interpolate continuous intensity I(t) in [0, 1] at time t."""
        if not self.intensity_times or not self.intensity_values:
            return self.I_glob
        if t <= self.intensity_times[0]:
            return self.intensity_values[0]
        if t >= self.intensity_times[-1]:
            return self.intensity_values[-1]
        # Binary search
        lo, hi = 0, len(self.intensity_times) - 1
        while lo + 1 < hi:
            mid = (lo + hi) // 2
            if self.intensity_times[mid] <= t:
                lo = mid
            else:
                hi = mid
        t0, t1 = self.intensity_times[lo], self.intensity_times[hi]
        v0, v1 = self.intensity_values[lo], self.intensity_values[hi]
        if t1 <= t0:
            return v0
        frac = (t - t0) / (t1 - t0)
        return float(max(0.0, min(1.0, v0 + frac * (v1 - v0))))

    def beat_period_at(self, t: float) -> float:
        """Return local beat period in seconds near t."""
        if len(self.beats) < 2:
            return 60.0 / max(self.tempo_bpm, 30.0)
        # Find nearest beat interval
        lo, hi = 0, len(self.beats) - 1
        while lo < hi:
            mid = (lo + hi) // 2
            if self.beats[mid].t < t:
                lo = mid + 1
            else:
                hi = mid
        idx = max(1, min(lo, len(self.beats) - 1))
        period = self.beats[idx].t - self.beats[idx - 1].t
        fallback = 60.0 / max(self.tempo_bpm, 30.0)
        if period <= 0.15 or period >= 2.5:
            return fallback
        return float(period)
