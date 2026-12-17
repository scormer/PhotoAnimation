"""Swappable FitAdvisor plugins: continuous integral N_ideal = ∫ dt/d*(t) + one-click fixes."""

from __future__ import annotations

import math

import numpy as np

from beatframe.core.registry import registry
from beatframe.planner.pace import preferred_duration_s
from beatframe.schema.music import MusicMap
from beatframe.schema.planning import FitFix, FitReport, FitState
from beatframe.schema.project import PaceMode, PhotoAsset
from beatframe.schema.vision import ImageAnalysis


def _integrate_n_ideal(
    music_map: MusicMap,
    t_start: float,
    t_end: float,
    pace: PaceMode,
    d_min_s: float,
    d_max_s: float,
    dt: float = 0.05,
) -> float:
    if t_end <= t_start:
        return 1.0
    ts = np.arange(t_start, t_end, dt, dtype=np.float64)
    if len(ts) == 0:
        return 1.0
    total = 0.0
    for t in ts:
        total += dt / preferred_duration_s(
            music_map, float(t), pace, d_min_s=d_min_s, d_max_s=d_max_s
        )
    return float(total)


def _format_mmss(seconds: float) -> str:
    s = max(0, int(round(seconds)))
    return f"{s // 60}:{s % 60:02d}"


def _best_trim_target(
    music_map: MusicMap,
    photo_count: int,
    t_start: float,
    t_end: float,
    target_pace: PaceMode,
    d_min_s: float,
    d_max_s: float,
) -> tuple[float, str] | None:
    """Find earliest section or phrase boundary where N_ideal(target_pace) ≈ photo_count."""
    boundaries: list[tuple[float, str]] = []
    for sec in music_map.sections:
        if t_start + 5.0 < sec.end < t_end - 2.0:
            boundaries.append((sec.end, f"end of {sec.label}"))
    for p in music_map.phrase_starts:
        if t_start + 5.0 < p < t_end - 2.0:
            boundaries.append((p, "phrase downbeat"))

    if not boundaries:
        return None

    best_t = None
    best_label = ""
    best_err = float("inf")
    for b_t, label in sorted(boundaries, key=lambda x: x[0]):
        n_est = _integrate_n_ideal(music_map, t_start, b_t, target_pace, d_min_s, d_max_s)
        err = abs(n_est - photo_count)
        if err < best_err:
            best_err = err
            best_t = b_t
            best_label = label

    if best_t is None:
        return None
    return round(best_t, 3), best_label


def _rank_weakest_assets(
    assets: list[PhotoAsset],
    analyses: dict[str, ImageAnalysis],
    drop_count: int,
) -> list[str]:
    """Rank photos to suggest dropping: near-duplicates first, then lowest quality (non-hero)."""
    scored: list[tuple[float, str]] = []
    for asset in assets:
        if asset.excluded or asset.is_hero:
            continue
        ana = analyses.get(asset.id)
        if ana is None:
            score = 0.5
        else:
            dup_penalty = -0.6 if ana.quality.is_near_duplicate_of else 0.0
            face_bonus = 0.25 if ana.faces else 0.0
            score = ana.quality.overall + face_bonus + dup_penalty
        scored.append((score, asset.id))
    scored.sort(key=lambda x: x[0])
    return [aid for _, aid in scored[: max(0, drop_count)]]


