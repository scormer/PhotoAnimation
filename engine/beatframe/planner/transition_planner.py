"""Swappable TransitionPlanner plugins: style × intensity × boundary matrix (PRD §11.2)."""

from __future__ import annotations

from beatframe.core.registry import registry
from beatframe.core.timebase import seconds_to_frame
from beatframe.schema.music import MusicMap
from beatframe.schema.planning import (
    ExportClass,
    TransitionAnchor,
    TransitionPlan,
    TransitionType,
)
from beatframe.schema.project import TransitionStyle


@registry.register(
    slot="transition_planner",
    name="style_intensity_matrix",
    version="1.0.0",
    licence="MIT",
    description="Auto-selects cuts, dissolves, dips, and chorus flashes from style × intensity × boundary.",
    tags=("transitions",),
)
class StyleIntensityTransitionPlanner:
    def plan(
        self,
        shots_meta: list[dict],
        music_map: MusicMap,
        *,
        style: TransitionStyle = TransitionStyle.MIXED,
        fps: tuple[int, int] = (60, 1),
        existing_locked: dict[str, TransitionPlan] | None = None,
    ) -> list[TransitionPlan]:
        locked_map = existing_locked or {}
        plans: list[TransitionPlan] = []
        fancy_count = 0
        prev_was_fancy = False
        prev_section = ""

        for idx, meta in enumerate(shots_meta):
            sid = meta["id"]
            if sid in locked_map and locked_map[sid].locked:
                plans.append(locked_map[sid])
                prev_section = meta.get("section_label", "")
                continue

            if idx == 0:
                plans.append(
                    TransitionPlan(
                        type=TransitionType.CUT,
                        frames=0,
                        anchor=TransitionAnchor.CENTER,
                        export_class=ExportClass.COMPATIBLE,
                    )
                )
                prev_section = meta.get("section_label", "")
                continue

            if style == TransitionStyle.CUTS_ONLY:
                plans.append(TransitionPlan(type=TransitionType.CUT, frames=0))
                prev_section = meta.get("section_label", "")
                continue

            inten = float(meta["intensity"])
            sec = meta.get("section_label", "")
            is_sec_start = sec != prev_section and bool(sec)
            is_chorus_start = is_sec_start and sec == "chorus"
            beat_s = music_map.beat_period_at(float(meta["start_s"]))
            shorter_frames = min(
                int(meta["duration_frames"]), int(shots_meta[idx - 1]["duration_frames"])
            )
            max_trans_frames = max(0, int(shorter_frames * 0.40))

            t_type = TransitionType.CUT
            beats_len = 0.0
            exp_cls = ExportClass.COMPATIBLE

            if is_chorus_start:
                if style == TransitionStyle.SMOOTH:
                    t_type, beats_len = TransitionType.DISSOLVE, 0.5
                elif not prev_was_fancy and (fancy_count / max(1, len(shots_meta))) < 0.18:
                    t_type, beats_len, exp_cls = TransitionType.FLASH, 0.25, ExportClass.BAKE_ONLY
                else:
                    t_type, beats_len = TransitionType.CUT, 0.0
            elif is_sec_start:
                if style == TransitionStyle.SMOOTH:
                    t_type, beats_len = TransitionType.DIP_BLACK, 1.5
                elif style == TransitionStyle.MIXED:
                    t_type, beats_len = TransitionType.DISSOLVE, 1.0
                else:
                    t_type, beats_len = TransitionType.CUT, 0.0
            else:
                if style == TransitionStyle.SMOOTH:
                    t_type = TransitionType.DISSOLVE
                    beats_len = 1.5 if inten < 0.4 else (1.0 if inten < 0.7 else 0.5)
                elif style == TransitionStyle.PUNCHY:
                    t_type, beats_len = TransitionType.CUT, 0.0
                else:  # MIXED
                    if inten < 0.4:
                        t_type, beats_len = TransitionType.DISSOLVE, 1.0
                    elif inten < 0.7:
                        if idx % 2 == 0:
                            t_type, beats_len = TransitionType.DISSOLVE, 0.5
                        else:
                            t_type, beats_len = TransitionType.CUT, 0.0
                    else:
                        t_type, beats_len = TransitionType.CUT, 0.0

            frames = seconds_to_frame(beats_len * beat_s, fps) if beats_len > 0 else 0
            if t_type == TransitionType.FLASH:
                frames = max(2, min(6, frames))
            frames = min(frames, max_trans_frames)
            if frames < 2:
                t_type = TransitionType.CUT
                frames = 0
                exp_cls = ExportClass.COMPATIBLE

            is_fancy = t_type in (
                TransitionType.FLASH,
                TransitionType.DIP_BLACK,
                TransitionType.DIP_WHITE,
            )
            if is_fancy:
                fancy_count += 1
            prev_was_fancy = is_fancy
            prev_section = sec

            plans.append(
                TransitionPlan(
                    type=t_type,
                    frames=frames,
                    anchor=TransitionAnchor.CENTER,
                    export_class=exp_cls,
                    locked=False,
                )
            )
        return plans


