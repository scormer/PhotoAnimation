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
        providers: list[Any] = []
        if device != "cpu" and "CUDAExecutionProvider" in avail:
            # onnxruntime-gpu reuses the CUDA / cuDNN DLLs shipped with the CUDA torch wheels:
            # importing torch first puts them on the DLL search path.
            try:
                import torch  # type: ignore  # noqa: F401

                if hasattr(ort, "preload_dlls"):
                    ort.preload_dlls()
            except Exception:
                pass
            providers.append(("CUDAExecutionProvider", {"cudnn_conv_algo_search": "HEURISTIC"}))
        if device != "cpu" and "DmlExecutionProvider" in avail:
            providers.append("DmlExecutionProvider")
        providers.append("CPUExecutionProvider")
        opts = ort.SessionOptions()
        if "DmlExecutionProvider" in providers:  # onnxruntime-directml, if a user installs it
            # DirectML requires these (see onnxruntime DirectML EP docs)
            opts.enable_mem_pattern = False
            opts.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
        return ort.InferenceSession(str(model_path), sess_options=opts, providers=providers)
