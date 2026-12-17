"""Swappable SaliencyDetector plugins: BiRefNet-lite ONNX (MIT) + Spectral Residual CPU fallback."""

from __future__ import annotations

import logging

import cv2
import numpy as np

from beatframe.core.model_manager import ModelManager
from beatframe.core.registry import registry
from beatframe.providers.onnx_runtime import OnnxRuntimeProvider
from beatframe.schema.vision import BBox, DeadSpaceBands, SaliencyInfo
from beatframe.vision.protocols import SaliencyResult

log = logging.getLogger(__name__)


def compute_dead_space_bands(bgr: np.ndarray) -> DeadSpaceBands:
    """Detect flat sky/ceiling (top) and floor/pavement (bottom) bands via per-row Laplacian variance."""
    h, w = bgr.shape[:2]
    scale = min(1.0, 256.0 / max(h, w))
    small = cv2.resize(bgr, (max(16, int(w * scale)), max(16, int(h * scale))))
    gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
    lap = np.abs(cv2.Laplacian(gray, cv2.CV_32F))
    row_energy = np.mean(lap, axis=1)
    overall = float(np.percentile(row_energy, 75)) + 1e-5
    flat_thresh = max(1.5, overall * 0.20)
    sh = len(row_energy)

    top_rows = 0
    while top_rows < int(sh * 0.45) and row_energy[top_rows] < flat_thresh:
        top_rows += 1

    bot_rows = 0
    while bot_rows < int(sh * 0.45) and row_energy[sh - 1 - bot_rows] < flat_thresh:
        bot_rows += 1

    return DeadSpaceBands(
        top=round(top_rows / float(sh), 4),
        bottom=round(bot_rows / float(sh), 4),
    )


def summarize_saliency_map(sal: np.ndarray) -> SaliencyInfo:
    """Extract 75% mass bounding box, mass-weighted centroid, and peak concentration confidence."""
    sal = np.clip(sal.astype(np.float32), 0.0, 1.0)
    h, w = sal.shape[:2]
    total = float(np.sum(sal))
    if total <= 1e-5:
        return SaliencyInfo(box_75=None, centroid=(0.5, 0.5), confidence=0.0)

    ys, xs = np.mgrid[0:h, 0:w]
    cx = float(np.sum(sal * xs) / total) / max(1.0, float(w - 1))
    cy = float(np.sum(sal * ys) / total) / max(1.0, float(h - 1))

    # Find threshold capturing top 75% of saliency mass
    flat = np.sort(sal.ravel())[::-1]
    csum = np.cumsum(flat)
    idx75 = int(np.searchsorted(csum, 0.75 * total))
    thresh = float(flat[min(idx75, len(flat) - 1)])
    mask = sal >= max(thresh, 0.15 * float(np.max(sal)))

    my, mx = np.where(mask)
    if len(mx) == 0:
        return SaliencyInfo(box_75=None, centroid=(round(cx, 4), round(cy, 4)), confidence=0.1)

    x1 = float(np.min(mx)) / w
    y1 = float(np.min(my)) / h
    x2 = float(np.max(mx) + 1) / w
    y2 = float(np.max(my) + 1) / h
    box = BBox(
        x=round(x1, 5),
        y=round(y1, 5),
        w=round(max(1e-4, x2 - x1), 5),
        h=round(max(1e-4, y2 - y1), 5),
    )
    # Confidence: higher when saliency is concentrated rather than uniform
    area_ratio = box.area
    peak_ratio = float(np.percentile(sal, 98) - np.median(sal))
    conf = float(np.clip(peak_ratio * (1.25 - 0.75 * area_ratio), 0.0, 1.0))
    return SaliencyInfo(
        box_75=box, centroid=(round(cx, 4), round(cy, 4)), confidence=round(conf, 4)
    )


def _check_birefnet() -> tuple[bool, str]:
    ok, msg = OnnxRuntimeProvider.is_available()
    if not ok:
        return False, msg
    mm = ModelManager()
    local = mm.get_local_path("birefnet_lite")
    if local and local.exists() and local.suffix.lower() == ".onnx":
        return True, f"BiRefNet ONNX ready ({local.name})"
    return False, "BiRefNet ONNX weights not downloaded locally (using fallback)"


