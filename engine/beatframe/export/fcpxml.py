"""DaVinci Resolve FCPXML 1.10 exporters: Path A1 (pan-rect / Dynamic Zoom), Path A2 (keyframed transform), and Baked fallback."""

from __future__ import annotations

import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

from lxml import etree
from PIL import Image, ImageOps

from beatframe.core.registry import registry
from beatframe.core.timebase import frame_duration_fcpxml, frame_to_fcpxml
from beatframe.render.easing import interpolate_rect
from beatframe.render.glsl_renderer import ModernGlRenderer
from beatframe.schema.planning import EaseType, ExportClass, Shot, TransitionType
from beatframe.schema.project import OutputSpec, PhotoAsset, ProjectDocument

EASE_TO_FCPXML_INTERP = {
    EaseType.LINEAR: ("linear", "linear"),
    EaseType.EASE_IN: ("easeIn", "smooth"),
    EaseType.EASE_OUT: ("easeOut", "smooth"),
    EaseType.EASE_IN_OUT: ("ease", "smooth"),
}

HOW_TO_OPEN_TEMPLATE = """BeatFrame -> DaVinci Resolve Import Instructions
=================================================
Export mode : {mode}
Timeline FPS: {fps_num}/{fps_den} ({width}x{height})
Audio master: audio/{wav_name} (canonical 48kHz PCM WAV — keeps frame-exact beat sync)

Steps in DaVinci Resolve (Free or Studio):
1. Create a new project and set Project Settings -> Master Settings ->
   Timeline frame rate to {fps_num} fps (resolution {width}x{height}).
2. Choose File -> Import -> Timeline... and select "{xml_name}".
3. In the Import XML dialog:
   - Check "Automatically import source clips into media pool"
   - Check "Use sizing information"
   - Leave "Ignore file extensions when matching" unchecked.
4. If prompted to relink media, point Resolve to this folder (media/ and audio/).
5. Your beat markers, section markers, dissolves, and start->end motion are ready to grade!
"""


@dataclass
class ExportPackageResult:
    package_dir: Path
    fcpxml_path: Path
    mode: str
    warnings: list[str]
    baked_shot_ids: list[str]


def _file_uri(path: Path) -> str:
    return path.resolve().as_uri()


def _bake_exif_media(project: ProjectDocument, media_dir: Path) -> dict[str, Path]:
    """Re-save used photos with EXIF orientation baked in and orientation tag reset to 1 (PRD §13.3)."""
    media_dir.mkdir(parents=True, exist_ok=True)
    used_ids = sorted({s.asset for s in project.timeline.shots})
    exported: dict[str, Path] = {}
    for aid in used_ids:
        asset = project.assets[aid]
        src = Path(asset.path)
        dst = media_dir / f"{aid}_{src.stem}.jpg"
        if not dst.exists():
            with Image.open(src) as raw:
                oriented = ImageOps.exif_transpose(raw).convert("RGB")
                oriented.save(dst, format="JPEG", quality=96, subsampling=0)
        exported[aid] = dst
    return exported


def _pan_rect_insets(rect: list[float], asset: PhotoAsset) -> dict[str, str]:
    """Convert normalized (x, y, w, h) crop to FCPXML pan-rect inset percentages (% of image height).

    PRD §13.3 Path A1: DTD crop values are percentages relative to frame height.
    """
    x, y, w, h = rect
    r_i = asset.w / float(max(1, asset.h))
    # Insets from each edge expressed as percentage of image height
    left = max(0.0, x * r_i * 100.0)
    right = max(0.0, (1.0 - (x + w)) * r_i * 100.0)
    top = max(0.0, y * 100.0)
    bottom = max(0.0, (1.0 - (y + h)) * 100.0)
    return {
        "left": f"{left:.4f}",
        "top": f"{top:.4f}",
        "right": f"{right:.4f}",
        "bottom": f"{bottom:.4f}",
    }


