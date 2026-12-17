"""Swappable CutPlanner plugins: Numba DP cut planner (PRD §9.3), greedy snap, and Flow mode."""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
from numba import njit

from beatframe.core.registry import registry
from beatframe.core.timebase import seconds_to_frame
from beatframe.planner.pace import preferred_duration_s
from beatframe.schema.music import BeatPoint, MusicMap, RhythmMode
from beatframe.schema.planning import CutAnchor
from beatframe.schema.project import PaceMode, PhotoAsset
from beatframe.schema.vision import ImageAnalysis


@dataclass
class PlannedCutSlot:
    asset_id: str
    in_frame: int
    out_frame: int
    start_s: float
    end_s: float
    anchor: CutAnchor
    section_label: str
    intensity: float
    locked: bool = False


@njit(cache=True)
def _dp_solve_numba(
    T: np.ndarray,
    S: np.ndarray,
    strong_prefix: np.ndarray,
    d_star_base: np.ndarray,
    weights: np.ndarray,
    d_min: float,
    d_max: float,
    alpha: float,
    beta: float,
    gamma: float,
) -> np.ndarray:
    """O(N * M * W) dynamic programming cut solver (PRD §9.3).

    Returns array of length N+1 containing chosen candidate indices [0, ..., M].
    """
    N = len(weights)
    M = len(T) - 1
    INF = 1e30
    F = np.full((N + 1, M + 1), INF, dtype=np.float64)
    P = np.full((N + 1, M + 1), -1, dtype=np.int32)
    F[0, 0] = 0.0

    for k in range(1, N + 1):
        w_k = weights[k - 1]
        for j in range(1, M + 1):
            t_j = T[j]
            s_j = S[j]
            best_val = INF
            best_i = -1
            for i in range(j - 1, -1, -1):
                delta = t_j - T[i]
                if delta < d_min:
                    continue
                if delta > d_max:
                    break
                prev = F[k - 1, i]
                if prev >= INF * 0.5:
                    continue
                # Midpoint preferred duration
                mid_idx = (i + j) // 2
                target_d = d_star_base[mid_idx] * w_k
                if target_d < d_min:
                    target_d = d_min
                elif target_d > d_max:
                    target_d = d_max
                lr = math.log(delta / target_d)
                # Prefix sum of strong boundaries strictly inside (i, j)
                cross_pen = strong_prefix[j] - strong_prefix[i + 1]
                cost = prev + alpha * lr * lr - beta * s_j + gamma * cross_pen
                if cost < best_val:
                    best_val = cost
                    best_i = i
            F[k, j] = best_val
            P[k, j] = best_i

    out = np.zeros(N + 1, dtype=np.int32)
    if F[N, M] >= INF * 0.5:
        out[0] = -1  # Signal infeasible under current bounds
        return out

    cur = M
    out[N] = M
    for k in range(N, 0, -1):
        cur = P[k, cur]
        out[k - 1] = cur
    return out


def _section_label_at(music_map: MusicMap, t: float) -> tuple[str, float]:
    for sec in music_map.sections:
        if sec.start <= t < sec.end:
            return sec.label, sec.intensity
    if music_map.sections:
        last = music_map.sections[-1]
        return last.label, last.intensity
    return "main", music_map.I_glob


def _anchor_level(bp: BeatPoint) -> str:
    if bp.s >= 0.95:
        return "section"
    if bp.s >= 0.80:
        return "phrase"
    if bp.pos == 1 and not bp.is_offbeat:
        return "downbeat"
    if bp.is_offbeat:
        return "offbeat"
    return "beat"


