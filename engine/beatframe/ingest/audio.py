"""Canonical WAV audio decoding (decode once, use everywhere) + automatic dead-air trimming."""

from __future__ import annotations

import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import soundfile as sf

from beatframe.core.cache import ContentCache, file_sha256
from beatframe.core.registry import registry


@dataclass
class DecodedAudioInfo:
    src_path: Path
    wav_path: Path
    sha256: str
    sample_rate: int
    channels: int
    duration_s: float
    trim_in_s: float
    trim_out_s: float
    fade_out_s: float


def _check_ffmpeg() -> tuple[bool, str]:
    exe = shutil.which("ffmpeg")
    return (True, exe) if exe else (False, "ffmpeg not found on PATH")


@registry.register(
    slot="decoder",
    name="ffmpeg_canonical_wav",
    version="1.0.0",
    licence="LGPL",
    description="Decode input audio once to canonical 48kHz stereo PCM WAV with dead-air auto-trim.",
    availability_check=_check_ffmpeg,
    tags=("audio", "canonical"),
)
class FfmpegCanonicalWavDecoder:
    def __init__(
        self,
        sample_rate: int = 48000,
        channels: int = 2,
        auto_trim_lufs: float = -45.0,
        pre_roll_s: float = 0.15,
    ) -> None:
        self.sample_rate = int(sample_rate)
        self.channels = int(channels)
        self.auto_trim_lufs = float(auto_trim_lufs)
        self.pre_roll_s = float(pre_roll_s)

    def decode(self, src_path: Path, cache: ContentCache) -> DecodedAudioInfo:
        src_path = Path(src_path).resolve()
        if not src_path.exists():
            raise FileNotFoundError(f"Audio file not found: {src_path}")

        sha = file_sha256(src_path)
        wav_path = cache.audio_dir / f"{sha}_{self.sample_rate}hz.wav"

        if not wav_path.exists():
            tmp_wav = wav_path.with_suffix(".tmp.wav")
            cmd = [
                "ffmpeg",
                "-y",
                "-v",
                "error",
                "-i",
                str(src_path),
                "-vn",
                "-ac",
                str(self.channels),
                "-ar",
                str(self.sample_rate),
                "-c:a",
                "pcm_s24le",
                str(tmp_wav),
            ]
            proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
            if proc.returncode != 0:
                tmp_wav.unlink(missing_ok=True)
                raise RuntimeError(f"FFmpeg audio decode failed: {proc.stderr.strip()}")
            tmp_wav.replace(wav_path)

        info = sf.info(str(wav_path))
        duration_s = float(info.duration)
        trim_in_s, trim_out_s, fade_out_s = self._detect_dead_air_and_fade(wav_path, duration_s)

        return DecodedAudioInfo(
            src_path=src_path,
            wav_path=wav_path,
            sha256=sha,
            sample_rate=info.samplerate,
            channels=info.channels,
            duration_s=duration_s,
            trim_in_s=trim_in_s,
            trim_out_s=trim_out_s,
            fade_out_s=fade_out_s,
        )

    def _detect_dead_air_and_fade(
        self, wav_path: Path, duration_s: float
    ) -> tuple[float, float, float]:
        """Detect leading/trailing near-silence (IM-7: < -45 dBFS for > 0.3s) and trailing fade."""
        if duration_s <= 1.0:
            return 0.0, duration_s, 0.0

        audio, sr = sf.read(str(wav_path), dtype="float32", always_2d=True)
        mono = audio.mean(axis=1)
        hop = max(1, int(sr * 0.05))  # 50 ms frames
        win = max(hop, int(sr * 0.40))  # 400 ms momentary window
        n_frames = max(1, (len(mono) - win) // hop + 1)

        rms_db = np.empty(n_frames, dtype=np.float32)
        for idx in range(n_frames):
            seg = mono[idx * hop : idx * hop + win]
            rms = float(np.sqrt(np.mean(seg * seg) + 1e-12))
            rms_db[idx] = 20.0 * np.log10(rms + 1e-12)

        thresh = self.auto_trim_lufs
        audible = np.where(rms_db >= thresh)[0]
        if len(audible) == 0:
            return 0.0, duration_s, 0.0

        first_audible_s = float(audible[0] * hop / sr)
        last_audible_s = min(duration_s, float((audible[-1] * hop + win) / sr))

        # Only trim leading silence if dead air > 0.3s
        trim_in_s = max(0.0, first_audible_s - self.pre_roll_s) if first_audible_s > 0.3 else 0.0
        trim_out_s = (
            min(duration_s, last_audible_s + 0.15)
            if (duration_s - last_audible_s) > 0.3
            else duration_s
        )
        if trim_out_s <= trim_in_s + 0.5:
            trim_in_s, trim_out_s = 0.0, duration_s

        # Detect trailing fade-out: monotonic decline in last few seconds
        fade_out_s = 0.0
        end_idx = min(n_frames - 1, int(trim_out_s * sr / hop))
        peak_recent = float(np.percentile(rms_db[max(0, end_idx - 120) : end_idx + 1], 90))
        if peak_recent > thresh + 8.0:
            drop_thresh = peak_recent - 6.0
            i = end_idx
            while i > 0 and rms_db[i] < drop_thresh:
                i -= 1
            candidate_fade = (end_idx - i) * (hop / sr)
            if 0.8 <= candidate_fade <= 10.0:
                fade_out_s = round(float(candidate_fade), 2)

        return round(trim_in_s, 3), round(trim_out_s, 3), fade_out_s


def decode_canonical_audio(
    src_path: Path,
    cache: ContentCache,
    decoder: FfmpegCanonicalWavDecoder | None = None,
) -> DecodedAudioInfo:
    dec = decoder or FfmpegCanonicalWavDecoder()
    return dec.decode(src_path, cache)