@registry.register(
    slot="fit_advisor",
    name="integral_dstar",
    version="1.0.0",
    licence="MIT",
    description="Integrates N_ideal = ∫ dt/d*(t) over the music range and computes concrete fixes.",
    tags=("fit", "pacing"),
)
class IntegralDStarFitAdvisor:
    def __init__(self, d_min_s: float = 0.5, d_max_s: float = 10.0) -> None:
        self.d_min_s = float(d_min_s)
        self.d_max_s = float(d_max_s)

    def evaluate(
        self,
        music_map: MusicMap,
        assets: list[PhotoAsset],
        analyses: dict[str, ImageAnalysis],
        *,
        pace: PaceMode = PaceMode.AUTO,
        range_in_s: float | None = None,
        range_out_s: float | None = None,
    ) -> FitReport:
        t_start = music_map.trim_in_s if range_in_s is None else float(range_in_s)
        t_end = music_map.trim_out_s if range_out_s is None else float(range_out_s)
        dur = max(0.5, t_end - t_start)

        active_assets = [a for a in assets if not a.excluded]
        n = len(active_assets)

        ideal_relaxed = max(
            1,
            round(
                _integrate_n_ideal(
                    music_map, t_start, t_end, PaceMode.RELAXED, self.d_min_s, self.d_max_s
                )
            ),
        )
        ideal_balanced = max(
            1,
            round(
                _integrate_n_ideal(
                    music_map, t_start, t_end, PaceMode.BALANCED, self.d_min_s, self.d_max_s
                )
            ),
        )
        ideal_energetic = max(
            1,
            round(
                _integrate_n_ideal(
                    music_map, t_start, t_end, PaceMode.ENERGETIC, self.d_min_s, self.d_max_s
                )
            ),
        )
        ideal_auto = max(
            1,
            round(
                _integrate_n_ideal(
                    music_map, t_start, t_end, PaceMode.AUTO, self.d_min_s, self.d_max_s
                )
            ),
        )

        ideal_counts = {
            "relaxed": ideal_relaxed,
            "balanced": ideal_balanced,
            "energetic": ideal_energetic,
            "auto": ideal_auto,
        }
        comfort_lo = ideal_relaxed
        comfort_hi = max(comfort_lo, ideal_energetic)
        feas_lo = max(1, math.ceil(dur / self.d_max_s))
        feas_hi = max(feas_lo, math.floor(dur / self.d_min_s))
        avg_s = round(dur / max(1, n), 2)

        fixes: list[FitFix] = []
        if n < comfort_lo:
            state = FitState.TOO_FEW
            msg = (
                f"{n} photos for {_format_mmss(dur)} is thin (~{avg_s:.1f}s each; ideal range "
                f"{comfort_lo}–{comfort_hi}). Pacing won't contrast strongly on the chorus."
            )
            trim_target = _best_trim_target(
                music_map, n, t_start, t_end, PaceMode.BALANCED, self.d_min_s, self.d_max_s
            )
            if trim_target is not None:
                trim_t, desc = trim_target
                fixes.append(
                    FitFix(
                        id="fix_trim_song",
                        action="trim_song",
                        label=f"Trim song to {_format_mmss(trim_t)}",
                        description=f"Trim to {_format_mmss(trim_t)} ({desc}) with a 2.5 s fade-out.",
                        params={"out_s": trim_t, "fade_out_s": 2.5},
                    )
                )
            if pace != PaceMode.RELAXED:
                fixes.append(
                    FitFix(
                        id="fix_pace_relaxed",
                        action="change_pace",
                        label="Switch to Relaxed pace",
                        description=f"Slow cadence (~{ideal_relaxed} ideal photos) so cuts stay on strong downbeats.",
                        params={"pace": PaceMode.RELAXED.value},
                    )
                )
        elif n > comfort_hi:
            state = FitState.TOO_MANY
            msg = (
                f"{n} photos for {_format_mmss(dur)} averages {avg_s:.2f}s each (ideal range "
                f"{comfort_lo}–{comfort_hi}) — cuts will flash very fast."
            )
            target_n = ideal_counts.get(pace.value, ideal_balanced)
            drop_n = max(1, n - target_n)
            drop_ids = _rank_weakest_assets(active_assets, analyses, drop_n)
            if drop_ids:
                fixes.append(
                    FitFix(
                        id="fix_drop_weakest",
                        action="drop_weakest",
                        label=f"Drop {len(drop_ids)} weakest / duplicate photos",
                        description=f"Trim down to ~{n - len(drop_ids)} strongest photos (reviewable).",
                        params={"drop_asset_ids": drop_ids},
                    )
                )
            if pace != PaceMode.ENERGETIC:
                fixes.append(
                    FitFix(
                        id="fix_pace_energetic",
                        action="change_pace",
                        label="Switch to Energetic pace",
                        description=f"Faster cut cadence (up to ~{ideal_energetic} photos).",
                        params={"pace": PaceMode.ENERGETIC.value},
                    )
                )
            fixes.append(
                FitFix(
                    id="fix_keep_all",
                    action="keep_all",
                    label="Keep all photos anyway",
                    description="Keep every photo and tighten durations toward the minimum floor.",
                    params={},
                )
            )
        else:
            state = FitState.GOOD
            msg = (
                f"Great match — {n} photos (~{avg_s:.1f}s each, ideal {comfort_lo}–{comfort_hi}) "
                f"synced to {music_map.tempo_bpm:.0f} BPM ({pace.value.title()})."
            )

        return FitReport(
            photo_count=n,
            music_duration_s=round(dur, 3),
            selected_pace=pace.value,
            ideal_counts=ideal_counts,
            comfort_range=(comfort_lo, comfort_hi),
            feasible_range=(feas_lo, feas_hi),
            state=state,
            avg_seconds_per_photo=avg_s,
            message=msg,
            fixes=fixes,
            provider_id="integral_dstar",
        )


