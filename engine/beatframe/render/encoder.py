"""Swappable FFmpeg video encoder plugins (NVENC GPU + libx264 CPU fallback)."""

from __future__ import annotations

import functools
import shutil
import subprocess
from collections.abc import Callable, Iterable
from pathlib import Path

from beatframe.core.registry import registry
from beatframe.schema.project import ProjectDocument


def _ffmpeg_has_encoder(encoder_name: str) -> tuple[bool, str]:
    exe = shutil.which("ffmpeg")
    if not exe:
        return False, "ffmpeg not found on PATH"
    proc = subprocess.run(
        [exe, "-hide_banner", "-encoders"], capture_output=True, text=True, check=False
    )
    if encoder_name in proc.stdout:
        return True, f"{encoder_name} available"
    return False, f"{encoder_name} not compiled into ffmpeg"


@functools.cache
def _ffmpeg_can_encode(encoder_name: str) -> tuple[bool, str]:
    """Hardware encoders: being compiled into ffmpeg is not enough (most Windows builds include
    NVENC), so encode one tiny test frame to prove the GPU/driver is actually there.
    """
    ok, why = _ffmpeg_has_encoder(encoder_name)
    if not ok:
        return ok, why
    exe = shutil.which("ffmpeg") or "ffmpeg"
    try:
        proc = subprocess.run(
            [
                exe, "-hide_banner", "-loglevel", "error",
                "-f", "lavfi", "-i", "color=c=black:s=256x256:d=0.1",
                "-frames:v", "1", "-c:v", encoder_name, "-f", "null", "-",
            ],
            capture_output=True, text=True, check=False, timeout=20,
        )  # fmt: skip
    except (OSError, subprocess.TimeoutExpired) as exc:
        return False, f"{encoder_name} test encode failed: {exc}"
    if proc.returncode == 0:
        return True, f"{encoder_name} available (test encode OK)"
    last = (proc.stderr.strip().splitlines() or ["no compatible GPU/driver"])[-1]
    return False, f"{encoder_name} unusable on this machine: {last}"


class FfmpegVideoEncoder:
    def __init__(
        self,
        codec: str = "libx264",
        crf: int | None = 18,
        cq: int | None = None,
        preset: str = "medium",
        audio_bitrate: str = "256k",
    ) -> None:
        self.codec = codec
        self.crf = crf
        self.cq = cq
        self.preset = preset
        self.audio_bitrate = audio_bitrate

    def encode_project(
        self,
        project: ProjectDocument,
        frames: Iterable[bytes],
        out_path: Path,
        *,
        progress_cb: Callable[[int, int], None] | None = None,
    ) -> Path:
        out_path = Path(out_path).resolve()
        out_path.parent.mkdir(parents=True, exist_ok=True)

        w, h = project.output.width, project.output.height
        fps_str = f"{project.output.fps[0]}/{project.output.fps[1]}"
        total_frames = project.timeline.total_frames
        duration_s = total_frames / project.output.fps_float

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
        ]

        has_audio = bool(project.music) and Path(project.music[0].wav).exists()
        audio_filter: list[str] = []
        if has_audio:
            track = project.music[0]
            cmd += [
                "-ss",
                f"{track.range.in_s:.4f}",
                "-t",
                f"{duration_s:.4f}",
                "-i",
                str(Path(track.wav).resolve()),
            ]
            if track.fade_out_s > 0.05 and duration_s > track.fade_out_s:
                fade_start = max(0.0, duration_s - track.fade_out_s)
                audio_filter = ["-af", f"afade=t=out:st={fade_start:.3f}:d={track.fade_out_s:.3f}"]

        cmd += [
            "-map",
            "0:v:0",
        ]
        if has_audio:
            cmd += ["-map", "1:a:0"]
        cmd += audio_filter

        cmd += [
            "-c:v",
            self.codec,
            "-preset",
            self.preset,
            "-pix_fmt",
            "yuv420p",
            "-colorspace",
            "bt709",
            "-color_primaries",
            "bt709",
            "-color_trc",
            "bt709",
        ]
        if "nvenc" in self.codec:
            cmd += ["-rc", "vbr", "-cq", str(self.cq if self.cq is not None else 19), "-b:v", "0"]
        else:
            cmd += ["-crf", str(self.crf if self.crf is not None else 18)]

        if has_audio:
            cmd += ["-c:a", "aac", "-b:a", self.audio_bitrate, "-shortest"]

        cmd += ["-movflags", "+faststart", str(out_path)]

        proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
        assert proc.stdin is not None
        try:
            for idx, frame_bytes in enumerate(frames):
                proc.stdin.write(frame_bytes)
                if progress_cb and (idx % 15 == 0 or idx == total_frames - 1):
                    progress_cb(idx + 1, total_frames)
            proc.stdin.close()
        except BrokenPipeError:
            pass

        stderr_bytes = proc.stderr.read() if proc.stderr else b""
        ret = proc.wait()
        if ret != 0:
            raise RuntimeError(
                f"FFmpeg encode failed ({self.codec}): {stderr_bytes.decode('utf-8', 'replace')}"
            )
        return out_path


@registry.register(
    slot="encoder",
    name="ffmpeg_nvenc",
    version="1.0.0",
    licence="LGPL",
    requires_gpu=False,
    description="Hardware-accelerated NVIDIA NVENC MP4 encoder via FFmpeg.",
    availability_check=lambda: _ffmpeg_can_encode("h264_nvenc"),
    tags=("nvenc", "gpu", "mp4"),
)
class FfmpegNvencEncoder(FfmpegVideoEncoder):
    def __init__(self, codec: str = "h264_nvenc", cq: int = 19, preset: str = "p5") -> None:
        super().__init__(codec=codec, crf=None, cq=cq, preset=preset)


@registry.register(
    slot="encoder",
    name="ffmpeg_x264",
    version="1.0.0",
    licence="GPL",
    requires_gpu=False,
    description="Software libx264 MP4 encoder fallback via FFmpeg.",
    availability_check=lambda: _ffmpeg_has_encoder("libx264"),
    tags=("cpu", "fallback", "mp4"),
)
class FfmpegX264Encoder(FfmpegVideoEncoder):
    def __init__(self, codec: str = "libx264", crf: int = 18, preset: str = "medium") -> None:
        super().__init__(codec=codec, crf=crf, cq=None, preset=preset)
