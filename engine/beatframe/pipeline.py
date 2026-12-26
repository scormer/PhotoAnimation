"""Headless BeatFrameEngine orchestrator wiring all modular plugins via StageRegistry."""

from __future__ import annotations

import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

# Ensure all built-in plugins are imported and registered
import beatframe.export  # noqa: F401
import beatframe.ingest  # noqa: F401
import beatframe.music  # noqa: F401
import beatframe.planner  # noqa: F401
import beatframe.render  # noqa: F401
import beatframe.vision  # noqa: F401
from beatframe.core.cache import ContentCache
from beatframe.core.commands import max_transition_frames
from beatframe.core.config import PipelineConfig, load_pipeline_config
from beatframe.core.registry import registry
from beatframe.export.fcpxml import ExportPackageResult
from beatframe.ingest.photos import collect_image_paths, ingest_photos_from_paths
from beatframe.music.analyzer import MusicAnalyzer
from beatframe.schema.music import MusicMap
from beatframe.schema.planning import FitReport, Shot, Timeline
from beatframe.schema.project import (
    AudioRange,
    MusicTrackRef,
    OutputSpec,
    PhotoAsset,
    ProjectDocument,
    StyleConfig,
)
from beatframe.schema.vision import ImageAnalysis
from beatframe.vision.analyzer import ImageAnalyzer


def _photo_progress(
    progress_cb: Callable[[str, float], None] | None, start: float, end: float
) -> Callable[[int, int], None] | None:
    """Map per-photo progress (done, total) onto a slice of an overall progress bar."""
    if progress_cb is None:
        return None
    cb = progress_cb

    def report(done: int, total: int) -> None:
        cb(f"Analyzing photo {done} of {total}...", start + (end - start) * done / max(total, 1))

    return report


