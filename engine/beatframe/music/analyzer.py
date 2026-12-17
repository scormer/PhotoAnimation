"""MusicAnalyzer orchestrator: wires modular audio plugins & builds cached MusicMap."""

from __future__ import annotations

from typing import Any

import numpy as np
import soundfile as sf

from beatframe.core.cache import ContentCache
from beatframe.core.config import PipelineConfig
from beatframe.core.registry import hash_params, registry
from beatframe.core.timebase import seconds_to_frame
from beatframe.ingest.audio import DecodedAudioInfo
from beatframe.music.protocols import BeatTrackResult, ClarityResult, IntensityResult, SectionResult
from beatframe.schema.music import BeatPoint, EnergyTier, MusicMap, RhythmMode


def _energy_tier(val: float) -> EnergyTier:
    if val < 0.35:
        return EnergyTier.CALM
    if val < 0.70:
        return EnergyTier.MEDIUM
    return EnergyTier.HIGH


def _build_candidates(
    beats: BeatTrackResult,
    sections: SectionResult,
    intensity: IntensityResult,
    clarity: ClarityResult,
    duration_s: float,
    fps: tuple[int, int],
) -> tuple[list[BeatPoint], list[BeatPoint], list[float]]:
    """Build metrical beat points and full weighted cut candidate grid (PRD §8.5)."""
    section_starts = [s.start for s in sections.sections]
    drop_times = [e.t for e in intensity.events if e.type == "drop"]
    phrase_starts = sections.phrase_starts

    def _interp_intensity(t: float) -> float:
        if len(intensity.times) == 0:
            return intensity.I_glob
        return float(np.clip(np.interp(t, intensity.times, intensity.values), 0.0, 1.0))

    def _impact_near(t: float) -> float:
        if len(beats.onset_times) == 0:
            return 0.0
        idx = int(np.searchsorted(beats.onset_times, t))
        lo = max(0, idx - 2)
        hi = min(len(beats.onset_env), idx + 3)
        return float(np.max(beats.onset_env[lo:hi])) if hi > lo else 0.0

    def _near_any(t: float, targets: list[float], tol: float = 0.09) -> bool:
        return any(abs(t - x) <= tol for x in targets)

    beat_points: list[BeatPoint] = []
    candidates: list[BeatPoint] = []
    intensity_per_beat: list[float] = []

    if clarity.mode == RhythmMode.FLOW and len(beats.accent_times) < max(4, int(duration_s / 6.0)):
        # Ambient pseudo-phrase grid every ~3 seconds (PRD §8.6)
        grid = np.arange(0.0, duration_s, 3.0)
        for idx, t in enumerate(grid):
            iv = _interp_intensity(float(t))
            bp = BeatPoint(
                t=round(float(t), 4),
                frame=seconds_to_frame(float(t), fps),
                conf=0.5,
                pos=1,
                s=0.85 if idx % 2 == 0 else 0.65,
                impact=0.0,
                tier=_energy_tier(iv),
            )
            beat_points.append(bp)
            candidates.append(bp)
            intensity_per_beat.append(round(iv, 4))
        return beat_points, candidates, intensity_per_beat

    pos_in_bar = 1
    meter = max(2, beats.meter)
    n_beats = len(beats.beat_times)

    for i in range(n_beats):
        t = float(beats.beat_times[i])
        conf = float(beats.beat_confidences[i])
        is_db = bool(beats.downbeat_mask[i])
        if is_db:
            pos_in_bar = 1
        elif i > 0:
            pos_in_bar = (pos_in_bar % meter) + 1

        impact = _impact_near(t)
        iv = _interp_intensity(t)

        # Base strength hierarchy (PRD §8.5)
        if _near_any(t, section_starts) or _near_any(t, drop_times):
            base_s = 1.00
        elif _near_any(t, phrase_starts):
            base_s = 0.85
        elif is_db:
            base_s = 0.70
        elif meter == 4 and pos_in_bar == 3:
            base_s = 0.55
        else:
            base_s = 0.50

        is_accent = _near_any(t, beats.accent_times.tolist(), tol=0.06)
        s_final = min(1.0, (base_s + (0.20 * impact if is_accent else 0.0)) * (0.5 + 0.5 * conf))

        bp = BeatPoint(
            t=round(t, 4),
            frame=seconds_to_frame(t, fps),
            conf=round(conf, 4),
            pos=pos_in_bar,
            s=round(s_final, 4),
            impact=round(impact, 4),
            tier=_energy_tier(iv),
            is_offbeat=False,
            is_accent=is_accent,
        )
        beat_points.append(bp)
        candidates.append(bp)
        intensity_per_beat.append(round(iv, 4))

        # Half-beat / off-beat candidate between beat i and beat i+1
        if i + 1 < n_beats:
            t_mid = 0.5 * (t + float(beats.beat_times[i + 1]))
            mid_impact = _impact_near(t_mid)
            mid_accent = _near_any(t_mid, beats.accent_times.tolist(), tol=0.05)
            mid_s = min(
                0.80, (0.25 + (0.20 * mid_impact if mid_accent else 0.0)) * (0.5 + 0.5 * conf)
            )
            candidates.append(
                BeatPoint(
                    t=round(t_mid, 4),
                    frame=seconds_to_frame(t_mid, fps),
                    conf=round(conf * 0.85, 4),
                    pos=pos_in_bar,
                    s=round(mid_s, 4),
                    impact=round(mid_impact, 4),
                    tier=_energy_tier(_interp_intensity(t_mid)),
                    is_offbeat=True,
                    is_accent=mid_accent,
                )
            )

    candidates.sort(key=lambda c: c.t)
    return beat_points, candidates, intensity_per_beat