def _build_window_candidates(
    music_map: MusicMap,
    t_start: float,
    t_end: float,
) -> list[BeatPoint]:
    """Slice MusicMap candidates into [t_start, t_end] with forced endpoints c_0 and c_M."""
    inner = [c for c in music_map.candidates if t_start + 0.08 < c.t < t_end - 0.08]
    start_bp = BeatPoint(t=t_start, frame=0, conf=1.0, pos=1, s=1.0, impact=0.0)
    end_bp = BeatPoint(t=t_end, frame=0, conf=1.0, pos=1, s=1.0, impact=0.0)
    cands = [start_bp, *inner, end_bp]
    # Deduplicate near-identical timestamps (< 40 ms) keeping stronger candidate
    dedup: list[BeatPoint] = [cands[0]]
    for c in cands[1:]:
        if c.t - dedup[-1].t < 0.04:
            if c.s > dedup[-1].s and dedup[-1].t != t_start:
                dedup[-1] = c
        else:
            dedup.append(c)
    if dedup[-1].t != t_end:
        dedup[-1] = end_bp
    return dedup


def _quantize_slots(
    asset_ids: list[str],
    cut_times: list[float],
    cut_cands: list[BeatPoint],
    music_map: MusicMap,
    fps: tuple[int, int],
    sync_offset_ms: float,
    base_start_s: float,
) -> list[PlannedCutSlot]:
    """Quantize cut times to exact integer frames relative to timeline start (0 drift)."""
    t0 = cut_times[0]
    frames = [
        seconds_to_frame(
            t - t0, fps, offset_ms=sync_offset_ms if 0 < idx < len(cut_times) - 1 else 0.0
        )
        for idx, t in enumerate(cut_times)
    ]
    # Enforce strictly increasing frame indices (min 1 frame per shot)
    frames[0] = 0
    total_frames = max(len(asset_ids), seconds_to_frame(cut_times[-1] - t0, fps))
    frames[-1] = total_frames
    for i in range(1, len(frames) - 1):
        frames[i] = max(frames[i - 1] + 1, min(frames[-1] - (len(frames) - 1 - i), frames[i]))

    slots: list[PlannedCutSlot] = []
    for k, aid in enumerate(asset_ids):
        s_t = cut_times[k]
        e_t = cut_times[k + 1]
        mid_t = 0.5 * (s_t + e_t)
        sec_label, _ = _section_label_at(music_map, mid_t)
        inten = music_map.intensity_at(mid_t)
        cand = cut_cands[k]
        anchor = CutAnchor(
            beat_index=k,
            level=_anchor_level(cand),
            beat_time_s=round(s_t - base_start_s, 4),
            strength=round(cand.s, 4),
        )
        slots.append(
            PlannedCutSlot(
                asset_id=aid,
                in_frame=frames[k],
                out_frame=frames[k + 1],
                start_s=round(s_t, 4),
                end_s=round(e_t, 4),
                anchor=anchor,
                section_label=sec_label,
                intensity=round(inten, 4),
            )
        )
    return slots