@registry.register(
    slot="fit_advisor",
    name="fixed_bpm_heuristic",
    version="1.0.0",
    licence="MIT",
    description="Simple BPM-only bar count heuristic (benchmark baseline).",
    tags=("baseline",),
)
class FixedBpmFitAdvisor:
    def __init__(self, d_min_s: float = 0.5, d_max_s: float = 10.0) -> None:
        self.d_min_s = float(d_min_s)
        self.d_max_s = float(d_max_s)

    def evaluate(
        self,
        music_map: MusicMap,
        assets: list[PhotoAsset],
        analyses: dict[str, ImageAnalysis],
        *,
        pace: PaceMode = PaceMode.AUTO,
        range_in_s: float | None = None,
        range_out_s: float | None = None,
    ) -> FitReport:
        t_start = music_map.trim_in_s if range_in_s is None else float(range_in_s)
        t_end = music_map.trim_out_s if range_out_s is None else float(range_out_s)
        dur = max(0.5, t_end - t_start)
        active = [a for a in assets if not a.excluded]
        n = len(active)
        bar_s = (60.0 / max(music_map.tempo_bpm, 40.0)) * music_map.meter
        ideal_relaxed = max(1, round(dur / (bar_s * 2.0)))
        ideal_balanced = max(1, round(dur / bar_s))
        ideal_energetic = max(1, round(dur / (bar_s * 0.5)))
        state = (
            FitState.TOO_FEW
            if n < ideal_relaxed
            else (FitState.TOO_MANY if n > ideal_energetic else FitState.GOOD)
        )
        return FitReport(
            photo_count=n,
            music_duration_s=round(dur, 3),
            selected_pace=pace.value,
            ideal_counts={
                "relaxed": ideal_relaxed,
                "balanced": ideal_balanced,
                "energetic": ideal_energetic,
                "auto": ideal_balanced,
            },
            comfort_range=(ideal_relaxed, max(ideal_relaxed, ideal_energetic)),
            feasible_range=(
                max(1, math.ceil(dur / self.d_max_s)),
                max(1, math.floor(dur / self.d_min_s)),
            ),
            state=state,
            avg_seconds_per_photo=round(dur / max(1, n), 2),
            message=f"{n} photos across {_format_mmss(dur)} (BPM heuristic).",
            fixes=[],
            provider_id="fixed_bpm_heuristic",
        )