def _transform_params(
    rect: list[float], asset: PhotoAsset, output: OutputSpec
) -> tuple[float, float, float]:
    """Convert normalized (x, y, w, h) crop to FCPXML adjust-transform (scale, pos_x, pos_y) (PRD §13.3 A2)."""
    x, y, w, h = rect
    r_i = asset.w / float(max(1, asset.h))
    r_t = output.aspect_ratio
    if r_i >= r_t:
        w_fit = float(output.width)
        h_fit = output.width / r_i
    else:
        h_fit = float(output.height)
        w_fit = output.height * r_i

    scale = output.width / max(1e-4, w * w_fit)
    dcx = 0.5 - (x + w * 0.5)
    dcy = (y + h * 0.5) - 0.5  # Y-up in FCPXML/Resolve
    px = dcx * w_fit * scale / float(output.height) * 100.0
    py = dcy * h_fit * scale / float(output.height) * 100.0
    return scale, px, py


def _add_motion_a1(clip_el: etree._Element, shot: Shot, asset: PhotoAsset) -> None:
    crop = etree.SubElement(clip_el, "adjust-crop", mode="pan")
    etree.SubElement(crop, "pan-rect", **_pan_rect_insets(shot.motion.start, asset))
    etree.SubElement(crop, "pan-rect", **_pan_rect_insets(shot.motion.end, asset))


def _add_motion_a2(
    clip_el: etree._Element,
    shot: Shot,
    asset: PhotoAsset,
    output: OutputSpec,
    clip_dur_frames: int,
) -> None:
    fps = output.fps
    s0, px0, py0 = _transform_params(shot.motion.start, asset, output)
    s1, px1, py1 = _transform_params(shot.motion.end, asset, output)
    interp, curve = EASE_TO_FCPXML_INTERP.get(shot.motion.ease, ("linear", "linear"))

    xform = etree.SubElement(
        clip_el,
        "adjust-transform",
        position=f"{px0:.4f} {py0:.4f}",
        scale=f"{s0:.5f} {s0:.5f}",
    )
    p_pos = etree.SubElement(xform, "param", name="position")
    kf_pos = etree.SubElement(p_pos, "keyframeAnimation")
    etree.SubElement(
        kf_pos, "keyframe", time="0s", value=f"{px0:.4f} {py0:.4f}", interp=interp, curve=curve
    )
    etree.SubElement(
        kf_pos,
        "keyframe",
        time=frame_to_fcpxml(max(1, clip_dur_frames - 1), fps),
        value=f"{px1:.4f} {py1:.4f}",
        interp=interp,
        curve=curve,
    )

    p_scale = etree.SubElement(xform, "param", name="scale")
    kf_scale = etree.SubElement(p_scale, "keyframeAnimation")
    etree.SubElement(
        kf_scale, "keyframe", time="0s", value=f"{s0:.5f} {s0:.5f}", interp=interp, curve=curve
    )
    etree.SubElement(
        kf_scale,
        "keyframe",
        time=frame_to_fcpxml(max(1, clip_dur_frames - 1), fps),
        value=f"{s1:.5f} {s1:.5f}",
        interp=interp,
        curve=curve,
    )