@registry.register(
    slot="cut_planner",
    name="dp_beat_hierarchy",
    version="1.0.0",
    licence="MIT",
    description="Numba DP cut planner distributing photos non-evenly by song intensity & beat hierarchy.",
    tags=("dp", "numba", "non-even"),
)
class DpBeatHierarchyCutPlanner:
    """PRD §9.3 DP cut planner with section-smoothed d*(t) and non-even chorus/verse pacing."""

    def __init__(
        self,
        alpha_duration: float = 1.0,
        beta_beat_strength: float = 0.6,
        gamma_section_crossing: float = 2.0,
        d_min_s: float = 0.5,
        d_max_s: float = 10.0,
        rhythm_smoothing: str = "section_dstar",
    ) -> None:
        self.alpha = float(alpha_duration)
        self.beta = float(beta_beat_strength)
        self.gamma = float(gamma_section_crossing)
        self.d_min_s = float(d_min_s)
        self.d_max_s = float(d_max_s)
        self.rhythm_smoothing = str(rhythm_smoothing)

    def plan(
        self,
        music_map: MusicMap,
        assets: list[PhotoAsset],
        analyses: dict[str, ImageAnalysis],
        *,
        pace: PaceMode = PaceMode.AUTO,
        fps: tuple[int, int] = (60, 1),
        range_in_s: float | None = None,
        range_out_s: float | None = None,
        sync_offset_ms: float = 0.0,
    ) -> list[PlannedCutSlot]:
        active = [a for a in assets if not a.excluded]
        if not active:
            return []

        t_start = music_map.trim_in_s if range_in_s is None else float(range_in_s)
        t_end = music_map.trim_out_s if range_out_s is None else float(range_out_s)
        dur = max(0.5, t_end - t_start)

        if len(active) == 1:
            bp0 = BeatPoint(t=t_start, s=1.0)
            return _quantize_slots(
                [active[0].id],
                [t_start, t_end],
                [bp0, bp0],
                music_map,
                fps,
                sync_offset_ms,
                t_start,
            )

        cands = _build_window_candidates(music_map, t_start, t_end)
        # Ensure we have enough candidates for N shots
        if len(cands) - 1 < len(active):
            uniform_t = np.linspace(t_start, t_end, len(active) + 1)
            cands = [BeatPoint(t=float(t), s=0.6) for t in uniform_t]

        T = np.array([c.t for c in cands], dtype=np.float64)
        S = np.array([c.s for c in cands], dtype=np.float64)
        M = len(cands) - 1

        # Strong boundary prefix sum (s >= 0.85) so inner loop is O(1)
        strong_vals = np.where(S >= 0.85, S, 0.0)
        strong_prefix = np.zeros(M + 2, dtype=np.float64)
        strong_prefix[1:] = np.cumsum(strong_vals)

        # Compute base d*(t) at each candidate index
        d_star_base = np.zeros(M + 1, dtype=np.float64)
        for idx, t in enumerate(T):
            if self.rhythm_smoothing == "section_dstar":
                _, sec_i = _section_label_at(music_map, float(t))
                inten = 0.65 * sec_i + 0.35 * music_map.intensity_at(float(t))
            else:
                inten = music_map.intensity_at(float(t))
            d_star_base[idx] = preferred_duration_s(
                music_map,
                float(t),
                pace,
                weight=1.0,
                d_min_s=self.d_min_s,
                d_max_s=self.d_max_s,
                intensity_override=inten,
            )

        weights = np.array(
            [
                analyses[a.id].weight_hint * (1.2 if a.is_hero else 1.0)
                if a.id in analyses
                else 1.0
                for a in active
            ],
            dtype=np.float64,
        )

        # Adapt bounds smoothly if user has extreme N outside default [d_min, d_max]
        avg_d = dur / len(active)
        d_min = min(self.d_min_s, max(0.15, avg_d * 0.45))
        d_max = max(self.d_max_s, avg_d * 2.5)

        chosen: np.ndarray | None = None
        for _attempt in range(4):
            res = _dp_solve_numba(
                T,
                S,
                strong_prefix,
                d_star_base,
                weights,
                d_min,
                d_max,
                self.alpha,
                self.beta,
                self.gamma,
            )
            if res[0] != -1:
                chosen = res
                break
            d_min = max(0.08, d_min * 0.6)
            d_max = max(d_max * 1.6, dur)

        if chosen is None:
            # Ultimate safety fallback: intensity-weighted continuous allocation snapped to candidates
            return GreedyBeatSnapCutPlanner(d_min_s=d_min, d_max_s=d_max).plan(
                music_map,
                active,
                analyses,
                pace=pace,
                fps=fps,
                range_in_s=t_start,
                range_out_s=t_end,
                sync_offset_ms=sync_offset_ms,
            )

        cut_times = [float(T[int(idx)]) for idx in chosen]
        cut_cands = [cands[int(idx)] for idx in chosen]
        return _quantize_slots(
            [a.id for a in active], cut_times, cut_cands, music_map, fps, sync_offset_ms, t_start
        )


