"""Typed Protocol interfaces for every swappable vision analysis slot."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

import numpy as np

from beatframe.schema.vision import (
    DeadSpaceBands,
    FaceDetection,
    ObjectDetection,
    QualityMetrics,
    SaliencyInfo,
)


@dataclass
class SaliencyResult:
    info: SaliencyInfo
    dead_space: DeadSpaceBands
    saliency_map: np.ndarray | None = None  # float32 [0, 1] small map for importance blending


class FaceDetector(Protocol):
    def detect(self, bgr: np.ndarray) -> list[FaceDetection]: ...


class SaliencyDetector(Protocol):
    def detect(self, bgr: np.ndarray) -> SaliencyResult: ...


class ObjectDetector(Protocol):
    def detect(self, bgr: np.ndarray) -> list[ObjectDetection]: ...


class VlmGrounder(Protocol):
    def ground(
        self, image_path: Path, current_faces: list[FaceDetection], saliency: SaliencyInfo
    ) -> tuple[list[ObjectDetection], str | None]: ...


class QualityScorer(Protocol):
    def score(self, bgr: np.ndarray) -> QualityMetrics: ...
