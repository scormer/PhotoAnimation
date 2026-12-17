"""Swappable IntensityEstimator plugins: Two-level LRA-adaptive model (PRD §8.4) + RMS baseline."""

from __future__ import annotations

import librosa
import numpy as np
import pyloudnorm as pyln

from beatframe.core.registry import registry
from beatframe.music.protocols import BeatTrackResult, IntensityResult
from beatframe.schema.music import MusicEvent


def _norm_percentile(arr: np.ndarray, lo: float = 10.0, hi: float = 95.0) -> np.ndarray:
    if len(arr) == 0:
        return arr
    p_lo = float(np.percentile(arr, lo))
    p_hi = float(np.percentile(arr, hi))
    if p_hi - p_lo < 1e-6:
        return np.full_like(arr, 0.5, dtype=np.float64)
    return np.clip((arr - p_lo) / (p_hi - p_lo), 0.0, 1.0)


def _bar_boundaries(beats: BeatTrackResult, duration_s: float) -> np.ndarray:
    db_times = beats.beat_times[beats.downbeat_mask]
    if len(db_times) < 2:
        step = max(1.0, 4.0 * 60.0 / max(beats.tempo_bpm, 40.0))
        edges = np.arange(0.0, duration_s, step, dtype=np.float64)
    else:
        edges = db_times
    if len(edges) == 0 or edges[0] > 0.1:
        edges = np.concatenate([[0.0], edges])
    if edges[-1] < duration_s - 0.1:
        edges = np.concatenate([edges, [duration_s]])
    return edges