@registry.register(
    slot="cut_planner",
    name="greedy_beat_snap",
    version="1.0.0",
    licence="MIT",
    description="Fast non-DP intensity-weighted greedy beat-snapping baseline (for A/B benchmarking).",
    tags=("baseline", "greedy"),
)
class GreedyBeatSnapCutPlanner:
    def __init__(self, d_min_s: float = 0.5, d_max_s: float = 10.0) -> None:
        self.d_min_s = float(d_min_s)
        self.d_max_s = float(d_max_s)

    def plan(
        self,
        music_map: MusicMap,
        assets: list[PhotoAsset],
        analyses: dict[str, ImageAnalysis],
        *,
        pace: PaceMode = PaceMode.AUTO,
        fps: tuple[int, int] = (60, 1),
        range_in_s: float | None = None,
        range_out_s: float | None = None,
        sync_offset_ms: float = 0.0,
    ) -> list[PlannedCutSlot]:
        active = [a for a in assets if not a.excluded]
        if not active:
            return []
        t_start = music_map.trim_in_s if range_in_s is None else float(range_in_s)
        t_end = music_map.trim_out_s if range_out_s is None else float(range_out_s)
        cands = _build_window_candidates(music_map, t_start, t_end)
        T = np.array([c.t for c in cands], dtype=np.float64)

        # Integrate 1 / d*(t) cumulative density so high-intensity sections receive more photos
        n = len(active)
        grid = np.linspace(t_start, t_end, max(200, n * 8))
        inv_d = np.array(
            [
                1.0
                / preferred_duration_s(
                    music_map, float(t), pace, d_min_s=self.d_min_s, d_max_s=self.d_max_s
                )
                for t in grid
            ],
            dtype=np.float64,
        )
        cdf = np.cumsum(inv_d)
        cdf = (cdf - cdf[0]) / max(1e-9, cdf[-1] - cdf[0])
        target_fracs = np.linspace(0.0, 1.0, n + 1)
        raw_times = np.interp(target_fracs, cdf, grid)

        cut_times = [t_start]
        cut_cands = [cands[0]]
        for k in range(1, n):
            idx = int(np.argmin(np.abs(T - raw_times[k])))
            t_snap = float(T[idx])
            if t_snap <= cut_times[-1] + 0.05:
                t_snap = float(raw_times[k])
            cut_times.append(min(t_end - 0.05 * (n - k), t_snap))
            cut_cands.append(cands[idx])
        cut_times.append(t_end)
        cut_cands.append(cands[-1])
        return _quantize_slots(
            [a.id for a in active], cut_times, cut_cands, music_map, fps, sync_offset_ms, t_start
        )


@registry.register(
    slot="cut_planner",
    name="flow_mode_planner",
    version="1.0.0",
    licence="MIT",
    description="Smooth phrase/onset pacing for low-clarity or ambient tracks (PRD §8.6).",
    tags=("flow", "ambient"),
)
class FlowModeCutPlanner:
    def __init__(self, d_min_s: float = 1.5, d_max_s: float = 12.0) -> None:
        self.d_min_s = float(d_min_s)
        self.d_max_s = float(d_max_s)

    def plan(
        self,
        music_map: MusicMap,
        assets: list[PhotoAsset],
        analyses: dict[str, ImageAnalysis],
        *,
        pace: PaceMode = PaceMode.RELAXED,
        fps: tuple[int, int] = (60, 1),
        range_in_s: float | None = None,
        range_out_s: float | None = None,
        sync_offset_ms: float = 0.0,
    ) -> list[PlannedCutSlot]:
        # Delegate to DP with stronger section-crossing avoidance and relaxed pace bias
        effective_pace = PaceMode.RELAXED if music_map.mode == RhythmMode.FLOW else pace
        planner = DpBeatHierarchyCutPlanner(
            alpha_duration=1.2,
            beta_beat_strength=0.4,
            gamma_section_crossing=2.5,
            d_min_s=self.d_min_s,
            d_max_s=self.d_max_s,
        )
        return planner.plan(
            music_map,
            assets,
            analyses,
            pace=effective_pace,
            fps=fps,
            range_in_s=range_in_s,
            range_out_s=range_out_s,
            sync_offset_ms=sync_offset_ms,
        )
