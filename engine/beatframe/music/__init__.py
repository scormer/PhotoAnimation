"""Music analysis package: protocols + swappable beat, section, intensity, and clarity plugins."""

# Import plugins so they auto-register with the global StageRegistry
from beatframe.music import beats, clarity, intensity, sections  # noqa: F401
from beatframe.music.analyzer import MusicAnalyzer
from beatframe.music.protocols import (
    BeatTracker,
    BeatTrackResult,
    ClarityGate,
    ClarityResult,
    IntensityEstimator,
    IntensityResult,
    SectionResult,
    SectionSegmenter,
)

__all__ = [
    "BeatTrackResult",
    "BeatTracker",
    "ClarityGate",
    "ClarityResult",
    "IntensityEstimator",
    "IntensityResult",
    "MusicAnalyzer",
    "SectionResult",
    "SectionSegmenter",
]
