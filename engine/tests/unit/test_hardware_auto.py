"""Automatic GPU detection: the ``auto`` profile, install hints and encoder fallback."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from beatframe.core import hardware
from beatframe.core.config import list_profiles, load_pipeline_config


@pytest.fixture
def fake_hw(monkeypatch: pytest.MonkeyPatch):  # type: ignore[no-untyped-def]
    """Patch the probes; returns a setter (gpus, cuda, onnx_cuda)."""

    def set_hw(gpus: list[str], cuda: bool, onnx_cuda: bool = False) -> None:
        listed = [{"name": n, "vendor": hardware._vendor(n)} for n in gpus]
        monkeypatch.setattr(hardware, "list_gpus", lambda: listed)
        monkeypatch.setattr(
            hardware,
            "cuda_info",
            lambda: {"torch_installed": cuda, "available": cuda, "name": None},
        )
        monkeypatch.setattr(
            hardware,
            "onnx_info",
            lambda: {"installed": True, "providers": [], "cuda": onnx_cuda, "directml": False},
        )

    return set_hw


def test_auto_is_listed_first_and_resolves_to_a_real_profile() -> None:
    assert list_profiles()[0] == "auto"
    assert load_pipeline_config("auto").profile in ("full_gpu", "lite_cpu")


def test_nvidia_with_cuda_runtimes_gets_full_gpu(fake_hw) -> None:  # type: ignore[no-untyped-def]
    fake_hw(["Intel(R) UHD Graphics 770", "NVIDIA GeForce RTX 4070 Ti"], cuda=True, onnx_cuda=True)
    assert hardware.recommended_profile()[0] == "full_gpu"
    assert hardware._install_hints() == []
    assert load_pipeline_config("auto").profile == "full_gpu"


def test_nvidia_without_gpu_packages_runs_on_cpu_and_says_how_to_fix(fake_hw) -> None:  # type: ignore[no-untyped-def]
    fake_hw(["NVIDIA GeForce RTX 3060"], cuda=False)
    profile, reason = hardware.recommended_profile()
    assert profile == "lite_cpu" and "not installed" in reason
    assert "ai-cuda" in hardware._install_hints()[0]


@pytest.mark.parametrize(
    "gpus", [["AMD Radeon RX 7800 XT"], ["Intel(R) Arc(TM) A770 Graphics"], []]
)
def test_non_nvidia_or_no_gpu_uses_cpu_ai_without_bogus_hints(fake_hw, gpus) -> None:  # type: ignore[no-untyped-def]
    fake_hw(gpus, cuda=False)
    assert hardware.recommended_profile()[0] == "lite_cpu"
    assert hardware._install_hints() == []


def test_software_adapters_do_not_count_as_gpus(fake_hw) -> None:  # type: ignore[no-untyped-def]
    fake_hw(["Microsoft Basic Display Adapter", "Microsoft Remote Display Adapter"], cuda=False)
    assert hardware._real_gpus() == []
    assert "No GPU" in hardware.recommended_profile()[1]


def test_every_profile_tries_hardware_encoders_before_x264() -> None:
    for name in ("full_gpu", "lite_cpu", "fast_dev"):
        chain = [e.provider for e in load_pipeline_config(name).output.encoder.resolved_chain()]
        assert chain == ["ffmpeg_nvenc", "ffmpeg_amf", "ffmpeg_qsv", "ffmpeg_x264"], name


def test_failed_gpu_encode_is_redone_on_the_cpu(monkeypatch: pytest.MonkeyPatch) -> None:
    from beatframe import pipeline as pl
    from beatframe.render import encoder as enc

    calls: list[str] = []

    class BrokenGpuEncoder:
        def encode_project(self, project: Any, frames: Any, out: Path, **_: Any) -> Path:
            list(frames)
            calls.append("gpu")
            raise RuntimeError("driver reset")

    def fake_x264_encode(self: Any, project: Any, frames: Any, out: Path, **_: Any) -> Path:
        assert list(frames) == [b"f1", b"f2"]  # frames were rendered again
        calls.append("cpu")
        return out

    renderer = SimpleNamespace(iter_project_frames=lambda *_a, **_k: iter([b"f1", b"f2"]))

    def fake_resolve(_cfg: Any, _group: str, slot: str) -> Any:
        if slot == "renderer":
            return SimpleNamespace(instance=renderer)
        return SimpleNamespace(
            instance=BrokenGpuEncoder(), spec=SimpleNamespace(name="ffmpeg_nvenc")
        )

    monkeypatch.setattr(pl.registry, "resolve_from_config", fake_resolve)
    monkeypatch.setattr(enc.FfmpegX264Encoder, "encode_project", fake_x264_encode)
    out = pl.BeatFrameEngine(load_pipeline_config("fast_dev")).render_mp4(
        SimpleNamespace(),
        Path("x.mp4"),  # type: ignore[arg-type]
    )
    assert out == Path("x.mp4") and calls == ["gpu", "cpu"]


def test_cpu_x264_fallback_is_allowed_by_the_default_permissive_licence_profile() -> None:
    """Without a GPU encoder the chain must still end in a usable CPU encoder."""
    import beatframe.pipeline  # noqa: F401  (registers providers)
    from beatframe.core.registry import registry

    cfg = load_pipeline_config("fast_dev", overrides=["output.encoder.provider=ffmpeg_x264"])
    assert cfg.licence_profile.value == "permissive"
    assert registry.resolve_from_config(cfg, "output", "encoder").spec.name == "ffmpeg_x264"
