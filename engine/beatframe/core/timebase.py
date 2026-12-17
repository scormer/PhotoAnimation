"""Exact rational timebase helpers — prevents float accumulation drift across cuts."""

from __future__ import annotations

from fractions import Fraction


def seconds_to_frame(seconds: float, fps: tuple[int, int], offset_ms: float = 0.0) -> int:
    """Quantize a time in seconds (plus optional sync offset ms) to the nearest integer frame."""
    t_adj = max(0.0, seconds + offset_ms / 1000.0)
    rate = fps[0] / fps[1]
    return int(round(t_adj * rate))


def frame_to_seconds(frame: int, fps: tuple[int, int]) -> float:
    """Convert an integer frame count to exact floating-point seconds."""
    return float(Fraction(frame * fps[1], fps[0]))


def frame_to_fcpxml(frame: int, fps: tuple[int, int]) -> str:
    """Format an integer frame index/duration as an exact FCPXML rational string (e.g. '150/60s')."""
    if frame == 0:
        return "0s"
    frac = Fraction(frame * fps[1], fps[0])
    if frac.denominator == 1:
        return f"{frac.numerator}s"
    return f"{frac.numerator}/{frac.denominator}s"


def frame_duration_fcpxml(fps: tuple[int, int]) -> str:
    """Return FCPXML frameDuration attribute (e.g. '1/60s' or '1001/30000s')."""
    frac = Fraction(fps[1], fps[0])
    return f"{frac.numerator}/{frac.denominator}s"
