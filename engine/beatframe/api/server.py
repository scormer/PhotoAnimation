"""FastAPI local engine API: modular config switching, progressive jobs, Studio edits, proxy & audio streaming."""

from __future__ import annotations

import asyncio
import hashlib
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from fastapi import FastAPI, Header, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from beatframe.core.commands import (
    CommandHistory,
    apply_transition_to_all,
    cycle_motion_suggestion,
    roll_edit_cut,
    set_motion_mode,
    swap_shot_motion,
    update_shot_motion,
    update_shot_transition,
)
from beatframe.core.config import PipelineConfig, list_profiles, load_pipeline_config
from beatframe.core.hardware import detect_hardware, warm_up_in_background
from beatframe.core.model_manager import ModelManager
from beatframe.core.project_bundle import (
    BundleError,
    load_bundle,
    normalize_bundle_path,
    save_bundle,
)
from beatframe.core.registry import registry
from beatframe.pipeline import BeatFrameEngine
from beatframe.providers.torch_runtime import TorchRuntimeProvider
from beatframe.render.glsl_renderer import load_shader_sources
from beatframe.schema.planning import EaseType, TransitionAnchor, TransitionType
from beatframe.schema.project import (
    MovementStyle,
    OutputSpec,
    PaceMode,
    ProjectDocument,
    StyleConfig,
    TransitionStyle,
)
from beatframe.schema.vision import ImageAnalysis


@dataclass
class ProjectSession:
    project: ProjectDocument
    analyses: dict[str, ImageAnalysis]
    config: PipelineConfig
    history: CommandHistory = field(default_factory=CommandHistory)
    #: Folder of the ``.beatframe`` bundle this session was opened from / last saved to.
    bundle_path: str | None = None
    #: Hash of the project as last saved/opened; differs from the live hash => unsaved edits.
    saved_hash: str | None = None


def _project_hash(project: ProjectDocument) -> str:
    return hashlib.sha256(project.model_dump_json(by_alias=True).encode("utf-8")).hexdigest()


class BundlePathRequest(BaseModel):
    path: str


class CreateProjectRequest(BaseModel):
    name: str = "BeatFrame Project"
    photo_paths: list[str]
    audio_path: str
    profile: str = "auto"
    overrides: dict[str, Any] = Field(default_factory=dict)
    output: OutputSpec = Field(default_factory=OutputSpec)
    style: StyleConfig = Field(default_factory=StyleConfig)
    sort_by_exif: bool = True
    #: Client-chosen id; progress can be read at GET /api/progress/{progress_id} meanwhile.
    progress_id: str | None = None


class ReplanRequest(BaseModel):
    pace: PaceMode | None = None
    movement: MovementStyle | None = None
    transitions: TransitionStyle | None = None
    seed: int | None = None
    sync_offset_ms: float | None = None
    range_in_s: float | None = None
    range_out_s: float | None = None
    fade_out_s: float | None = None
    profile: str | None = None
    overrides: dict[str, Any] = Field(default_factory=dict)
    reanalyze_music: bool = False
    aspect: str | None = None  # output format preset, e.g. "9:16" (see OUTPUT_FORMATS)


class MotionUpdateRequest(BaseModel):
    start: list[float] | None = None
    end: list[float] | None = None
    ease: EaseType | None = None
    locked: bool | None = None


class TransitionUpdateRequest(BaseModel):
    type: TransitionType | None = None
    frames: int | None = None
    anchor: TransitionAnchor | None = None
    locked: bool | None = None


class MotionModeRequest(BaseModel):
    mode: Literal["auto", "static"]


class RollCutRequest(BaseModel):
    new_cut_frame: int


class TransitionAllRequest(BaseModel):
    type: TransitionType
    frames: int = 0


class ScanPhotosRequest(BaseModel):
    paths: list[str]


class AddPhotosRequest(BaseModel):
    paths: list[str]
    insert_at: int | None = None
    progress_id: str | None = None


class ChangeSongRequest(BaseModel):
    path: str
    progress_id: str | None = None


class AssetIdsRequest(BaseModel):
    asset_ids: list[str]


class ReorderRequest(BaseModel):
    order: list[str]


class ArrangeRequest(BaseModel):
    by: Literal["date", "filename", "shuffle"]
    seed: int | None = None


class ExportRequest(BaseModel):
    out_path: str
    exporter: str | None = None  # fcpxml_a1_pan_rect | fcpxml_a2_transform | resolve_baked


