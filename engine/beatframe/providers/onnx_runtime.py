"""ONNX Runtime provider abstraction (CUDA / Windows ML / CPU execution providers)."""

from __future__ import annotations

from pathlib import Path
from typing import Any


class OnnxRuntimeProvider:
    @staticmethod
    def is_available() -> tuple[bool, str]:
        try:
            import onnxruntime as ort  # type: ignore

            return True, f"onnxruntime {ort.__version__} ({ort.get_available_providers()})"
        except ImportError:
            return False, "onnxruntime not installed (install optional extra 'ai-onnx')"

    @staticmethod
    def create_session(model_path: Path, device: str = "auto") -> Any:
        import onnxruntime as ort  # type: ignore

        avail = set(ort.get_available_providers())
        providers: list[str] = []
        if device != "cpu" and "CUDAExecutionProvider" in avail:
            providers.append("CUDAExecutionProvider")
        if device != "cpu" and "DmlExecutionProvider" in avail:
            providers.append("DmlExecutionProvider")
        providers.append("CPUExecutionProvider")
        return ort.InferenceSession(str(model_path), providers=providers)
