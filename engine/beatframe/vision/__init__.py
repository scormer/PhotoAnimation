"""Vision analysis package: protocols + swappable face, saliency, object, VLM, and quality plugins."""

from beatframe.vision import extras, faces, saliency  # noqa: F401
from beatframe.vision.analyzer import ImageAnalyzer
from beatframe.vision.protocols import (
    FaceDetector,
    ObjectDetector,
    QualityScorer,
    SaliencyDetector,
    SaliencyResult,
    VlmGrounder,
)

__all__ = [
    "FaceDetector",
    "ImageAnalyzer",
    "ObjectDetector",
    "QualityScorer",
    "SaliencyDetector",
    "SaliencyResult",
    "VlmGrounder",
]
