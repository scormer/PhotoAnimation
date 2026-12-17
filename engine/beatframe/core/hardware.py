"""One-time hardware detection: GPUs, GPU AI runtimes and working hardware video encoders.

Drives the ``auto`` profile (full_gpu when the AI models can run on a GPU, lite_cpu otherwise)
and the hardware badge in the UI. Everything is probed once and cached; every probe is
best-effort and falls back to "not available" rather than raising.
"""

from __future__ import annotations

import functools
import subprocess
import sys
import threading
from typing import Any

#: Encoders the app knows how to drive, in preference order (see render/encoder.py).
HW_ENCODERS = ("h264_nvenc", "h264_amf", "h264_qsv")
_SOFTWARE_ADAPTERS = ("microsoft basic", "remote display", "virtual", "parsec", "citrix")


def _vendor(name: str) -> str:
    n = name.lower()
    if any(sw in n for sw in _SOFTWARE_ADAPTERS):
        return "software"
    if "nvidia" in n or "geforce" in n or "quadro" in n or "rtx" in n:
        return "nvidia"
    if "amd" in n or "radeon" in n:
        return "amd"
    if "intel" in n or "arc" in n.split():
        return "intel"
    return "other"


@functools.cache
def list_gpus() -> list[dict[str, str]]:
    """Display adapters reported by Windows (empty elsewhere or if the query fails)."""
    if sys.platform != "win32":
        return []
    try:
        proc = subprocess.run(
            [
                "powershell",
                "-NoProfile",
                "-NonInteractive",
                "-Command",
                "Get-CimInstance Win32_VideoController | ForEach-Object { $_.Name }",
            ],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except (OSError, subprocess.TimeoutExpired):
        return []
    gpus = []
    for line in proc.stdout.splitlines():
        name = line.strip()
        if not name:
            continue
        gpus.append({"name": name, "vendor": _vendor(name)})
    return gpus


@functools.cache
def cuda_info() -> dict[str, Any]:
    try:
        import torch  # type: ignore

        ok = bool(torch.cuda.is_available())
        return {
            "torch_installed": True,
            "available": ok,
            "name": torch.cuda.get_device_name(0) if ok else None,
            "torch_cuda_build": bool(getattr(torch.version, "cuda", None)),
        }
    except Exception:
        return {
            "torch_installed": False,
            "available": False,
            "name": None,
            "torch_cuda_build": False,
        }


@functools.cache
def onnx_info() -> dict[str, Any]:
    try:
        import onnxruntime as ort  # type: ignore

        eps = list(ort.get_available_providers())
        return {
            "installed": True,
            "providers": eps,
            "cuda": "CUDAExecutionProvider" in eps,
            "directml": "DmlExecutionProvider" in eps,
        }
    except Exception:
        return {"installed": False, "providers": [], "cuda": False, "directml": False}


@functools.cache
def usable_encoders() -> dict[str, bool]:
    """Which hardware H.264 encoders pass a real one-frame test encode on this machine."""
    from beatframe.render.encoder import probe_encoder

    return {name: probe_encoder(name)[0] for name in HW_ENCODERS}


def _real_gpus() -> list[dict[str, str]]:
    return [g for g in list_gpus() if g["vendor"] != "software"]


def gpu_ai_backend() -> str | None:
    """'cuda' when the AI models can run on an NVIDIA GPU, else None.

    DirectML (AMD / Intel) was measured to give no real speed-up for the BiRefNet export used
    here, so non-NVIDIA GPUs run the AI models on the CPU (they still get hardware encoding).
    """
    return "cuda" if cuda_info()["available"] else None


def recommended_profile() -> tuple[str, str]:
    """(profile, reason) used for the ``auto`` profile."""
    if gpu_ai_backend() == "cuda":
        return "full_gpu", "NVIDIA CUDA GPU detected: full-quality AI models run on the GPU"
    vendors = {g["vendor"] for g in _real_gpus()}
    if "nvidia" in vendors:
        return "lite_cpu", "NVIDIA GPU found, but the GPU AI packages are not installed"
    if vendors:
        return "lite_cpu", "AI models run on the CPU (GPU AI acceleration is NVIDIA-only)"
    return "lite_cpu", "No GPU detected: AI models run on the CPU"


def _install_hints() -> list[str]:
    """What to install so a detected NVIDIA GPU is used for the AI models."""
    vendors = {g["vendor"] for g in _real_gpus()}
    if "nvidia" in vendors and not (cuda_info()["available"] and onnx_info()["cuda"]):
        return [
            "NVIDIA GPU found: run `uv sync --extra dev --extra ai-cuda --extra ai-torch` in "
            "engine/ to run the AI models on it, then restart the app"
        ]
    return []


@functools.cache
def detect_hardware() -> dict[str, Any]:
    """Full report for /api/health and the UI badge (cached; first call takes a few seconds)."""
    encoders = usable_encoders()
    profile, reason = recommended_profile()
    return {
        "gpus": list_gpus(),
        "cuda": cuda_info(),
        "onnx": onnx_info(),
        "gpu_ai": gpu_ai_backend(),
        "encoders": encoders,
        "video_encoder": next((e for e in HW_ENCODERS if encoders.get(e)), "libx264"),
        "recommended_profile": profile,
        "reason": reason,
        "hints": _install_hints(),
    }


def _warm_up() -> None:
    detect_hardware()
    if recommended_profile()[0] == "full_gpu":
        # The full_gpu profile wants BiRefNet: fetch its weights once (~220 MB) so the next
        # photos get GPU saliency. Until then the OpenCV saliency fallback is used.
        from beatframe.core.model_manager import ModelManager

        ModelManager().ensure_model("birefnet_lite")


def warm_up_in_background() -> None:
    """Start detection early so the first project / health call does not wait for it."""
    threading.Thread(target=_warm_up, name="hw-detect", daemon=True).start()
