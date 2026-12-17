"""Object detector, VLM grounder (vendor-agnostic seam), and quality scorer plugins."""

from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np

from beatframe.core.registry import registry
from beatframe.providers.vlm_http_base import HttpVlmProvider
from beatframe.schema.vision import FaceDetection, ObjectDetection, QualityMetrics, SaliencyInfo


@registry.register(
    slot="object_detector",
    name="null",
    version="1.0.0",
    licence="MIT",
    description="No-op object detector (MVP default; swap to RF-DETR in P1).",
)
class NullObjectDetector:
    def detect(self, bgr: np.ndarray) -> list[ObjectDetection]:
        return []


@registry.register(
    slot="vlm_grounder",
    name="null",
    version="1.0.0",
    licence="MIT",
    description="No-op VLM grounder (offline MVP default).",
)
class NullVlmGrounder:
    def ground(
        self,
        image_path: Path,
        current_faces: list[FaceDetection],
        saliency: SaliencyInfo,
    ) -> tuple[list[ObjectDetection], str | None]:
        return [], None


@registry.register(
    slot="vlm_grounder",
    name="http_vlm",
    version="1.0.0",
    licence="MIT",
    description="Vendor-agnostic OpenAI-compatible VLM grounder (Qwen3-VL/Ollama/Gemini/OpenAI).",
    tags=("vlm", "configurable-vendor"),
)
class ConfigurableHttpVlmGrounder:
    """Runs VLM grounding on demand for hard images (no faces + low saliency confidence)."""

    def __init__(
        self,
        base_url: str = "http://127.0.0.1:11434/v1",
        model: str = "qwen3-vl:4b",
        api_key_env: str = "BEATFRAME_VLM_API_KEY",
        only_hard_cases: bool = True,
        saliency_conf_threshold: float = 0.35,
    ) -> None:
        self.client = HttpVlmProvider(base_url=base_url, model=model, api_key_env=api_key_env)
        self.only_hard_cases = bool(only_hard_cases)
        self.saliency_conf_threshold = float(saliency_conf_threshold)

    def ground(
        self,
        image_path: Path,
        current_faces: list[FaceDetection],
        saliency: SaliencyInfo,
    ) -> tuple[list[ObjectDetection], str | None]:
        if self.only_hard_cases and (
            current_faces or saliency.confidence >= self.saliency_conf_threshold
        ):
            return [], None
        res = self.client.ground_main_subject(image_path)
        objs: list[ObjectDetection] = []
        if res.box is not None:
            objs.append(
                ObjectDetection(id="vlm0", label="main_subject", box=res.box, score=res.confidence)
            )
        return objs, res.caption


@registry.register(
    slot="quality_scorer",
    name="cv_quality_v1",
    version="1.0.0",
    licence="MIT",
    description="Laplacian sharpness + exposure balance + 64-bit dHash perceptual hash.",
    tags=("quality", "dedupe"),
)
class CvQualityScorer:
    def score(self, bgr: np.ndarray) -> QualityMetrics:
        h, w = bgr.shape[:2]
        scale = min(1.0, 512.0 / max(h, w))
        small = cv2.resize(bgr, (max(16, int(w * scale)), max(16, int(h * scale))))
        gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)

        # Sharpness via Laplacian variance mapped smoothly into [0, 1]
        lap_var = float(cv2.Laplacian(gray, cv2.CV_64F).var())
        blur_score = float(np.clip(np.log1p(lap_var) / np.log1p(800.0), 0.0, 1.0))

        # Exposure balance: penalize crushed shadows (<15) or blown highlights (>240) & extreme mean
        mean_luma = float(np.mean(gray)) / 255.0
        clipped_frac = float(np.mean((gray < 12) | (gray > 243)))
        mean_pen = 1.0 - min(1.0, abs(mean_luma - 0.5) * 2.0)
        exposure_score = float(np.clip(0.65 * mean_pen + 0.35 * (1.0 - clipped_frac), 0.0, 1.0))

        overall = float(np.clip(0.60 * blur_score + 0.40 * exposure_score, 0.0, 1.0))

        # 64-bit difference hash (dHash) for fast near-duplicate detection
        tiny = cv2.resize(gray, (9, 8), interpolation=cv2.INTER_AREA)
        bits = (tiny[:, 1:] > tiny[:, :-1]).ravel()
        hval = 0
        for b in bits:
            hval = (hval << 1) | int(b)
        phash = f"{hval:016x}"

        return QualityMetrics(
            blur_score=round(blur_score, 4),
            exposure_score=round(exposure_score, 4),
            overall=round(overall, 4),
            perceptual_hash=phash,
        )
