"""Shared motion easing and linear-edge rect interpolation (matches WebGL2 preview & NLEs)."""

from __future__ import annotations

from beatframe.schema.planning import EaseType


def apply_ease(u: float, ease: EaseType | str, clamp_bounds: bool = True) -> float:
    """Evaluate one of the 4 NLE-compatible easing curves."""
    t = max(0.0, min(1.0, u)) if clamp_bounds else u
    e = ease.value if isinstance(ease, EaseType) else str(ease)
    if e == EaseType.EASE_IN.value:
        return t * t if 0.0 <= t <= 1.0 else t
    if e == EaseType.EASE_OUT.value:
        return 1.0 - (1.0 - t) * (1.0 - t) if 0.0 <= t <= 1.0 else t
    if e == EaseType.EASE_IN_OUT.value:
        if t <= 0.0 or t >= 1.0:
            return t
        return 3.0 * t * t - 2.0 * t * t * t
    return t


def interpolate_rect(
    start: list[float],
    end: list[float],
    u: float,
    ease: EaseType | str = EaseType.LINEAR,
    *,
    handle_mode: str = "clamp",
) -> tuple[float, float, float, float]:
    """Interpolate normalized rect edges linearly (guarantees face safety at all intermediate frames)."""
    clamp_u = handle_mode != "extrapolate"
    t = apply_ease(u, ease, clamp_bounds=clamp_u)
    x = start[0] + (end[0] - start[0]) * t
    y = start[1] + (end[1] - start[1]) * t
    w = start[2] + (end[2] - start[2]) * t
    h = start[3] + (end[3] - start[3]) * t
    # Safety clamp inside [0, 1] so extrapolated handles never expose black borders
    w = max(1e-4, min(1.0, w))
    h = max(1e-4, min(1.0, h))
    x = max(0.0, min(1.0 - w, x))
    y = max(0.0, min(1.0 - h, y))
    return (float(x), float(y), float(w), float(h))