class JobStatus(BaseModel):
    job_id: str
    kind: str
    state: str = "queued"  # queued | running | done | error
    progress: float = 0.0
    message: str = ""
    result: dict[str, Any] | None = None
    error: str | None = None


def create_app(
    *,
    session_token: str | None = None,
    ui_dist_dir: Path | None = None,
) -> FastAPI:
    api = FastAPI(title="BeatFrame Engine API", version="0.1.0")
    api.add_middleware(
        CORSMiddleware,
        allow_origins=[
            "http://127.0.0.1:5173",
            "http://localhost:5173",
            "http://127.0.0.1:4173",
            "http://localhost:4173",
        ],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    warm_up_in_background()
    sessions: dict[str, ProjectSession] = {}
    jobs: dict[str, JobStatus] = {}
    #: Progress of long synchronous requests (create project, add photos), by client id.
    progress: dict[str, dict[str, Any]] = {}

    def _progress_reporter(progress_id: str | None) -> Any:
        if not progress_id:
            return None

        def report(message: str, fraction: float) -> None:
            progress[progress_id] = {"message": message, "fraction": round(fraction, 4)}

        return report

    ws_subscribers: dict[str, list[WebSocket]] = {}
    import tempfile

    thumb_dir = Path(tempfile.gettempdir()) / "beatframe_thumbs"
    thumb_dir.mkdir(parents=True, exist_ok=True)

    def _check_token(x_beatframe_token: str | None) -> None:
        if session_token and x_beatframe_token != session_token:
            raise HTTPException(status_code=401, detail="Invalid session token")

    async def _broadcast_job(job: JobStatus) -> None:
        conns = list(ws_subscribers.get(job.job_id, []))
        payload = job.model_dump(mode="json")
        for ws in conns:
            try:
                await ws.send_json(payload)
            except Exception:
                pass

    def _session_payload(sess: ProjectSession) -> dict[str, Any]:
        return {
            "project": sess.project.model_dump(mode="json", by_alias=True),
            "analyses": {
                k: v.model_dump(mode="json")
                for k, v in sess.analyses.items()
                if k in sess.project.assets
            },
            "can_undo": sess.history.can_undo,
            "can_redo": sess.history.can_redo,
            "bundle_path": sess.bundle_path,
            "dirty": sess.saved_hash != _project_hash(sess.project),
        }

    def _adopt_snapshot(sess: ProjectSession, doc: ProjectDocument) -> None:
        """Install an undo/redo snapshot. Snapshots saved in a bundle carry the project id and
        media paths of the session that recorded them, so keep the live id and (relinked) paths.
        """
        doc.project_id = sess.project.project_id
        # Name (set by Save As) and engine config (sess.config) are session-level, not undoable
        doc.name = sess.project.name
        doc.pipeline_config = sess.project.pipeline_config
        for aid, asset in doc.assets.items():
            live = sess.project.assets.get(aid)
            if live and live.sha256 == asset.sha256:
                asset.path, asset.proxy_path = live.path, live.proxy_path
        if doc.music and sess.project.music and doc.music[0].sha256 == sess.project.music[0].sha256:
            doc.music[0].src = sess.project.music[0].src
            doc.music[0].wav = sess.project.music[0].wav
        else:  # undo/redo of a song change
            BeatFrameEngine(sess.config).ensure_song_wav(doc)
        sess.project = doc

    @api.post("/api/projects/{project_id}/save")
    def save_project(project_id: str, req: BundlePathRequest | None = None) -> dict[str, Any]:
        """Save the session as one ``.beatframe`` file. No body / empty path = save in place."""
        sess = sessions.get(project_id)
        if not sess:
            raise HTTPException(status_code=404, detail="Project not found")
        target = (req.path.strip() if req else "") or sess.bundle_path
        if not target:
            raise HTTPException(status_code=400, detail="Choose where to save the project first")
        if req and req.path.strip():  # Save As: the project takes the bundle's name
            sess.project.name = normalize_bundle_path(target).stem
        try:
            bundle = save_bundle(target, sess.project, sess.analyses, sess.config, sess.history)
        except (BundleError, OSError) as exc:
            raise HTTPException(status_code=400, detail=f"Could not save: {exc}") from exc
        sess.project.pipeline_config = sess.config.model_dump(mode="json")
        sess.bundle_path = str(bundle)
        sess.saved_hash = _project_hash(sess.project)
        return _session_payload(sess)

    @api.post("/api/projects/open")
    def open_project(req: BundlePathRequest) -> dict[str, Any]:
        """Open a ``.beatframe`` project file as saved (no re-plan, no re-analysis)."""
        try:
            loaded = load_bundle(req.path)
        except (BundleError, OSError, ValueError) as exc:
            raise HTTPException(status_code=400, detail=f"Could not open project: {exc}") from exc
        project, analyses = loaded.project, loaded.analyses
        engine = BeatFrameEngine(loaded.config)
        warnings: list[str] = []

        # Proxies & decoded WAV live in the machine-local cache: rebuild them if it was cleared
        from beatframe.ingest.photos import ingest_photo

        for aid, asset in project.assets.items():
            if (asset.proxy_path and Path(asset.proxy_path).exists()) or not Path(
                asset.path
            ).exists():
                continue
            fresh = ingest_photo(Path(asset.path), aid, engine.cache)
            if fresh is not None:
                asset.proxy_path = fresh.proxy_path
                if fresh.sha256 != asset.sha256:
                    warnings.append(f"{asset.filename} changed on disk since the project was saved")
        engine.ensure_song_wav(project)

        # Photos whose analysis is missing from the bundle: cache first, models only if needed
        todo = [
            project.assets[a]
            for a in project.asset_order
            if a in project.assets and a not in analyses and Path(project.assets[a].path).exists()
        ]
        if todo:
            from beatframe.vision.analyzer import ImageAnalyzer

            analyses.update(ImageAnalyzer(loaded.config, engine.cache).analyze_batch(todo))

        if loaded.missing_media:
            names = ", ".join(Path(p).name for p in loaded.missing_media[:5])
            more = len(loaded.missing_media) - 5
            warnings.append(
                f"{len(loaded.missing_media)} media file(s) not found: {names}"
                + (f" and {more} more" if more > 0 else "")
            )
        if loaded.relinked_media:
            warnings.append(
                f"Re-linked {len(loaded.relinked_media)} moved file(s) found next to the project"
            )

        pid = uuid.uuid4().hex[:10]
        project.project_id = pid
        sess = ProjectSession(
            project=project,
            analyses=analyses,
            config=loaded.config,
            history=loaded.history,
            bundle_path=str(loaded.path),
        )
        # Re-linked paths / rebuilt caches are not user edits: the project opens "clean"
        sess.saved_hash = _project_hash(project)
        sessions[pid] = sess
        return {**_session_payload(sess), "warnings": warnings}

    @api.get("/api/progress/{progress_id}")
    def get_progress(progress_id: str) -> dict[str, Any]:
        """Latest progress of a running create/add-photos request (nulls if not started yet)."""
        return progress.get(progress_id, {"message": None, "fraction": None})

    @api.get("/api/health")
    def health() -> dict[str, Any]:
        return {
            "status": "ok",
            "version": "0.1.0",
            "torch": TorchRuntimeProvider.device_info(),
            "profiles": list_profiles(),
            "hardware": detect_hardware(),
        }

    @api.get("/api/registry")
    def get_registry() -> dict[str, Any]:
        return {"slots": registry.list_slots(), "profiles": list_profiles()}

    @api.get("/api/models")
    def get_models() -> dict[str, Any]:
        return {"models": ModelManager().list_models()}

    @api.get("/api/shaders")
    def get_shaders() -> dict[str, str]:
        vert, frag = load_shader_sources("webgl2")
        return {"vertex": vert, "fragment": frag}

    @api.post("/api/projects")
    def create_project(
        req: CreateProjectRequest,
        x_beatframe_token: str | None = Header(default=None),
    ) -> dict[str, Any]:
        _check_token(x_beatframe_token)
        cfg = load_pipeline_config(req.profile, overrides=req.overrides)
        engine = BeatFrameEngine(cfg)
        paths = [Path(p) for p in req.photo_paths]
        try:
            project, analyses = engine.create_project(
                paths,
                Path(req.audio_path),
                name=req.name,
                output=req.output,
                style=req.style,
                sort_by_exif=req.sort_by_exif,
                progress_cb=_progress_reporter(req.progress_id),
            )
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        finally:
            progress.pop(req.progress_id or "", None)

        pid = uuid.uuid4().hex[:10]
        project.project_id = pid
        sess = ProjectSession(project=project, analyses=analyses, config=cfg)
        sessions[pid] = sess
        return _session_payload(sess)

    @api.post("/api/projects/demo")
    def create_demo_project(
        profile: str = "fast_dev",
        aspect: str = "16:9",
        x_beatframe_token: str | None = Header(default=None),
    ) -> dict[str, Any]:
        """Generate a ready-to-explore synthetic demo project (16 photos + 24s multi-section beat track)."""
        _check_token(x_beatframe_token)
        try:
            demo_output = OutputSpec.for_aspect(aspect, fps=(60, 1))
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        import numpy as np
        import soundfile as sf
        from PIL import Image, ImageDraw

        demo_root = Path.home() / ".cache" / "beatframe" / "demo_assets"
        photos_dir = demo_root / "photos"
        photos_dir.mkdir(parents=True, exist_ok=True)
        palette = [
            (32, 68, 128),
            (156, 62, 54),
            (44, 128, 92),
            (120, 58, 148),
            (182, 122, 42),
            (42, 118, 142),
            (144, 52, 92),
            (76, 112, 54),
        ]
        for idx in range(16):
            p = photos_dir / f"demo_{idx + 1:02d}.jpg"
            if not p.exists():
                w, h = (2400, 1200) if idx == 5 else ((1200, 1800) if idx == 9 else (1920, 1280))
                col = palette[idx % len(palette)]
                img = Image.new("RGB", (w, h), col)
                draw = ImageDraw.Draw(img)
                # High-contrast subject ellipse off-center so saliency & framing clearly lock onto it
                cx = int(w * (0.35 if idx % 2 == 0 else 0.65))
                cy = int(h * 0.45)
                r = min(w, h) // 5
                draw.ellipse(
                    [cx - r, cy - r, cx + r, cy + r],
                    fill=(245, 220, 130),
                    outline=(255, 255, 255),
                    width=10,
                )
                draw.text((max(40, cx - r // 2), cy - 10), f"PHOTO {idx + 1}", fill=(20, 24, 34))
                img.save(p, quality=92)

        wav_path = demo_root / "demo_track_120bpm.wav"
        if not wav_path.exists():
            sr = 48000
            dur = 24.0
            n = int(sr * dur)
            t = np.linspace(0, dur, n, endpoint=False, dtype=np.float64)
            rng = np.random.default_rng(42)
            y = np.zeros(n, dtype=np.float64)
            for s0, s1, chorus in [(0, 8, False), (8, 16, True), (16, 24, False)]:
                i0, i1 = int(s0 * sr), int(s1 * sr)
                tt = t[i0:i1]
                if chorus:
                    y[i0:i1] += (
                        0.25 * np.sin(2 * np.pi * 220 * tt)
                        + 0.18 * np.sin(2 * np.pi * 880 * tt)
                        + 0.10 * rng.standard_normal(i1 - i0)
                    )
                    for hit in np.arange(s0, s1, 0.25):
                        h0 = int(hit * sr)
                        h1 = min(i1, h0 + int(0.05 * sr))
                        env = np.exp(-np.linspace(0, 7, h1 - h0))
                        y[h0:h1] += 0.75 * env * np.sin(2 * np.pi * 110 * np.arange(h1 - h0) / sr)
                else:
                    y[i0:i1] += 0.16 * np.sin(2 * np.pi * 196 * tt) + 0.08 * np.sin(
                        2 * np.pi * 294 * tt
                    )
                    for hit in np.arange(s0, s1, 0.5):
                        h0 = int(hit * sr)
                        h1 = min(i1, h0 + int(0.06 * sr))
                        env = np.exp(-np.linspace(0, 5, h1 - h0))
                        y[h0:h1] += 0.35 * env * np.sin(2 * np.pi * 130 * np.arange(h1 - h0) / sr)
            y = y / (np.max(np.abs(y)) + 1e-6) * 0.65
            sf.write(
                str(wav_path), np.column_stack([y, y]).astype(np.float32), sr, subtype="PCM_24"
            )

        cfg = load_pipeline_config(profile)
        engine = BeatFrameEngine(cfg)
        project, analyses = engine.create_project(
            [photos_dir],
            wav_path,
            name="BeatFrame Demo Studio",
            output=demo_output,
        )
        pid = uuid.uuid4().hex[:10]
        project.project_id = pid
        sess = ProjectSession(project=project, analyses=analyses, config=cfg)
        sessions[pid] = sess
        return _session_payload(sess)

    @api.get("/api/projects/{project_id}")
    def get_project(project_id: str) -> dict[str, Any]:
        sess = sessions.get(project_id)
        if not sess:
            raise HTTPException(status_code=404, detail="Project not found")
        return _session_payload(sess)

    @api.post("/api/projects/{project_id}/replan")
    def replan_project(project_id: str, req: ReplanRequest) -> dict[str, Any]:
        sess = sessions.get(project_id)
        if not sess:
            raise HTTPException(status_code=404, detail="Project not found")
        before = sess.project.model_copy(deep=True)

        if req.profile or req.overrides:
            base = req.profile or sess.config.profile
            sess.config = load_pipeline_config(base, overrides=req.overrides)
            sess.project.pipeline_config = sess.config.model_dump(mode="json")
        if req.pace is not None:
            sess.project.style.pace = req.pace
        if req.movement is not None:
            sess.project.style.movement = req.movement
        if req.transitions is not None:
            sess.project.style.transitions = req.transitions
        if req.seed is not None:
            sess.project.style.seed = req.seed
        if req.sync_offset_ms is not None:
            sess.project.style.sync_offset_ms = req.sync_offset_ms
        if req.aspect is not None and req.aspect != sess.project.output.aspect:
            try:
                new_out = OutputSpec.for_aspect(req.aspect, fps=sess.project.output.fps)
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
            sess.project.output = new_out.model_copy(
                update={"colorspace": sess.project.output.colorspace}
            )
            # Locked start/end rects are aspect-locked to the old frame shape, so they cannot be
            # carried over; the framing planner re-frames every photo for the new shape.
            for shot in sess.project.timeline.shots:
                shot.motion.locked = False
        if sess.project.music and (req.range_in_s is not None or req.range_out_s is not None):
            rng = sess.project.music[0].range
            dur = sess.project.music_map.duration_s if sess.project.music_map else rng.out_s
            new_in = rng.in_s if req.range_in_s is None else req.range_in_s
            new_out = rng.out_s if req.range_out_s is None else req.range_out_s
            new_in = max(0.0, min(float(new_in), dur))
            new_out = max(0.0, min(float(new_out), dur))
            if new_out - new_in < 5.0:
                raise HTTPException(
                    status_code=400, detail="The selected part of the song must be at least 5 s."
                )
            rng.in_s, rng.out_s = new_in, new_out
            if req.fade_out_s is not None:
                sess.project.music[0].fade_out_s = req.fade_out_s

        engine = BeatFrameEngine(sess.config)
        if req.reanalyze_music and sess.project.music:
            dec_res = registry.resolve_from_config(sess.config, "music", "decoder")
            decoded = dec_res.instance.decode(Path(sess.project.music[0].src), engine.cache)
            from beatframe.music.analyzer import MusicAnalyzer

            sess.project.music_map = MusicAnalyzer(sess.config, engine.cache).analyze(
                decoded, fps=sess.project.output.fps
            )

        engine.plan_project(sess.project, sess.analyses)
        sess.history.record("Re-plan", before, sess.project)
        return _session_payload(sess)

    @api.post("/api/projects/{project_id}/fit-fix/{fix_id}")
    def apply_fit_fix(project_id: str, fix_id: str) -> dict[str, Any]:
        sess = sessions.get(project_id)
        if not sess:
            raise HTTPException(status_code=404, detail="Project not found")
        before = sess.project.model_copy(deep=True)
        engine = BeatFrameEngine(sess.config)
        try:
            engine.apply_fit_fix(sess.project, sess.analyses, fix_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        sess.history.record(f"Fit fix {fix_id}", before, sess.project)
        return _session_payload(sess)

    @api.post("/api/projects/{project_id}/shots/{shot_id}/motion")
    def edit_motion(project_id: str, shot_id: str, req: MotionUpdateRequest) -> dict[str, Any]:
        sess = sessions.get(project_id)
        if not sess:
            raise HTTPException(status_code=404, detail="Project not found")
        before = sess.project.model_copy(deep=True)
        update_shot_motion(
            sess.project, shot_id, start=req.start, end=req.end, ease=req.ease, locked=req.locked
        )
        sess.history.record(f"Edit motion {shot_id}", before, sess.project)
        return _session_payload(sess)

    @api.post("/api/projects/{project_id}/shots/{shot_id}/swap")
    def swap_motion(project_id: str, shot_id: str) -> dict[str, Any]:
        sess = sessions.get(project_id)
        if not sess:
            raise HTTPException(status_code=404, detail="Project not found")
        before = sess.project.model_copy(deep=True)
        swap_shot_motion(sess.project, shot_id)
        sess.history.record(f"Swap motion {shot_id}", before, sess.project)
        return _session_payload(sess)

    @api.post("/api/projects/{project_id}/shots/{shot_id}/motion-mode")
    def motion_mode(project_id: str, shot_id: str, req: MotionModeRequest) -> dict[str, Any]:
        sess = sessions.get(project_id)
        if not sess:
            raise HTTPException(status_code=404, detail="Project not found")
        before = sess.project.model_copy(deep=True)
        try:
            set_motion_mode(sess.project, shot_id, req.mode)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        sess.history.record(f"Motion mode {req.mode} {shot_id}", before, sess.project)
        return _session_payload(sess)

    @api.post("/api/projects/{project_id}/shots/{shot_id}/next-suggestion")
    def next_suggestion(project_id: str, shot_id: str) -> dict[str, Any]:
        sess = sessions.get(project_id)
        if not sess:
            raise HTTPException(status_code=404, detail="Project not found")
        before = sess.project.model_copy(deep=True)
        cycle_motion_suggestion(sess.project, shot_id)
        sess.history.record(f"Next suggestion {shot_id}", before, sess.project)
        return _session_payload(sess)

    @api.post("/api/projects/{project_id}/shots/{shot_id}/transition")
    def edit_transition(
        project_id: str, shot_id: str, req: TransitionUpdateRequest
    ) -> dict[str, Any]:
        sess = sessions.get(project_id)
        if not sess:
            raise HTTPException(status_code=404, detail="Project not found")
        before = sess.project.model_copy(deep=True)
        update_shot_transition(
            sess.project,
            shot_id,
            trans_type=req.type,
            frames=req.frames,
            anchor=req.anchor,
            locked=req.locked,
        )
        sess.history.record(f"Edit transition {shot_id}", before, sess.project)
        return _session_payload(sess)

    @api.post("/api/projects/{project_id}/transitions/apply-all")
    def transitions_apply_all(project_id: str, req: TransitionAllRequest) -> dict[str, Any]:
        sess = _session_or_404(project_id)
        before = sess.project.model_copy(deep=True)
        apply_transition_to_all(sess.project, req.type, req.frames)
        sess.history.record(f"All transitions: {req.type.value}", before, sess.project)
        return _session_payload(sess)

    @api.post("/api/projects/{project_id}/shots/{shot_id}/transition/auto")
    def transition_auto(project_id: str, shot_id: str) -> dict[str, Any]:
        sess = _session_or_404(project_id)
        before = sess.project.model_copy(deep=True)
        try:
            update_shot_transition(sess.project, shot_id, locked=False)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        BeatFrameEngine(sess.config).replan_transitions(sess.project)
        sess.history.record(f"Auto transition {shot_id}", before, sess.project)
        return _session_payload(sess)

    @api.post("/api/projects/{project_id}/cuts/{shot_index}/roll")
    def roll_cut(project_id: str, shot_index: int, req: RollCutRequest) -> dict[str, Any]:
        sess = sessions.get(project_id)
        if not sess:
            raise HTTPException(status_code=404, detail="Project not found")
        before = sess.project.model_copy(deep=True)
        try:
            roll_edit_cut(sess.project, shot_index, req.new_cut_frame)
        except IndexError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        sess.history.record(f"Roll cut {shot_index}", before, sess.project)
        return _session_payload(sess)

    @api.post("/api/projects/{project_id}/undo")
    def undo(project_id: str) -> dict[str, Any]:
        sess = sessions.get(project_id)
        if not sess:
            raise HTTPException(status_code=404, detail="Project not found")
        prev = sess.history.undo()
        if prev is not None:
            _adopt_snapshot(sess, prev)
        return _session_payload(sess)

    @api.post("/api/projects/{project_id}/redo")
    def redo(project_id: str) -> dict[str, Any]:
        sess = sessions.get(project_id)
        if not sess:
            raise HTTPException(status_code=404, detail="Project not found")
        nxt = sess.history.redo()
        if nxt is not None:
            _adopt_snapshot(sess, nxt)
        return _session_payload(sess)

    @api.post("/api/scan-photos")
    def scan_photos(req: ScanPhotosRequest) -> dict[str, Any]:
        """Expand files/folders into a flat photo list (import screen, before a project exists)."""
        from beatframe.ingest.photos import collect_image_paths

        found = collect_image_paths([Path(p) for p in req.paths])
        return {"paths": [str(p) for p in found]}

    @api.get("/api/local-thumb")
    def local_thumb(path: str, size: int = 240) -> FileResponse:
        """Small cached JPEG thumbnail of a local photo (image files only)."""
        import hashlib

        from PIL import Image, ImageOps

        from beatframe.ingest.photos import SUPPORTED_IMAGE_EXTS

        src = Path(path)
        if src.suffix.lower() not in SUPPORTED_IMAGE_EXTS or not src.is_file():
            raise HTTPException(status_code=404, detail="Not a readable photo")
        size = max(64, min(512, int(size)))
        key = hashlib.sha1(f"{src.resolve()}|{src.stat().st_mtime_ns}|{size}".encode()).hexdigest()
        out = thumb_dir / f"{key}.jpg"
        if not out.exists():
            try:
                with Image.open(src) as raw:
                    img = ImageOps.exif_transpose(raw).convert("RGB")
                    img.thumbnail((size, size))
                    img.save(out, format="JPEG", quality=82)
            except Exception as exc:
                raise HTTPException(status_code=415, detail=f"Cannot read photo: {exc}") from exc
        return FileResponse(out, media_type="image/jpeg")

    def _session_or_404(project_id: str) -> ProjectSession:
        sess = sessions.get(project_id)
        if not sess:
            raise HTTPException(status_code=404, detail="Project not found")
        return sess

    @api.post("/api/projects/{project_id}/song")
    def change_song(project_id: str, req: ChangeSongRequest) -> dict[str, Any]:
        """Use another song: analyzes only the song, keeps photo analyses and locked edits."""
        sess = _session_or_404(project_id)
        before = sess.project.model_copy(deep=True)
        try:
            BeatFrameEngine(sess.config).change_song(
                sess.project,
                sess.analyses,
                Path(req.path),
                progress_cb=_progress_reporter(req.progress_id),
            )
        except Exception as exc:
            sess.project = before
            raise HTTPException(status_code=400, detail=f"Could not use that song: {exc}") from exc
        finally:
            progress.pop(req.progress_id or "", None)
        sess.history.record("Change song", before, sess.project)
        return _session_payload(sess)

    @api.post("/api/projects/{project_id}/assets/add")
    def add_photos(project_id: str, req: AddPhotosRequest) -> dict[str, Any]:
        sess = _session_or_404(project_id)
        before = sess.project.model_copy(deep=True)
        engine = BeatFrameEngine(sess.config)
        try:
            new_ids = engine.add_photos(
                sess.project,
                sess.analyses,
                [Path(p) for p in req.paths],
                insert_at=req.insert_at,
                progress_cb=_progress_reporter(req.progress_id),
            )
        finally:
            progress.pop(req.progress_id or "", None)
        if not new_ids:
            raise HTTPException(
                status_code=400,
                detail="No new readable photos found (photos already in the project are skipped).",
            )
        sess.history.record(f"Add {len(new_ids)} photo(s)", before, sess.project)
        return _session_payload(sess)

    @api.post("/api/projects/{project_id}/assets/remove")
    def remove_photos(project_id: str, req: AssetIdsRequest) -> dict[str, Any]:
        sess = _session_or_404(project_id)
        remaining = [a for a in sess.project.asset_order if a not in set(req.asset_ids)]
        if not remaining:
            raise HTTPException(status_code=400, detail="A project needs at least one photo.")
        before = sess.project.model_copy(deep=True)
        BeatFrameEngine(sess.config).remove_photos(sess.project, sess.analyses, req.asset_ids)
        sess.history.record(f"Remove {len(req.asset_ids)} photo(s)", before, sess.project)
        return _session_payload(sess)

    @api.post("/api/projects/{project_id}/assets/order")
    def reorder_photos(project_id: str, req: ReorderRequest) -> dict[str, Any]:
        sess = _session_or_404(project_id)
        before = sess.project.model_copy(deep=True)
        BeatFrameEngine(sess.config).reorder_photos(sess.project, sess.analyses, req.order)
        sess.history.record("Reorder photos", before, sess.project)
        return _session_payload(sess)

    @api.post("/api/projects/{project_id}/assets/arrange")
    def arrange_photos(project_id: str, req: ArrangeRequest) -> dict[str, Any]:
        sess = _session_or_404(project_id)
        before = sess.project.model_copy(deep=True)
        BeatFrameEngine(sess.config).arrange_photos(
            sess.project, sess.analyses, req.by, seed=req.seed
        )
        sess.history.record(f"Arrange by {req.by}", before, sess.project)
        return _session_payload(sess)

    @api.get("/api/projects/{project_id}/assets/{asset_id}/proxy")
    def get_asset_proxy(project_id: str, asset_id: str) -> FileResponse:
        sess = sessions.get(project_id)
        if not sess or asset_id not in sess.project.assets:
            raise HTTPException(status_code=404, detail="Asset not found")
        asset = sess.project.assets[asset_id]
        path = (
            Path(asset.proxy_path)
            if asset.proxy_path and Path(asset.proxy_path).exists()
            else Path(asset.path)
        )
        return FileResponse(path)

    @api.get("/api/projects/{project_id}/audio")
    def get_project_audio(project_id: str) -> FileResponse:
        sess = sessions.get(project_id)
        if not sess or not sess.project.music:
            raise HTTPException(status_code=404, detail="Audio not found")
        return FileResponse(Path(sess.project.music[0].wav), media_type="audio/wav")

    @api.post("/api/projects/{project_id}/export/mp4")
    async def export_mp4_job(project_id: str, req: ExportRequest) -> JobStatus:
        sess = sessions.get(project_id)
        if not sess:
            raise HTTPException(status_code=404, detail="Project not found")
        jid = uuid.uuid4().hex[:10]
        job = JobStatus(
            job_id=jid, kind="export_mp4", state="running", message="Starting MP4 render..."
        )
        jobs[jid] = job
        loop = asyncio.get_running_loop()

        snapshot = sess.project.model_copy(deep=True)
        snapshot_cfg = sess.config

        def _worker() -> None:
            try:
                engine = BeatFrameEngine(snapshot_cfg)

                def _prog(done: int, total: int) -> None:
                    job.progress = round(done / max(1, total), 4)
                    job.message = f"Rendering frame {done}/{total}"
                    asyncio.run_coroutine_threadsafe(_broadcast_job(job), loop)

                out = engine.render_mp4(snapshot, Path(req.out_path), progress_cb=_prog)
                job.state = "done"
                job.progress = 1.0
                job.message = f"Rendered MP4 to {out}"
                job.result = {"path": str(out)}
            except Exception as exc:
                job.state = "error"
                job.error = str(exc)
                job.message = f"Render failed: {exc}"
            finally:
                asyncio.run_coroutine_threadsafe(_broadcast_job(job), loop)

        loop.run_in_executor(None, _worker)
        return job

    @api.post("/api/projects/{project_id}/export/resolve")
    def export_resolve(project_id: str, req: ExportRequest) -> dict[str, Any]:
        sess = sessions.get(project_id)
        if not sess:
            raise HTTPException(status_code=404, detail="Project not found")
        engine = BeatFrameEngine(sess.config)
        res = engine.export_nle(sess.project, Path(req.out_path), exporter_override=req.exporter)
        return {
            "package_dir": str(res.package_dir),
            "fcpxml_path": str(res.fcpxml_path),
            "mode": res.mode,
            "warnings": res.warnings,
        }

    @api.get("/api/jobs/{job_id}")
    def get_job(job_id: str) -> JobStatus:
        job = jobs.get(job_id)
        if not job:
            raise HTTPException(status_code=404, detail="Job not found")
        return job

    @api.websocket("/ws/jobs/{job_id}")
    async def job_ws(websocket: WebSocket, job_id: str) -> None:
        await websocket.accept()
        ws_subscribers.setdefault(job_id, []).append(websocket)
        try:
            if job_id in jobs:
                await websocket.send_json(jobs[job_id].model_dump(mode="json"))
            while True:
                await websocket.receive_text()
        except WebSocketDisconnect:
            pass
        finally:
            if job_id in ws_subscribers and websocket in ws_subscribers[job_id]:
                ws_subscribers[job_id].remove(websocket)

    if ui_dist_dir and ui_dist_dir.exists():
        api.mount("/", StaticFiles(directory=str(ui_dist_dir), html=True), name="ui")

    return api


app = create_app()