@registry.register(
    slot="intensity_model",
    name="two_level_lra",
    version="1.0.0",
    licence="MIT",
    description="Two-level loudness-invariant intensity (I_glob character + LRA-adaptive I_rel).",
    tags=("intensity", "lra", "mastering-invariant"),
)
class TwoLevelLraIntensityEstimator:
    """PRD §8.4: Global aggressiveness I_glob (LUFS-free) + LRA-adaptive local I_rel(t)."""

    def __init__(
        self,
        lambda_global: float = 0.50,
        lra_floor: float = 3.0,
        lra_span: float = 6.0,
        drop_delta: float = 0.25,
    ) -> None:
        self.lambda_global = float(lambda_global)
        self.lra_floor = float(lra_floor)
        self.lra_span = max(0.5, float(lra_span))
        self.drop_delta = float(drop_delta)

    def estimate(
        self,
        audio_stereo: np.ndarray,
        y_mono: np.ndarray,
        sr: int,
        beats: BeatTrackResult,
    ) -> IntensityResult:
        duration_s = len(y_mono) / float(sr)

        # 1. Integrated loudness (LUFS) & Loudness Range (LRA) via ITU-R BS.1770
        meter = pyln.Meter(sr)
        try:
            lufs = float(meter.integrated_loudness(audio_stereo))
            if not np.isfinite(lufs):
                lufs = -24.0
        except Exception:
            rms_all = float(np.sqrt(np.mean(y_mono * y_mono) + 1e-12))
            lufs = 20.0 * np.log10(rms_all + 1e-12)

        # Short-term (3s) loudness blocks to estimate LRA robustly
        win_3s = min(len(audio_stereo), int(sr * 3.0))
        hop_1s = max(1, int(sr * 1.0))
        st_lufs: list[float] = []
        if len(audio_stereo) >= max(int(sr * 0.5), win_3s):
            for start in range(0, len(audio_stereo) - win_3s + 1, hop_1s):
                seg = audio_stereo[start : start + win_3s]
                try:
                    val = float(meter.integrated_loudness(seg))
                    if np.isfinite(val) and val > -60.0:
                        st_lufs.append(val)
                except Exception:
                    pass
        if len(st_lufs) >= 3:
            lra = float(max(0.0, np.percentile(st_lufs, 95) - np.percentile(st_lufs, 10)))
        else:
            lra = 6.0

        # 2. Per-bar features (L, P, D, B) — all mastering-loudness invariant!
        edges = _bar_boundaries(beats, duration_s)
        n_bars = max(1, len(edges) - 1)
        bar_midpoints = 0.5 * (edges[:-1] + edges[1:])

        # HPSS once across the song
        y_harm, y_perc = librosa.effects.hpss(y_mono)
        hop = 512
        rms_total = librosa.feature.rms(y=y_mono, hop_length=hop)[0]
        rms_perc = librosa.feature.rms(y=y_perc, hop_length=hop)[0]
        rms_harm = librosa.feature.rms(y=y_harm, hop_length=hop)[0]
        centroid = librosa.feature.spectral_centroid(y=y_mono, sr=sr, hop_length=hop)[0]
        flatness = librosa.feature.spectral_flatness(y=y_mono, hop_length=hop)[0]
        frame_times = librosa.frames_to_time(np.arange(len(rms_total)), sr=sr, hop_length=hop)

        # Loudness in dB (relative within track, never absolute LUFS in I_glob)
        loud_db = 20.0 * np.log10(rms_total + 1e-7)
        perc_ratio_frames = rms_perc / (rms_perc + rms_harm + 1e-7)
        # Brightness / aggressiveness indicator (normalized by Nyquist, independent of gain!)
        nyq = sr * 0.5
        bright_frames = np.clip(
            0.65 * (centroid / (nyq * 0.35)) + 0.35 * (flatness * 4.0), 0.0, 1.0
        )

        L_bar = np.zeros(n_bars, dtype=np.float64)
        P_bar = np.zeros(n_bars, dtype=np.float64)
        D_abs_bar = np.zeros(n_bars, dtype=np.float64)
        B_abs_bar = np.zeros(n_bars, dtype=np.float64)

        for i in range(n_bars):
            t0, t1 = edges[i], edges[i + 1]
            dur = max(0.1, t1 - t0)
            fmask = (frame_times >= t0) & (frame_times < t1)
            if np.any(fmask):
                L_bar[i] = float(np.mean(loud_db[fmask]))
                P_bar[i] = float(np.mean(perc_ratio_frames[fmask]))
                B_abs_bar[i] = float(np.mean(bright_frames[fmask]))
            # Adaptive accent / onset density per second (gain-invariant!)
            omask = (beats.accent_times >= t0) & (beats.accent_times < t1)
            onset_rate = float(np.sum(omask)) / dur
            D_abs_bar[i] = float(np.clip(onset_rate / 4.5, 0.0, 1.0))

        # Level 1: Global character I_glob (deliberately EXCLUDES integrated LUFS)
        tempo_norm = float(np.clip((beats.tempo_bpm - 65.0) / 105.0, 0.0, 1.0))
        I_glob = float(
            np.clip(
                0.30 * float(np.mean(P_bar))
                + 0.25 * float(np.mean(D_abs_bar))
                + 0.25 * float(np.mean(B_abs_bar))
                + 0.20 * tempo_norm,
                0.0,
                1.0,
            )
        )

        # Level 2: Local relative I_rel(t) with LRA-adaptive loudness weighting
        L_rel = _norm_percentile(L_bar)
        P_rel = _norm_percentile(P_bar)
        D_rel = _norm_percentile(D_abs_bar)
        B_rel = _norm_percentile(B_abs_bar)

        w_L = 0.40 * float(np.clip((lra - self.lra_floor) / self.lra_span, 0.0, 1.0))
        rem = 1.0 - w_L
        w_P = rem * 0.40
        w_D = rem * 0.35
        w_B = rem * 0.25

        I_rel_raw = w_L * L_rel + w_P * P_rel + w_D * D_rel + w_B * B_rel
        I_rel = _norm_percentile(I_rel_raw, lo=5.0, hi=95.0)

        lam = float(np.clip(self.lambda_global, 0.0, 1.0))
        I_comb = np.clip(lam * I_glob + (1.0 - lam) * I_rel, 0.0, 1.0)

        # Gentle 3-bar smoothing (preserving sharp jumps at drops)
        if len(I_comb) >= 3:
            smoothed = I_comb.copy()
            for i in range(1, len(I_comb) - 1):
                if abs(I_comb[i] - I_comb[i - 1]) < self.drop_delta:
                    smoothed[i] = 0.2 * I_comb[i - 1] + 0.6 * I_comb[i] + 0.2 * I_comb[i + 1]
            I_comb = smoothed

        # Detect drop and break events across bar boundaries
        events: list[MusicEvent] = []
        for i in range(1, n_bars):
            delta = float(I_comb[i] - I_comb[i - 1])
            if delta >= self.drop_delta:
                events.append(
                    MusicEvent(
                        t=round(float(edges[i]), 3), type="drop", strength=min(1.0, delta * 2.0)
                    )
                )
            elif delta <= -self.drop_delta:
                events.append(
                    MusicEvent(
                        t=round(float(edges[i]), 3),
                        type="break",
                        strength=min(1.0, abs(delta) * 2.0),
                    )
                )

        return IntensityResult(
            lufs=round(lufs, 2),
            lra=round(lra, 2),
            I_glob=round(I_glob, 4),
            times=bar_midpoints,
            values=I_comb,
            events=events,
        )


@registry.register(
    slot="intensity_model",
    name="rms_normalized",
    version="1.0.0",
    licence="MIT",
    description="Simple bar-averaged normalized RMS baseline (useful for A/B benchmarking).",
    tags=("baseline", "rms"),
)
class RmsNormalizedIntensityEstimator:
    def estimate(
        self,
        audio_stereo: np.ndarray,
        y_mono: np.ndarray,
        sr: int,
        beats: BeatTrackResult,
    ) -> IntensityResult:
        duration_s = len(y_mono) / float(sr)
        edges = _bar_boundaries(beats, duration_s)
        n_bars = max(1, len(edges) - 1)
        mids = 0.5 * (edges[:-1] + edges[1:])
        rms_bar = np.zeros(n_bars, dtype=np.float64)
        for i in range(n_bars):
            s0 = int(edges[i] * sr)
            s1 = min(len(y_mono), int(edges[i + 1] * sr))
            seg = y_mono[s0:s1]
            rms_bar[i] = float(np.sqrt(np.mean(seg * seg) + 1e-12)) if len(seg) else 0.0
        normed = _norm_percentile(rms_bar, lo=5.0, hi=95.0)
        return IntensityResult(
            lufs=-14.0,
            lra=6.0,
            I_glob=float(np.clip(np.mean(normed), 0.0, 1.0)),
            times=mids,
            values=normed,
            events=[],
        )