def build_fcpxml_tree(
    project: ProjectDocument,
    media_paths: dict[str, Path],
    wav_path: Path | None,
    *,
    motion_mode: str = "a1",  # a1 | a2 | baked
    baked_clips: dict[str, tuple[Path, int]] | None = None,
    include_markers: str = "sections_and_downbeats",  # none | sections | sections_and_downbeats | all_beats
) -> tuple[etree._Element, list[str]]:
    """Build an FCPXML 1.10 document tree with exact rational timing, overlaps, motion & markers."""
    warnings: list[str] = []
    fps = project.output.fps
    shots = project.timeline.shots
    total_frames = project.timeline.total_frames or (shots[-1].out_frame if shots else 0)
    baked_map = baked_clips or {}

    root = etree.Element("fcpxml", version="1.10")
    resources = etree.SubElement(root, "resources")

    fmt_attrs = {"id": "r1"}
    # Named FFVideoFormat presets exist only for 16:9 sizes; vertical/square/4:5 timelines are
    # custom formats defined by width/height alone.
    if project.output.width * 9 == project.output.height * 16:
        fmt_attrs["name"] = f"FFVideoFormat{project.output.height}p{fps[0]}"
    etree.SubElement(
        resources,
        "format",
        **fmt_attrs,
        frameDuration=frame_duration_fcpxml(fps),
        width=str(project.output.width),
        height=str(project.output.height),
        colorSpace="1-1-1 (Rec. 709)",
    )
    # Cross Dissolve effect resource
    etree.SubElement(
        resources,
        "effect",
        id="r_dissolve",
        name="Cross Dissolve",
        uid="FxPlug:4731E73A-8DAC-4113-9A30-AE85B1761265",
    )

    # Register image / baked video assets
    asset_res_ids: dict[str, str] = {}
    res_counter = 2
    for shot in shots:
        if shot.id in baked_map:
            clip_path, clip_frames = baked_map[shot.id]
            rid = f"r{res_counter}"
            res_counter += 1
            asset_res_ids[f"shot:{shot.id}"] = rid
            asset_el = etree.SubElement(
                resources,
                "asset",
                id=rid,
                name=clip_path.name,
                start="0s",
                duration=frame_to_fcpxml(clip_frames, fps),
                hasVideo="1",
                format="r1",
            )
            etree.SubElement(asset_el, "media-rep", kind="original-media", src=_file_uri(clip_path))
        elif shot.asset not in asset_res_ids:
            rid = f"r{res_counter}"
            res_counter += 1
            asset_res_ids[shot.asset] = rid
            img_path = media_paths[shot.asset]
            # Give still assets generous duration (30s) so Resolve never reports insufficient handles
            still_dur = frame_to_fcpxml(int(30 * project.output.fps_float), fps)
            asset_el = etree.SubElement(
                resources,
                "asset",
                id=rid,
                name=img_path.name,
                start="0s",
                duration=still_dur,
                hasVideo="1",
                format="r1",
            )
            etree.SubElement(asset_el, "media-rep", kind="original-media", src=_file_uri(img_path))

    audio_rid: str | None = None
    if wav_path and wav_path.exists():
        audio_rid = f"r{res_counter}"
        res_counter += 1
        audio_dur = frame_to_fcpxml(
            max(
                total_frames,
                int(project.music_map.duration_s * project.output.fps_float)
                if project.music_map
                else total_frames,
            ),
            fps,
        )
        a_el = etree.SubElement(
            resources,
            "asset",
            id=audio_rid,
            name=wav_path.name,
            start="0s",
            duration=audio_dur,
            hasAudio="1",
            audioSources="1",
            audioChannels="2",
            audioRate="48000",
        )
        etree.SubElement(a_el, "media-rep", kind="original-media", src=_file_uri(wav_path))

    library = etree.SubElement(root, "library")
    event = etree.SubElement(library, "event", name=project.name)
    proj_el = etree.SubElement(event, "project", name=project.name)
    seq = etree.SubElement(
        proj_el,
        "sequence",
        format="r1",
        duration=frame_to_fcpxml(total_frames, fps),
        tcStart="0s",
        tcFormat="NDF",
        audioLayout="stereo",
        audioRate="48k",
    )
    spine = etree.SubElement(seq, "spine")

    for idx, shot in enumerate(shots):
        # Handle incoming transition overlap (PRD §9.4: centered dissolve overlaps L/2 on both sides)
        trans = shot.transition_in
        if idx > 0 and trans.type != TransitionType.CUT and trans.frames >= 2:
            if trans.export_class == ExportClass.BAKE_ONLY and motion_mode != "baked":
                warnings.append(
                    f"Shot {shot.id}: transition '{trans.type.value}' is bake-only; downgraded to Cross Dissolve in editable FCPXML."
                )
            trans_offset = shot.in_frame - trans.frames // 2
            tr_el = etree.SubElement(
                spine,
                "transition",
                name="Cross Dissolve",
                offset=frame_to_fcpxml(max(0, trans_offset), fps),
                duration=frame_to_fcpxml(trans.frames, fps),
            )
            etree.SubElement(tr_el, "filter-video", ref="r_dissolve", name="Cross Dissolve")

        is_baked = shot.id in baked_map
        rid = asset_res_ids[f"shot:{shot.id}"] if is_baked else asset_res_ids[shot.asset]
        clip_dur = shot.duration_frames
        # For stills, provide start offset of 60 frames into the 30s asset so left handles always exist
        clip_start = "0s" if is_baked else frame_to_fcpxml(60, fps)

        clip_el = etree.SubElement(
            spine,
            "asset-clip",
            ref=rid,
            name=f"{shot.id}_{project.assets[shot.asset].filename}",
            offset=frame_to_fcpxml(shot.in_frame, fps),
            start=clip_start,
            duration=frame_to_fcpxml(clip_dur, fps),
            format="r1",
            tcFormat="NDF",
        )

        if not is_baked:
            asset = project.assets[shot.asset]
            if motion_mode == "a1":
                _add_motion_a1(clip_el, shot, asset)
            elif motion_mode == "a2":
                _add_motion_a2(clip_el, shot, asset, project.output, clip_dur)

        # Attach connected canonical audio track on lane -1 to the first clip (standard FCPXML)
        if idx == 0 and audio_rid is not None and project.music:
            track = project.music[0]
            in_audio_f = int(round(track.range.in_s * project.output.fps_float))
            a_clip = etree.SubElement(
                clip_el,
                "asset-clip",
                ref=audio_rid,
                lane="-1",
                name=wav_path.name if wav_path else "audio.wav",
                offset=clip_start,
                start=frame_to_fcpxml(in_audio_f, fps),
                duration=frame_to_fcpxml(total_frames, fps),
                role="music",
            )
            # Attach beat/section markers on the audio track so they span the whole timeline cleanly
            if project.music_map and include_markers != "none":
                t0 = track.range.in_s
                t1 = track.range.out_s
                for sec in project.music_map.sections:
                    if t0 <= sec.start < t1:
                        mf = int(round(sec.start * project.output.fps_float))
                        etree.SubElement(
                            a_clip,
                            "marker",
                            start=frame_to_fcpxml(mf, fps),
                            duration=frame_duration_fcpxml(fps),
                            value=f"SECTION: {sec.label.upper()} (I={sec.intensity:.2f})",
                        )
                if include_markers in ("sections_and_downbeats", "all_beats"):
                    for bi, bp in enumerate(project.music_map.beats):
                        if not (t0 <= bp.t < t1):
                            continue
                        if include_markers == "sections_and_downbeats" and bp.pos != 1:
                            continue
                        mf = int(round(bp.t * project.output.fps_float))
                        tag = f"DB {bi + 1}" if bp.pos == 1 else f"B {bi + 1}"
                        etree.SubElement(
                            a_clip,
                            "marker",
                            start=frame_to_fcpxml(mf, fps),
                            duration=frame_duration_fcpxml(fps),
                            value=tag,
                        )

    return root, warnings


