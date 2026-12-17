"""Vendor-agnostic AI runtime & remote VLM transport adapters."""

from beatframe.providers.onnx_runtime import OnnxRuntimeProvider
from beatframe.providers.torch_runtime import TorchRuntimeProvider
from beatframe.providers.vlm_http_base import HttpVlmProvider, VlmGroundingResult

__all__ = [
    "HttpVlmProvider",
    "OnnxRuntimeProvider",
    "TorchRuntimeProvider",
    "VlmGroundingResult",
]
