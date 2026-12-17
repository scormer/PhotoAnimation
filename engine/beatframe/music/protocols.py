"""Typed Protocol interfaces for every swappable music analysis slot."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

import numpy as np

from beatframe.schema.music import MusicEvent, MusicSection, RhythmMode


@dataclass
class BeatTrackResult:
    beat_times: np.ndarray  # shape (B,) seconds
    beat_confidences: np.ndarray  # shape (B,) [0, 1]
    downbeat_mask: np.ndarray  # shape (B,) bool
    meter: int  # e.g. 4 or 3
    tempo_bpm: float
    onset_times: np.ndarray  # shape (T,) seconds
    onset_env: np.ndarray  # shape (T,) normalized [0, 1]
    accent_times: np.ndarray  # adaptive strong onset times
    accent_strengths: np.ndarray  # [0, 1]
    warnings: list[str] = field(default_factory=list)


@dataclass
class SectionResult:
    sections: list[MusicSection]
    phrase_starts: list[float]


@dataclass
class IntensityResult:
    lufs: float
    lra: float
    I_glob: float
    times: np.ndarray  # shape (K,) seconds (bar-level or frame-level)
    values: np.ndarray  # shape (K,) continuous I(t) in [0, 1]
    events: list[MusicEvent] = field(default_factory=list)


@dataclass
class ClarityResult:
    clarity: float
    mode: RhythmMode
    low_clarity_regions: list[tuple[float, float]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


class BeatTracker(Protocol):
    def track(self, wav_path: Path, y: np.ndarray, sr: int) -> BeatTrackResult: ...


class SectionSegmenter(Protocol):
    def segment(
        self,
        y: np.ndarray,
        sr: int,
        beats: BeatTrackResult,
        intensity: IntensityResult,
    ) -> SectionResult: ...


class IntensityEstimator(Protocol):
    def estimate(
        self,
        audio_stereo: np.ndarray,
        y_mono: np.ndarray,
        sr: int,
        beats: BeatTrackResult,
    ) -> IntensityResult: ...


class ClarityGate(Protocol):
    def evaluate(
        self,
        beats: BeatTrackResult,
        duration_s: float,
    ) -> ClarityResult: ...
