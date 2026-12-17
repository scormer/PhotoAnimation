"""Shared continuous shot-duration function d*(t, k) (PRD §9.1)."""

from __future__ import annotations

import numpy as np

from beatframe.schema.music import MusicMap
from beatframe.schema.project import PaceMode

PACE_EXPONENT_BOUNDS: dict[str, tuple[float, float]] = {
    PaceMode.RELAXED.value: (2.0, 5.0),  # 4..32 beats
    PaceMode.BALANCED.value: (1.0, 4.0),  # 2..16 beats
    PaceMode.ENERGETIC.value: (0.0, 3.0),  # 1..8 beats
}


def resolved_pace_bounds(pace: PaceMode | str, I_glob: float) -> tuple[float, float]:
    """Return (Lmin, Lmax) beat-exponent bounds; Auto shifts Balanced by global character I_glob."""
    key = pace.value if isinstance(pace, PaceMode) else str(pace)
    if key == PaceMode.AUTO.value:
        # Calm songs (I_glob -> 0) shift toward Relaxed; aggressive songs (I_glob -> 1) shift toward Energetic
        shift = (0.5 - float(np.clip(I_glob, 0.0, 1.0))) * 1.6
        lmin = float(np.clip(1.0 + shift, 0.0, 2.2))
        lmax = float(np.clip(4.0 + shift, 2.8, 5.2))
        return lmin, lmax
    return PACE_EXPONENT_BOUNDS.get(key, (1.0, 4.0))


def preferred_duration_s(
    music_map: MusicMap,
    t: float,
    pace: PaceMode | str = PaceMode.AUTO,
    *,
    weight: float = 1.0,
    d_min_s: float = 0.5,
    d_max_s: float = 10.0,
    intensity_override: float | None = None,
) -> float:
    """Compute preferred shot duration d*(t, k) clamped in seconds for octave-error immunity."""
    lmin, lmax = resolved_pace_bounds(pace, music_map.I_glob)
    inten = music_map.intensity_at(t) if intensity_override is None else float(intensity_override)
    inten = float(np.clip(inten, 0.0, 1.0))
    beats_star = 2.0 ** (lmax - inten * (lmax - lmin))
    beat_period = music_map.beat_period_at(t)
    raw_d = beats_star * beat_period * max(0.5, min(2.0, weight))
    return float(np.clip(raw_d, d_min_s, d_max_s))