class BeatFrameEngine:
    """High-level headless orchestrator for analysis, planning, rendering, and NLE export."""

    def __init__(
        self,
        config: PipelineConfig | None = None,
        cache_dir: Path | None = None,
    ) -> None:
        self.config = config or load_pipeline_config("full_gpu")
        self.cache = ContentCache(root=cache_dir)

    def create_project(
        self,
        photo_inputs: list[Path],
        audio_path: Path,
        *,
        name: str = "BeatFrame Project",
        output: OutputSpec | None = None,
        style: StyleConfig | None = None,
        sort_by_exif: bool = True,
        progress_cb: Callable[[str, float], None] | None = None,
    ) -> tuple[ProjectDocument, dict[str, ImageAnalysis]]:
        out_spec = output or OutputSpec()
        style_cfg = style or StyleConfig(licence_profile=self.config.licence_profile)

        track_ref, music_map = self._load_song(audio_path, out_spec.fps, progress_cb)

        if progress_cb:
            progress_cb("Ingesting photos & generating proxies...", 0.45)
        assets_list = ingest_photos_from_paths(photo_inputs, self.cache, sort_by_exif=sort_by_exif)
        if not assets_list:
            raise ValueError("No readable photos found in the provided inputs.")

        if progress_cb:
            progress_cb("Analyzing photo faces, saliency & quality...", 0.65)
        img_analyzer = ImageAnalyzer(self.config, self.cache)
        analyses = img_analyzer.analyze_batch(
            assets_list, progress_cb=_photo_progress(progress_cb, 0.65, 0.85)
        )

        project = ProjectDocument(
            name=name,
            output=out_spec,
            style=style_cfg,
            pipeline_config=self.config.model_dump(mode="json"),
            music=[track_ref],
            assets={a.id: a for a in assets_list},
            asset_order=[a.id for a in assets_list],
            music_map=music_map,
        )

        if progress_cb:
            progress_cb("Planning fit, cuts, framing & transitions...", 0.85)
        self.plan_project(project, analyses)

        if progress_cb:
            progress_cb("Done", 1.0)
        return project, analyses

    def _load_song(
        self,
        audio_path: Path,
        fps: tuple[int, int],
        progress_cb: Callable[[str, float], None] | None = None,
    ) -> tuple[MusicTrackRef, MusicMap]:
        """Decode and analyze a song; its range defaults to the auto-trimmed whole song."""
        if progress_cb:
            progress_cb("Decoding canonical WAV...", 0.05)
        dec_res = registry.resolve_from_config(self.config, "music", "decoder")
        decoded = dec_res.instance.decode(Path(audio_path), self.cache)

        if progress_cb:
            progress_cb("Analyzing music (beats, sections, intensity)...", 0.20)
        music_map = MusicAnalyzer(self.config, self.cache).analyze(decoded, fps=fps)
        track = MusicTrackRef(
            asset="a1",
            wav=str(decoded.wav_path),
            src=str(decoded.src_path),
            sha256=decoded.sha256,
            range=AudioRange(**{"in": music_map.trim_in_s, "out": music_map.trim_out_s}),
            fade_out_s=music_map.fade_out_s if music_map.fade_out_s > 0 else 2.5,
        )
        return track, music_map

    def change_song(
        self,
        project: ProjectDocument,
        analyses: dict[str, ImageAnalysis],
        audio_path: Path,
        *,
        progress_cb: Callable[[str, float], None] | None = None,
    ) -> None:
        """Swap the song and re-cut to it. Photos are not re-analyzed; locked edits are kept.

        The project is only touched once the new song has been decoded and analyzed.
        """
        track, music_map = self._load_song(audio_path, project.output.fps, progress_cb)
        if progress_cb:
            progress_cb("Re-cutting the video to the new song...", 0.9)
        project.music = [track]
        project.music_map = music_map
        self.plan_project(project, analyses)

    def ensure_song_wav(self, project: ProjectDocument) -> None:
        """Re-create the decoded WAV (machine-local cache) if it is gone and the song is not."""
        if not project.music or Path(project.music[0].wav).exists():
            return
        src = Path(project.music[0].src)
        if src.exists():
            dec = registry.resolve_from_config(self.config, "music", "decoder")
            project.music[0].wav = str(dec.instance.decode(src, self.cache).wav_path)

    def evaluate_fit(
        self,
        project: ProjectDocument,
        analyses: dict[str, ImageAnalysis],
    ) -> FitReport:
        assert project.music_map is not None
        fit_res = registry.resolve_from_config(self.config, "planner", "fit_advisor")
        ordered_assets = [
            project.assets[aid] for aid in project.asset_order if aid in project.assets
        ]
        track = project.music[0] if project.music else None
        report: FitReport = fit_res.instance.evaluate(
            project.music_map,
            ordered_assets,
            analyses,
            pace=project.style.pace,
            range_in_s=track.range.in_s if track else project.music_map.trim_in_s,
            range_out_s=track.range.out_s if track else project.music_map.trim_out_s,
        )
        project.fit_report = report
        return report

    def plan_project(
        self,
        project: ProjectDocument,
        analyses: dict[str, ImageAnalysis],
    ) -> ProjectDocument:
        """Run (or re-run) Fit Advisor, Cut Planner, Framing Planner, and Transition Planner.

        Preserves locked motions and locked transitions deterministically.
        """
        t0 = time.perf_counter()
        assert project.music_map is not None

        self.evaluate_fit(project, analyses)
        ordered_assets = [
            project.assets[aid]
            for aid in project.asset_order
            if aid in project.assets and not project.assets[aid].excluded
        ]
        if not ordered_assets:
            project.timeline = Timeline(shots=[], total_frames=0)
            return project

        track = project.music[0] if project.music else None
        r_in = track.range.in_s if track else project.music_map.trim_in_s
        r_out = track.range.out_s if track else project.music_map.trim_out_s

        cut_res = registry.resolve_from_config(self.config, "planner", "cut_planner")
        frame_res = registry.resolve_from_config(self.config, "planner", "framing_planner")
        trans_res = registry.resolve_from_config(self.config, "planner", "transition_planner")

        # Preserve locked motions & transitions keyed by PHOTO (asset id), not by shot slot, so
        # reordering / adding / removing photos keeps each user edit attached to its own photo.
        # A locked transition means "the transition INTO this photo".
        locked_motion_by_asset = {
            s.asset: s.motion for s in project.timeline.shots if s.motion.locked
        }
        locked_trans_by_asset = {
            s.asset: s.transition_in for s in project.timeline.shots if s.transition_in.locked
        }

        cut_slots = cut_res.instance.plan(
            project.music_map,
            ordered_assets,
            analyses,
            pace=project.style.pace,
            fps=project.output.fps,
            range_in_s=r_in,
            range_out_s=r_out,
            sync_offset_ms=project.style.sync_offset_ms,
        )

        fps_f = project.output.fps_float
        shot_specs: list[dict[str, Any]] = []
        for idx, slot in enumerate(cut_slots):
            sid = f"s{idx + 1:03d}"
            shot_specs.append(
                {
                    "id": sid,
                    "asset_id": slot.asset_id,
                    "duration_s": (slot.out_frame - slot.in_frame) / fps_f,
                    "duration_frames": slot.out_frame - slot.in_frame,
                    "start_s": slot.start_s,
                    "intensity": slot.intensity,
                    "section_label": slot.section_label,
                }
            )

        existing_locked_motion = {
            spec["id"]: locked_motion_by_asset[spec["asset_id"]]
            for spec in shot_specs
            if spec["asset_id"] in locked_motion_by_asset
        }
        existing_locked_trans = {
            spec["id"]: locked_trans_by_asset[spec["asset_id"]]
            for idx, spec in enumerate(shot_specs)
            if idx > 0 and spec["asset_id"] in locked_trans_by_asset
        }

        motion_plans = frame_res.instance.plan_sequence(
            shot_specs,
            project.assets,
            analyses,
            output=project.output,
            movement=project.style.movement,
            trans_style=project.style.transitions,
            seed=project.style.seed,
            existing_locked=existing_locked_motion,
        )
        trans_plans = trans_res.instance.plan(
            shot_specs,
            project.music_map,
            style=project.style.transitions,
            fps=project.output.fps,
            existing_locked=existing_locked_trans,
        )

        shots: list[Shot] = []
        for idx, (slot, motion, trans) in enumerate(
            zip(cut_slots, motion_plans, trans_plans, strict=True)
        ):
            sid = f"s{idx + 1:03d}"
            ana = analyses.get(slot.asset_id)
            shots.append(
                Shot(
                    id=sid,
                    asset=slot.asset_id,
                    in_frame=slot.in_frame,
                    out_frame=slot.out_frame,
                    anchor=slot.anchor,
                    section_label=slot.section_label,
                    intensity=slot.intensity,
                    archetype=ana.archetype if ana else "landscape",
                    motion=motion,
                    transition_in=trans,
                )
            )

        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        project.timeline = Timeline(
            shots=shots,
            total_frames=shots[-1].out_frame if shots else 0,
            planner_trace={
                "elapsed_ms": elapsed_ms,
                "cut_planner": cut_res.trace_dict(),
                "framing_planner": frame_res.trace_dict(),
                "transition_planner": trans_res.trace_dict(),
            },
        )
        # A locked transition may not fit any more if its photos got shorter (e.g. a faster song)
        for idx, shot in enumerate(shots):
            limit = max_transition_frames(project, idx)
            if shot.transition_in.locked and shot.transition_in.frames > limit:
                shot.transition_in = shot.transition_in.model_copy(update={"frames": limit})
        project.pipeline_config = self.config.model_dump(mode="json")
        return project

    def apply_fit_fix(
        self,
        project: ProjectDocument,
        analyses: dict[str, ImageAnalysis],
        fix_id: str,
    ) -> ProjectDocument:
        """Apply one of the Fit Advisor's suggested one-click fixes and re-plan."""
        if not project.fit_report:
            self.evaluate_fit(project, analyses)
        assert project.fit_report is not None
        fix = next((f for f in project.fit_report.fixes if f.id == fix_id), None)
        if fix is None:
            raise KeyError(f"Unknown fit fix: {fix_id}")

        if fix.action == "trim_song" and project.music:
            project.music[0].range.out_s = float(fix.params["out_s"])
            project.music[0].fade_out_s = float(fix.params.get("fade_out_s", 2.5))
        elif fix.action == "change_pace":
            from beatframe.schema.project import PaceMode

            project.style.pace = PaceMode(fix.params["pace"])
        elif fix.action == "drop_weakest":
            drop_set = set(fix.params.get("drop_asset_ids", []))
            for aid in drop_set:
                if aid in project.assets:
                    project.assets[aid].excluded = True
        return self.plan_project(project, analyses)

    def render_mp4(
        self,
        project: ProjectDocument,
        out_path: Path,
        *,
        use_proxies: bool = False,
        progress_cb: Callable[[int, int], None] | None = None,
    ) -> Path:
        rend_res = registry.resolve_from_config(self.config, "output", "renderer")
        enc_res = registry.resolve_from_config(self.config, "output", "encoder")
        frames = rend_res.instance.iter_project_frames(project, use_proxies=use_proxies)
        try:
            return enc_res.instance.encode_project(
                project, frames, out_path, progress_cb=progress_cb
            )
        except RuntimeError:
            if enc_res.spec.name == "ffmpeg_x264":
                raise
            # A GPU encoder that passed its test encode can still fail on a long job (driver
            # reset, session limit): render again and encode on the CPU instead.
            from beatframe.render.encoder import FfmpegX264Encoder

            frames = rend_res.instance.iter_project_frames(project, use_proxies=use_proxies)
            return FfmpegX264Encoder().encode_project(
                project, frames, out_path, progress_cb=progress_cb
            )

    def export_nle(
        self,
        project: ProjectDocument,
        out_dir: Path,
        *,
        exporter_override: str | None = None,
    ) -> ExportPackageResult:
        if exporter_override:
            from beatframe.core.config import SlotConfig

            exp_res = registry.resolve(
                "nle_exporter",
                SlotConfig(provider=exporter_override),
                licence_profile=self.config.licence_profile,
                device=self.config.device,
            )
        else:
            exp_res = registry.resolve_from_config(self.config, "output", "nle_exporter")
        return exp_res.instance.export(project, out_dir)

    def replan_transitions(self, project: ProjectDocument) -> None:
        """Re-run only the transition planner on the current cuts (locked transitions kept)."""
        if not project.music_map or not project.timeline.shots:
            return
        trans_res = registry.resolve_from_config(self.config, "planner", "transition_planner")
        fps_f = project.output.fps_float
        shots = project.timeline.shots
        specs = [
            {
                "id": s.id,
                "asset_id": s.asset,
                "duration_s": (s.out_frame - s.in_frame) / fps_f,
                "duration_frames": s.out_frame - s.in_frame,
                "start_s": s.in_frame / fps_f,
                "intensity": s.intensity,
                "section_label": s.section_label,
            }
            for s in shots
        ]
        locked = {s.id: s.transition_in for s in shots if s.transition_in.locked}
        plans = trans_res.instance.plan(
            specs,
            project.music_map,
            style=project.style.transitions,
            fps=project.output.fps,
            existing_locked=locked,
        )
        for s, plan in zip(shots, plans, strict=True):
            s.transition_in = plan

    # ------------------------------------------------------------------ photo bin editing
    # All of these mutate `project` in place and re-plan (muvee recomputes the whole muvee
    # whenever the photo list changes). Locked edits stay attached to their photo.

    def add_photos(
        self,
        project: ProjectDocument,
        analyses: dict[str, ImageAnalysis],
        inputs: list[Path],
        *,
        insert_at: int | None = None,
        progress_cb: Callable[[str, float], None] | None = None,
    ) -> list[str]:
        """Ingest files/folders, skip photos already in the project, insert them, re-plan.

        Only the new photos are read and analyzed. Returns their asset ids (in insertion order).
        """
        known_paths = {str(Path(a.path).resolve()).lower() for a in project.assets.values()}
        new_paths: list[Path] = []
        for path in collect_image_paths(inputs):
            if str(path).lower() not in known_paths:
                known_paths.add(str(path).lower())
                new_paths.append(path)
        fresh = ingest_photos_from_paths(new_paths, self.cache, sort_by_exif=False)
        if not fresh:
            return []
        # Ids of removed photos stay reserved (their analysis is kept for undo)
        used = {*project.assets, *analyses}
        next_n = 1 + max((int(aid[1:]) for aid in used if aid[1:].isdigit()), default=0)
        for n, asset in enumerate(fresh, start=next_n):
            asset.id = f"i{n:04d}"

        def analyzed(asset: PhotoAsset) -> bool:
            ana = analyses.get(asset.id)
            return ana is not None and ana.asset_sha256 == asset.sha256

        # Normally just the new photos; older ones only if their analysis was lost
        current = [project.assets[a] for a in project.asset_order if a in project.assets]
        known = {a.id: analyses[a.id] for a in current if analyzed(a)}
        lost = [
            a
            for a in current
            if a.id not in known and any(p and Path(p).exists() for p in (a.proxy_path, a.path))
        ]
        found = ImageAnalyzer(self.config, self.cache).analyze_batch(
            lost + fresh, known=known, progress_cb=_photo_progress(progress_cb, 0.1, 0.9)
        )

        analyses.update(found)
        project.assets.update({a.id: a for a in fresh})
        new_ids = [a.id for a in fresh]
        pos = len(project.asset_order) if insert_at is None else max(0, insert_at)
        project.asset_order[pos:pos] = new_ids
        if progress_cb:
            progress_cb("Re-cutting the video...", 0.92)
        self.plan_project(project, analyses)
        return new_ids

    def remove_photos(
        self, project: ProjectDocument, analyses: dict[str, ImageAnalysis], asset_ids: list[str]
    ) -> None:
        """Take photos out of the project. Their analyses are kept, so undo needs no re-analysis."""
        drop = set(asset_ids)
        project.asset_order = [a for a in project.asset_order if a not in drop]
        for aid in drop:
            project.assets.pop(aid, None)
        self.plan_project(project, analyses)

    def reorder_photos(
        self, project: ProjectDocument, analyses: dict[str, ImageAnalysis], order: list[str]
    ) -> None:
        """Set a new photo order. Unknown ids are ignored; omitted photos keep relative order at end."""
        seen: set[str] = set()
        new_order = [a for a in order if a in project.assets and not (a in seen or seen.add(a))]
        new_order += [a for a in project.asset_order if a not in seen]
        project.asset_order = new_order
        self.plan_project(project, analyses)

    def arrange_photos(
        self,
        project: ProjectDocument,
        analyses: dict[str, ImageAnalysis],
        by: str,
        seed: int | None = None,
    ) -> None:
        """muvee 'Arrange' menu: by date taken, by filename, or shuffle."""
        import random

        ids = list(project.asset_order)
        assets = project.assets
        if by == "date":
            ids.sort(
                key=lambda a: (
                    assets[a].exif.datetime is None,
                    assets[a].exif.datetime or "",
                    assets[a].filename.lower(),
                )
            )
        elif by == "filename":
            ids.sort(key=lambda a: assets[a].filename.lower())
        elif by == "shuffle":
            random.Random(seed).shuffle(ids)
        else:
            raise ValueError(f"Unknown arrange mode: {by}")
        project.asset_order = ids
        self.plan_project(project, analyses)