class MusicAnalyzer:
    """Modular Music Map orchestrator resolving every sub-stage from StageRegistry."""

    def __init__(self, config: PipelineConfig, cache: ContentCache) -> None:
        self.config = config
        self.cache = cache

    def analyze(
        self,
        decoded: DecodedAudioInfo,
        *,
        fps: tuple[int, int] = (60, 1),
        use_cache: bool = True,
    ) -> MusicMap:
        beat_res = registry.resolve_from_config(self.config, "music", "beat_tracker")
        sec_res = registry.resolve_from_config(self.config, "music", "section_segmenter")
        int_res = registry.resolve_from_config(self.config, "music", "intensity_model")
        clar_res = registry.resolve_from_config(self.config, "music", "clarity_gate")

        provider_trace: dict[str, Any] = {
            "beat_tracker": beat_res.trace_dict(),
            "section_segmenter": sec_res.trace_dict(),
            "intensity_model": int_res.trace_dict(),
            "clarity_gate": clar_res.trace_dict(),
        }
        composite_id = "+".join(
            [
                beat_res.spec.name,
                sec_res.spec.name,
                int_res.spec.name,
                clar_res.spec.name,
            ]
        )
        composite_ver = "+".join(
            [
                beat_res.spec.version,
                sec_res.spec.version,
                int_res.spec.version,
                clar_res.spec.version,
            ]
        )
        cfg_hash = hash_params(
            {
                "beat": beat_res.params,
                "sec": sec_res.params,
                "int": int_res.params,
                "clar": clar_res.params,
                "fps": fps,
            }
        )

        if use_cache:
            cached = self.cache.get_json(
                asset_hash=decoded.sha256,
                stage="music_map",
                provider_id=composite_id,
                provider_version=composite_ver,
                config_hash=cfg_hash,
            )
            if cached is not None:
                return MusicMap.model_validate(cached)

        audio_stereo, sr = sf.read(str(decoded.wav_path), dtype="float32", always_2d=True)
        y_mono = audio_stereo.mean(axis=1)

        beat_out: BeatTrackResult = beat_res.instance.track(decoded.wav_path, y_mono, sr)
        int_out: IntensityResult = int_res.instance.estimate(audio_stereo, y_mono, sr, beat_out)
        sec_out: SectionResult = sec_res.instance.segment(y_mono, sr, beat_out, int_out)
        clar_out: ClarityResult = clar_res.instance.evaluate(beat_out, decoded.duration_s)

        beat_points, candidates, intensity_per_beat = _build_candidates(
            beat_out, sec_out, int_out, clar_out, decoded.duration_s, fps
        )

        # Snap trim_in to first audible downbeat with pre-roll if dead air was detected (IM-7)
        trim_in = decoded.trim_in_s
        if trim_in > 0.0:
            db_after = [b.t for b in beat_points if b.pos == 1 and b.t >= trim_in]
            if db_after and db_after[0] - trim_in <= 2.5:
                trim_in = max(0.0, round(db_after[0] - 0.15, 3))

        music_map = MusicMap(
            audio_sha256=decoded.sha256,
            duration_s=round(decoded.duration_s, 4),
            trim_in_s=trim_in,
            trim_out_s=round(decoded.trim_out_s, 4),
            fade_out_s=decoded.fade_out_s,
            tempo_bpm=beat_out.tempo_bpm,
            meter=beat_out.meter,
            lufs=int_out.lufs,
            lra=int_out.lra,
            clarity=clar_out.clarity,
            mode=clar_out.mode,
            I_glob=int_out.I_glob,
            beats=beat_points,
            candidates=candidates,
            sections=sec_out.sections,
            phrase_starts=sec_out.phrase_starts,
            intensity_times=[round(float(t), 3) for t in int_out.times],
            intensity_values=[round(float(v), 4) for v in int_out.values],
            intensity_per_beat=intensity_per_beat,
            events=int_out.events,
            warnings=clar_out.warnings,
            provider_trace=provider_trace,
        )

        if use_cache:
            self.cache.put_json(
                asset_hash=decoded.sha256,
                stage="music_map",
                provider_id=composite_id,
                provider_version=composite_ver,
                config_hash=cfg_hash,
                data=music_map.model_dump(mode="json", by_alias=True),
            )
        return music_map