@registry.register(
    slot="saliency_detector",
    name="birefnet_lite",
    version="1.0.0",
    licence="MIT",
    requires_gpu=False,
    description="BiRefNet-lite salient subject segmentation via ONNX Runtime.",
    availability_check=_check_birefnet,
    tags=("neural", "saliency", "onnx"),
)
class BiRefNetLiteSaliencyDetector:
    def __init__(self, input_size: int = 1024, device: str = "auto") -> None:
        path = ModelManager().get_local_path("birefnet_lite")
        if path is None or not path.exists():
            raise RuntimeError("BiRefNet-lite ONNX weights not found")
        self._path = path
        self.session = OnnxRuntimeProvider.create_session(path, device=device)
        inp = self.session.get_inputs()[0]
        self.input_name = inp.name
        # The published ONNX export has a fixed 1024x1024 input; any other size is rejected.
        fixed = inp.shape[-1] if isinstance(inp.shape[-1], int) else None
        if fixed and int(input_size) != fixed:
            log.info(
                "BiRefNet ONNX input is fixed at %d px; ignoring input_size=%s", fixed, input_size
            )
        self.input_size = int(fixed or input_size)
        self._run_opts = self._run_options_for(self.session)

    @staticmethod
    def _run_options_for(session: object) -> object | None:
        if OnnxRuntimeProvider.uses_gpu(session):
            return OnnxRuntimeProvider.release_gpu_memory_run_options()
        return None

    def _run(self, inp: np.ndarray) -> np.ndarray:
        try:
            return self.session.run(None, {self.input_name: inp}, self._run_opts)[0]
        except Exception as exc:
            if not OnnxRuntimeProvider.uses_gpu(self.session):
                raise
            # e.g. out of GPU memory on a small card or with other GPU apps open: finish the
            # remaining photos on the CPU (same model, same result, just slower).
            log.warning("BiRefNet failed on the GPU (%s); continuing on the CPU", exc)
            self.session = OnnxRuntimeProvider.create_session(self._path, device="cpu")
            self._run_opts = None
            return self.session.run(None, {self.input_name: inp})[0]

    def detect(self, bgr: np.ndarray) -> SaliencyResult:
        rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
        resized = cv2.resize(rgb, (self.input_size, self.input_size)).astype(np.float32) / 255.0
        mean = np.array([0.485, 0.456, 0.406], dtype=np.float32)
        std = np.array([0.229, 0.224, 0.225], dtype=np.float32)
        inp = ((resized - mean) / std).transpose(2, 0, 1)[None, ...]
        out = self._run(inp)
        sal = np.squeeze(out)
        sal = 1.0 / (1.0 + np.exp(-np.clip(sal, -20.0, 20.0)))
        sal_small = cv2.resize(sal.astype(np.float32), (128, 128))
        return SaliencyResult(
            info=summarize_saliency_map(sal_small),
            dead_space=compute_dead_space_bands(bgr),
            saliency_map=sal_small,
        )


@registry.register(
    slot="saliency_detector",
    name="opencv_spectral_residual",
    version="1.0.0",
    licence="MIT",
    requires_gpu=False,
    description="Fast spectral-residual + color-contrast saliency (Lite CPU fallback).",
    tags=("saliency", "cpu", "lite"),
)
class SpectralResidualSaliencyDetector:
    """Hou & Zhang (2007) Spectral Residual + Lab color contrast + gentle center bias."""

    def detect(self, bgr: np.ndarray) -> SaliencyResult:
        small = cv2.resize(bgr, (128, 128), interpolation=cv2.INTER_AREA)
        gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY).astype(np.float32)

        # Spectral residual in frequency domain
        fft = np.fft.fft2(gray)
        log_amp = np.log(np.abs(fft) + 1e-6)
        phase = np.angle(fft)
        avg_log_amp = cv2.blur(log_amp.astype(np.float32), (3, 3))
        spectral_residual = log_amp - avg_log_amp
        sr_map = np.abs(np.fft.ifft2(np.exp(spectral_residual + 1j * phase))) ** 2
        sr_map = cv2.GaussianBlur(sr_map.astype(np.float32), (9, 9), 2.5)
        sr_map = (sr_map - sr_map.min()) / (sr_map.max() - sr_map.min() + 1e-6)

        # Lab color-contrast map against border average
        lab = cv2.cvtColor(small, cv2.COLOR_BGR2LAB).astype(np.float32)
        border = np.concatenate([lab[0, :], lab[-1, :], lab[:, 0], lab[:, -1]], axis=0)
        bg_color = np.median(border, axis=0)
        color_dist = np.linalg.norm(lab - bg_color[None, None, :], axis=2)
        color_dist = cv2.GaussianBlur(color_dist.astype(np.float32), (9, 9), 2.5)
        color_dist = (color_dist - color_dist.min()) / (color_dist.max() - color_dist.min() + 1e-6)

        # Combine spectral residual + color contrast
        sal = np.clip(0.55 * sr_map + 0.45 * color_dist, 0.0, 1.0)
        sal = (sal - sal.min()) / (sal.max() - sal.min() + 1e-6)

        return SaliencyResult(
            info=summarize_saliency_map(sal),
            dead_space=compute_dead_space_bands(bgr),
            saliency_map=sal,
        )