@registry.register(
    slot="transition_planner",
    name="loudness_adaptive",
    version="1.0.0",
    licence="MIT",
    description=(
        "muvee-like: soft passages dissolve over ~1 beat, loud passages flash/dip to white on the "
        "beat, chorus entrances flash, section changes dip. Loudness is judged relative to the song."
    ),
    tags=("transitions", "loudness", "default"),
)
class LoudnessAdaptiveTransitionPlanner:
    """Transition type & length chosen from song-relative loudness, section boundaries and style.

    Calibrated on a muvee Reveal render (Classic Vanilla): ~1-beat dissolves in quiet passages,
    white flashes in loud ones; transition peaks sit on the beat (center anchor on a beat cut).
    """

    def __init__(self, soft_quantile: float = 0.40, loud_quantile: float = 0.70) -> None:
        self.soft_q = float(soft_quantile)
        self.loud_q = float(loud_quantile)

    def plan(
        self,
        shots_meta: list[dict],
        music_map: MusicMap,
        *,
        style: TransitionStyle = TransitionStyle.MIXED,
        fps: tuple[int, int] = (60, 1),
        existing_locked: dict[str, TransitionPlan] | None = None,
    ) -> list[TransitionPlan]:
        import numpy as np

        locked_map = existing_locked or {}
        if not shots_meta:
            return []
        inten = np.array([float(m["intensity"]) for m in shots_meta])
        soft_thr = float(np.quantile(inten, self.soft_q))
        loud_thr = float(np.quantile(inten, self.loud_q))
        # A song with almost no dynamics: treat everything as "mid"
        if loud_thr - soft_thr < 0.03:
            soft_thr, loud_thr = -1.0, 2.0

        plans: list[TransitionPlan] = []
        prev_section = shots_meta[0].get("section_label", "")
        last_fancy_idx = -99
        for idx, meta in enumerate(shots_meta):
            sid = meta["id"]
            sec = meta.get("section_label", "")
            if sid in locked_map and locked_map[sid].locked:
                plans.append(locked_map[sid])
                prev_section = sec
                continue
            if idx == 0 or style == TransitionStyle.CUTS_ONLY:
                plans.append(TransitionPlan(type=TransitionType.CUT, frames=0))
                prev_section = sec
                continue

            level = float(meta["intensity"])
            loud = level >= loud_thr
            soft = level <= soft_thr
            sec_start = bool(sec) and sec != prev_section
            beat_s = music_map.beat_period_at(float(meta["start_s"]))
            shorter = min(int(meta["duration_frames"]), int(shots_meta[idx - 1]["duration_frames"]))
            max_frames = max(0, int(shorter * 0.45))

            t_type, beats_len = TransitionType.CUT, 0.0
            if sec_start and sec == "chorus" and style != TransitionStyle.SMOOTH:
                t_type, beats_len = TransitionType.FLASH, 0.5
            elif sec_start:
                t_type = (
                    TransitionType.DIP_BLACK
                    if (soft or style == TransitionStyle.SMOOTH)
                    else (TransitionType.DIP_WHITE)
                )
                beats_len = 1.5 if style == TransitionStyle.SMOOTH else 1.0
            elif style == TransitionStyle.SMOOTH:
                t_type = TransitionType.DISSOLVE
                beats_len = 1.5 if soft else (1.0 if not loud else 0.5)
            elif style == TransitionStyle.PUNCHY:
                if loud and idx - last_fancy_idx >= 2:
                    t_type, beats_len = TransitionType.FLASH, 0.5
            else:  # MIXED: the muvee-like default
                if soft:
                    t_type, beats_len = TransitionType.DISSOLVE, 1.0
                elif loud:
                    # Alternate white dips with hard cuts so loud passages stay punchy, not washed out
                    if idx - last_fancy_idx >= 2:
                        t_type, beats_len = TransitionType.DIP_WHITE, 0.75
                else:
                    t_type, beats_len = TransitionType.DISSOLVE, 0.5

            frames = seconds_to_frame(beats_len * beat_s, fps) if beats_len > 0 else 0
            if t_type == TransitionType.FLASH:
                frames = max(4, frames)
            frames = min(frames, max_frames)
            if frames < 2:
                t_type, frames = TransitionType.CUT, 0
            if t_type in (TransitionType.FLASH, TransitionType.DIP_WHITE, TransitionType.DIP_BLACK):
                last_fancy_idx = idx
            plans.append(
                TransitionPlan(
                    type=t_type,
                    frames=frames,
                    anchor=TransitionAnchor.CENTER,
                    export_class=(
                        ExportClass.BAKE_ONLY
                        if t_type == TransitionType.FLASH
                        else ExportClass.COMPATIBLE
                    ),
                    locked=False,
                )
            )
            prev_section = sec
        return plans


@registry.register(
    slot="transition_planner",
    name="cuts_only",
    version="1.0.0",
    licence="MIT",
    description="Hard cuts only (100% NLE-compatible baseline).",
)
class CutsOnlyTransitionPlanner:
    def plan(
        self,
        shots_meta: list[dict],
        music_map: MusicMap,
        *,
        style: TransitionStyle = TransitionStyle.CUTS_ONLY,
        fps: tuple[int, int] = (60, 1),
        existing_locked: dict[str, TransitionPlan] | None = None,
    ) -> list[TransitionPlan]:
        return [TransitionPlan(type=TransitionType.CUT, frames=0) for _ in shots_meta]
