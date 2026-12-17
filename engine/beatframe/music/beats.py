"""Swappable BeatTracker plugins: Beat This! (MIT) and librosa PLP/beat_track (ISC)."""

from __future__ import annotations

from pathlib import Path

import librosa
import numpy as np

from beatframe.core.registry import registry
from beatframe.music.protocols import BeatTrackResult


def _compute_onsets_and_accents(
    y: np.ndarray, sr: int, hop_length: int = 512
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Percussive spectral-flux onset envelope + adaptive MAD-threshold accents (PRD §8.1)."""
    _, y_perc = librosa.effects.hpss(y)
    onset_env = librosa.onset.onset_strength(y=y_perc, sr=sr, hop_length=hop_length)
    times = librosa.frames_to_time(np.arange(len(onset_env)), sr=sr, hop_length=hop_length)

    if len(onset_env) == 0 or float(np.max(onset_env)) <= 1e-9:
        return (
            times,
            np.zeros_like(onset_env),
            np.array([], dtype=np.float64),
            np.array([], dtype=np.float64),
        )

    p95 = float(np.percentile(onset_env, 95)) + 1e-9
    norm_env = np.clip(onset_env / p95, 0.0, 1.0)

    # Adaptive threshold: median + 2.5 * MAD (resilient to compressed loud masters)
    med = float(np.median(onset_env))
    mad = float(np.median(np.abs(onset_env - med))) + 1e-6
    thresh = med + 2.5 * mad

    peaks = librosa.util.peak_pick(
        onset_env,
        pre_max=3,
        post_max=3,
        pre_avg=5,
        post_avg=5,
        delta=max(0.05, thresh - med),
        wait=max(2, int(0.12 * sr / hop_length)),
    )
    valid_peaks = [p for p in peaks if onset_env[p] >= thresh]
    accent_times = times[valid_peaks] if valid_peaks else np.array([], dtype=np.float64)
    accent_strengths = norm_env[valid_peaks] if valid_peaks else np.array([], dtype=np.float64)
    return (
        times,
        norm_env.astype(np.float64),
        accent_times.astype(np.float64),
        accent_strengths.astype(np.float64),
    )


def _infer_downbeats_from_beats(
    beat_times: np.ndarray,
    onset_times: np.ndarray,
    onset_env: np.ndarray,
    preferred_meter: int = 4,
) -> tuple[np.ndarray, int]:
    """Estimate downbeat phase and meter (4/4 vs 3/4) from beat-synchronous percussive energy."""
    n = len(beat_times)
    if n == 0:
        return np.array([], dtype=bool), preferred_meter

    # Sample onset strength in a ±40ms window around each beat
    beat_energy = np.zeros(n, dtype=np.float64)
    for i, t in enumerate(beat_times):
        mask = (onset_times >= t - 0.04) & (onset_times <= t + 0.04)
        if np.any(mask):
            beat_energy[i] = float(np.max(onset_env[mask]))

    best_meter = preferred_meter
    best_phase = 0
    best_score = -1.0
    for meter in (4, 3):
        if n < meter * 2:
            continue
        for phase in range(meter):
            db_vals = beat_energy[phase::meter]
            other_mask = np.ones(n, dtype=bool)
            other_mask[phase::meter] = False
            other_vals = beat_energy[other_mask]
            score = float(np.mean(db_vals)) - float(np.mean(other_vals))
            if meter == 4:
                score += 0.03  # gentle prior toward 4/4 when ambiguous
            if score > best_score:
                best_score = score
                best_meter = meter
                best_phase = phase

    downbeat_mask = np.zeros(n, dtype=bool)
    downbeat_mask[best_phase::best_meter] = True
    return downbeat_mask, best_meter


def _check_beat_this() -> tuple[bool, str]:
    try:
        import beat_this.inference  # type: ignore  # noqa: F401
        import torch  # type: ignore  # noqa: F401

        return True, "beat_this + torch available"
    except ImportError as exc:
        return False, f"beat_this or torch not installed ({exc})"


@registry.register(
    slot="beat_tracker",
    name="beat_this",
    version="1.0.0",
    licence="MIT",
    requires_gpu=False,
    description="CPJKU Beat This! neural beat/downbeat tracker (dbn=False, MIT weights).",
    availability_check=_check_beat_this,
    tags=("neural", "beats", "downbeats"),
)
class BeatThisTracker:
    def __init__(self, checkpoint: str = "final0", device: str = "auto") -> None:
        self.checkpoint = checkpoint
        self.device = device

    def track(self, wav_path: Path, y: np.ndarray, sr: int) -> BeatTrackResult:
        import torch  # type: ignore
        from beat_this.inference import File2Beats  # type: ignore

        dev = "cuda" if (self.device != "cpu" and torch.cuda.is_available()) else "cpu"
        # Explicitly disable DBN so madmom (CC BY-NC-SA models) is never invoked (PRD §8.1)
        predictor = File2Beats(checkpoint_path=self.checkpoint, device=dev, dbn=False)
        try:
            beats, downbeats = predictor(str(wav_path))
        finally:
            # The model is rebuilt per song; give its GPU memory back so photo analysis, the
            # preview and the MP4 export don't compete with PyTorch's idle cache.
            del predictor
            if dev == "cuda":
                torch.cuda.empty_cache()
        beat_times = np.asarray(beats, dtype=np.float64)
        downbeat_times = np.asarray(downbeats, dtype=np.float64)

        onset_times, onset_env, accent_times, accent_strengths = _compute_onsets_and_accents(y, sr)

        downbeat_mask = np.zeros(len(beat_times), dtype=bool)
        for db in downbeat_times:
            if len(beat_times) > 0:
                idx = int(np.argmin(np.abs(beat_times - db)))
                if abs(beat_times[idx] - db) <= 0.08:
                    downbeat_mask[idx] = True

        # Infer meter from median beat count between consecutive downbeats
        db_indices = np.where(downbeat_mask)[0]
        if len(db_indices) >= 2:
            diffs = np.diff(db_indices)
            meter = int(np.clip(round(float(np.median(diffs))), 2, 7))
        else:
            downbeat_mask, meter = _infer_downbeats_from_beats(beat_times, onset_times, onset_env)

        ibis = np.diff(beat_times)
        valid_ibis = ibis[(ibis > 0.2) & (ibis < 2.0)]
        tempo_bpm = float(60.0 / np.median(valid_ibis)) if len(valid_ibis) > 0 else 120.0
        beat_conf = np.full(len(beat_times), 0.92, dtype=np.float64)

        return BeatTrackResult(
            beat_times=beat_times,
            beat_confidences=beat_conf,
            downbeat_mask=downbeat_mask,
            meter=meter,
            tempo_bpm=round(tempo_bpm, 2),
            onset_times=onset_times,
            onset_env=onset_env,
            accent_times=accent_times,
            accent_strengths=accent_strengths,
        )


@registry.register(
    slot="beat_tracker",
    name="librosa_plp",
    version="1.0.1",
    licence="ISC",
    requires_gpu=False,
    description="Librosa PLP + percussive onset beat tracker (CPU-fast, handles tempo drift).",
    tags=("dsp", "fallback", "cpu"),
)
class LibrosaPlpBeatTracker:
    def __init__(self, hop_length: int = 512) -> None:
        self.hop_length = int(hop_length)

    def track(self, wav_path: Path, y: np.ndarray, sr: int) -> BeatTrackResult:
        onset_times, onset_env, accent_times, accent_strengths = _compute_onsets_and_accents(
            y, sr, hop_length=self.hop_length
        )
        duration_s = len(y) / float(sr)

        if float(np.max(onset_env)) < 1e-4 or duration_s < 1.0:
            # Ambient / silent fallback: synthetic 120 BPM low-confidence grid
            beat_times = np.arange(0.0, duration_s, 0.5, dtype=np.float64)
            downbeat_mask = (np.arange(len(beat_times)) % 4) == 0
            return BeatTrackResult(
                beat_times=beat_times,
                beat_confidences=np.full(len(beat_times), 0.15, dtype=np.float64),
                downbeat_mask=downbeat_mask,
                meter=4,
                tempo_bpm=120.0,
                onset_times=onset_times,
                onset_env=onset_env,
                accent_times=accent_times,
                accent_strengths=accent_strengths,
                warnings=["Very weak percussive energy; low beat confidence."],
            )

        # Predominant Local Pulse handles tempo drift better than fixed-tempo tracking
        pulse = librosa.beat.plp(onset_envelope=onset_env, sr=sr, hop_length=self.hop_length)
        plp_frames = np.flatnonzero(librosa.util.localmax(pulse))
        tempo_arr, bt_frames = librosa.beat.beat_track(
            onset_envelope=onset_env, sr=sr, hop_length=self.hop_length
        )
        tempo_val = float(np.atleast_1d(tempo_arr)[0])
        if not np.isfinite(tempo_val) or tempo_val < 40.0 or tempo_val > 240.0:
            tempo_val = 120.0

        # PLP local maxima often include half-beat pulse peaks (2x tempo octave error), so only use
        # them when their implied tempo agrees with beat_track's global estimate; else use beat_track.
        chosen_frames = bt_frames
        if len(plp_frames) >= max(4, int(duration_s * 0.4)) and len(bt_frames) >= 2:
            plp_ibi = float(np.median(np.diff(plp_frames))) * self.hop_length / sr
            plp_bpm = 60.0 / max(1e-6, plp_ibi)
            if abs(plp_bpm / tempo_val - 1.0) <= 0.08:
                chosen_frames = plp_frames
        elif len(bt_frames) < 2:
            chosen_frames = plp_frames
        beat_times = librosa.frames_to_time(chosen_frames, sr=sr, hop_length=self.hop_length)
        beat_times = np.asarray(beat_times, dtype=np.float64)

        if len(beat_times) < 2:
            period = 60.0 / tempo_val
            beat_times = np.arange(0.0, duration_s, period, dtype=np.float64)

        # Derive per-beat confidence from pulse peak height & onset agreement
        pulse_max = float(np.max(pulse)) + 1e-9
        beat_conf = np.zeros(len(beat_times), dtype=np.float64)
        for idx, t in enumerate(beat_times):
            f_idx = int(np.clip(round(t * sr / self.hop_length), 0, len(pulse) - 1))
            lo = max(0, f_idx - 2)
            hi = min(len(pulse), f_idx + 3)
            p_h = float(np.max(pulse[lo:hi])) / pulse_max
            o_h = float(np.max(onset_env[lo:hi]))
            beat_conf[idx] = float(np.clip(0.6 * p_h + 0.4 * o_h, 0.1, 1.0))

        # Recompute tempo from median IBI so local tempo drift is reflected accurately
        ibis = np.diff(beat_times)
        valid_ibis = ibis[(ibis > 0.22) & (ibis < 1.8)]
        if len(valid_ibis) >= 2:
            tempo_val = float(60.0 / np.median(valid_ibis))

        downbeat_mask, meter = _infer_downbeats_from_beats(beat_times, onset_times, onset_env)

        return BeatTrackResult(
            beat_times=beat_times,
            beat_confidences=beat_conf,
            downbeat_mask=downbeat_mask,
            meter=meter,
            tempo_bpm=round(tempo_val, 2),
            onset_times=onset_times,
            onset_env=onset_env,
            accent_times=accent_times,
            accent_strengths=accent_strengths,
        )
