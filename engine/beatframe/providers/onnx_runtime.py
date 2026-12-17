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
            providers.append(
                (
                    "CUDAExecutionProvider",
                    {
                        "cudnn_conv_algo_search": "HEURISTIC",
                        # Grow the GPU memory pool by what is needed, not to the next power of
                        # two, so the pool stays close to the model's real working set.
                        "arena_extend_strategy": "kSameAsRequested",
                    },
                )
            )
        if device != "cpu" and "DmlExecutionProvider" in avail:
            providers.append("DmlExecutionProvider")
        providers.append("CPUExecutionProvider")
        opts = ort.SessionOptions()
        # Memory-pattern planning pre-allocates one block for the whole graph. For large
        # models (BiRefNet at 1024 px: ~9 GB of activations) that block overflows a 12 GB card
        # into shared system memory and made every run after the first ~10x slower
        # (measured: 1.9 s -> 0.19 s per photo on an RTX 4070 Ti, identical output).
        opts.enable_mem_pattern = False
        if "DmlExecutionProvider" in providers:  # onnxruntime-directml, if a user installs it
            # DirectML requires sequential execution (see onnxruntime DirectML EP docs)
            opts.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
        return ort.InferenceSession(str(model_path), sess_options=opts, providers=providers)

    @staticmethod
    def uses_gpu(session: Any) -> bool:
        return "CUDAExecutionProvider" in session.get_providers()

    @staticmethod
    def release_gpu_memory_run_options() -> Any:
        """Run options that hand the GPU memory pool back to the driver after each run.

        Keeps a big model from holding gigabytes between photos, so the preview, the MP4
        export and other applications get the GPU memory back (measured cost: ~0.08 s/run).
        """
        import onnxruntime as ort  # type: ignore

        ro = ort.RunOptions()
        ro.add_run_config_entry("memory.enable_memory_arena_shrinkage", "gpu:0")
        return ro
