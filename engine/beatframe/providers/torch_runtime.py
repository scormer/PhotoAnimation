"""PyTorch runtime abstraction (CUDA / CPU device selection and availability)."""

from __future__ import annotations

from typing import Any


class TorchRuntimeProvider:
    @staticmethod
    def is_available() -> tuple[bool, str]:
        try:
            import torch  # type: ignore

            dev = "cuda" if torch.cuda.is_available() else "cpu"
            return True, f"torch {torch.__version__} ({dev})"
        except ImportError:
            return False, "torch not installed (install optional extra 'ai-torch')"

    @staticmethod
    def select_device(preferred: str = "auto") -> str:
        import torch  # type: ignore

        if preferred == "cpu":
            return "cpu"
        if preferred == "cuda" and torch.cuda.is_available():
            return "cuda"
        return "cuda" if torch.cuda.is_available() else "cpu"

    @staticmethod
    def device_info() -> dict[str, Any]:
        try:
            import torch  # type: ignore

            cuda = bool(torch.cuda.is_available())
            return {
                "installed": True,
                "version": str(torch.__version__),
                "cuda_available": cuda,
                "gpu_name": torch.cuda.get_device_name(0) if cuda else None,
            }
        except ImportError:
            return {"installed": False, "cuda_available": False, "gpu_name": None}