def _write_fcpxml_file(root: etree._Element, path: Path) -> None:
    xml_bytes = etree.tostring(
        root,
        xml_declaration=True,
        encoding="UTF-8",
        doctype="<!DOCTYPE fcpxml>",
        pretty_print=True,
    )
    path.write_bytes(xml_bytes)


def _export_resolve_package(
    project: ProjectDocument,
    out_dir: Path,
    *,
    motion_mode: str,
    include_markers: str = "sections_and_downbeats",
    bake_all: bool = False,
) -> ExportPackageResult:
    out_dir = Path(out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    media_dir = out_dir / "media"
    audio_dir = out_dir / "audio"
    audio_dir.mkdir(parents=True, exist_ok=True)

    media_paths = _bake_exif_media(project, media_dir)

    wav_dst: Path | None = None
    if project.music and Path(project.music[0].wav).exists():
        wav_src = Path(project.music[0].wav)
        wav_dst = audio_dir / f"{project.project_id}_master_48k.wav"
        if not wav_dst.exists():
            shutil.copy2(wav_src, wav_dst)

    baked_clips: dict[str, tuple[Path, int]] = {}
    if bake_all:
        baked_dir = out_dir / "baked_clips"
        baked_dir.mkdir(parents=True, exist_ok=True)
        renderer = ModernGlRenderer(supersample=1)
        w, h = project.output.width, project.output.height
        fps_str = f"{project.output.fps[0]}/{project.output.fps[1]}"
        for shot in project.timeline.shots:
            clip_path = baked_dir / f"{shot.id}.mov"
            n_frames = shot.duration_frames
            img_path = media_paths[shot.asset]
            cmd = [
                "ffmpeg",
                "-y",
                "-v",
                "error",
                "-f",
                "rawvideo",
                "-pix_fmt",
                "rgb24",
                "-s:v",
                f"{w}x{h}",
                "-r",
                fps_str,
                "-i",
                "pipe:0",
                "-c:v",
                "prores_ks",
                "-profile:v",
                "3",
                "-pix_fmt",
                "yuv422p10le",
                str(clip_path),
            ]
            proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
            assert proc.stdin is not None
            for f in range(n_frames):
                u = f / float(max(1, n_frames - 1))
                rect = interpolate_rect(shot.motion.start, shot.motion.end, u, shot.motion.ease)
                rgb = renderer.render_single_frame(img_path, rect, w, h)
                proc.stdin.write(rgb.tobytes())
            proc.stdin.close()
            proc.wait()
            baked_clips[shot.id] = (clip_path, n_frames)

    root, warnings = build_fcpxml_tree(
        project,
        media_paths,
        wav_dst,
        motion_mode="baked" if bake_all else motion_mode,
        baked_clips=baked_clips,
        include_markers=include_markers,
    )
    safe_name = (
        "".join(c if c.isalnum() or c in ("-", "_") else "_" for c in project.name).strip("_")
        or "BeatFrame"
    )
    xml_path = out_dir / f"{safe_name}.fcpxml"
    _write_fcpxml_file(root, xml_path)

    (out_dir / "HOW_TO_OPEN_IN_RESOLVE.txt").write_text(
        HOW_TO_OPEN_TEMPLATE.format(
            mode="Baked ProRes 422 HQ"
            if bake_all
            else f"Editable FCPXML 1.10 ({motion_mode.upper()})",
            fps_num=project.output.fps[0],
            fps_den=project.output.fps[1],
            width=project.output.width,
            height=project.output.height,
            wav_name=wav_dst.name if wav_dst else "(none)",
            xml_name=xml_path.name,
        ),
        encoding="utf-8",
    )

    return ExportPackageResult(
        package_dir=out_dir,
        fcpxml_path=xml_path,
        mode="baked" if bake_all else motion_mode,
        warnings=warnings,
        baked_shot_ids=sorted(baked_clips.keys()),
    )


@registry.register(
    slot="nle_exporter",
    name="fcpxml_a1_pan_rect",
    version="1.0.0",
    licence="MIT",
    description="DaVinci Resolve editable FCPXML 1.10 using Ken Burns pan-rect -> Dynamic Zoom (Path A1).",
    tags=("resolve", "fcpxml", "editable"),
)
class FcpxmlA1PanRectExporter:
    def __init__(self, include_markers: str = "sections_and_downbeats") -> None:
        self.include_markers = include_markers

    def export(self, project: ProjectDocument, out_dir: Path) -> ExportPackageResult:
        return _export_resolve_package(
            project, out_dir, motion_mode="a1", include_markers=self.include_markers
        )


@registry.register(
    slot="nle_exporter",
    name="fcpxml_a2_transform",
    version="1.0.0",
    licence="MIT",
    description="DaVinci Resolve editable FCPXML 1.10 using keyframed adjust-transform scale/position (Path A2).",
    tags=("resolve", "fcpxml", "keyframes"),
)
class FcpxmlA2TransformExporter:
    def __init__(self, include_markers: str = "sections_and_downbeats") -> None:
        self.include_markers = include_markers

    def export(self, project: ProjectDocument, out_dir: Path) -> ExportPackageResult:
        return _export_resolve_package(
            project, out_dir, motion_mode="a2", include_markers=self.include_markers
        )


@registry.register(
    slot="nle_exporter",
    name="resolve_baked",
    version="1.0.0",
    licence="MIT",
    description="Pixel-exact baked ProRes 422 HQ per-shot clips + Resolve FCPXML timeline.",
    tags=("resolve", "baked", "exact"),
)
class ResolveBakedExporter:
    def __init__(self, include_markers: str = "sections_and_downbeats") -> None:
        self.include_markers = include_markers

    def export(self, project: ProjectDocument, out_dir: Path) -> ExportPackageResult:
        return _export_resolve_package(
            project,
            out_dir,
            motion_mode="baked",
            include_markers=self.include_markers,
            bake_all=True,
        )
