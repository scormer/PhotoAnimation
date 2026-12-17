"""Vision and image analysis schemas."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class BBox(BaseModel):
    """Normalized bounding box [0, 1] in image space (top-left origin)."""

    x: float = Field(..., ge=0.0, le=1.0)
    y: float = Field(..., ge=0.0, le=1.0)
    w: float = Field(..., gt=0.0, le=1.0)
    h: float = Field(..., gt=0.0, le=1.0)

    @property
    def x2(self) -> float:
        return min(1.0, self.x + self.w)

    @property
    def y2(self) -> float:
        return min(1.0, self.y + self.h)

    @property
    def cx(self) -> float:
        return self.x + self.w * 0.5

    @property
    def cy(self) -> float:
        return self.y + self.h * 0.5

    @property
    def area(self) -> float:
        return self.w * self.h


class FaceDetection(BaseModel):
    id: str
    box: BBox
    padded_box: BBox = Field(..., description="Head-and-shoulders safety box P_j")
    landmarks: list[tuple[float, float]] = Field(
        default_factory=list,
        description="5 landmarks (left_eye, right_eye, nose, left_mouth, right_mouth) normalized",
    )
    eye_y: float = Field(..., ge=0.0, le=1.0)
    score: float = Field(..., ge=0.0, le=1.0)
    yaw: float = Field(
        0.0, ge=-1.0, le=1.0, description="Estimated horizontal gaze (-1 left, +1 right)"
    )


class ObjectDetection(BaseModel):
    id: str
    label: str
    box: BBox
    score: float = Field(..., ge=0.0, le=1.0)


class SaliencyInfo(BaseModel):
    box_75: BBox | None = Field(None, description="Smallest box containing 75% of saliency mass")
    centroid: tuple[float, float] = (0.5, 0.5)
    confidence: float = Field(0.0, ge=0.0, le=1.0)
    mask_path: str | None = None


class DeadSpaceBands(BaseModel):
    top: float = Field(
        0.0, ge=0.0, le=1.0, description="Fraction of top height detected as flat band"
    )
    bottom: float = Field(
        0.0, ge=0.0, le=1.0, description="Fraction of bottom height detected as flat band"
    )


class SubjectCluster(BaseModel):
    id: str
    box: BBox
    importance: float = Field(..., ge=0.0)
    members: list[str] = Field(default_factory=list)
    has_face: bool = False


class QualityMetrics(BaseModel):
    blur_score: float = Field(1.0, ge=0.0, le=1.0, description="Normalized sharpness (1 = sharp)")
    exposure_score: float = Field(1.0, ge=0.0, le=1.0, description="Exposure balance (1 = good)")
    overall: float = Field(1.0, ge=0.0, le=1.0)
    perceptual_hash: str = ""
    is_near_duplicate_of: str | None = None


class ImageAnalysis(BaseModel):
    schema_version: str = "beatframe.image_analysis/1.0"
    asset_sha256: str
    width: int = Field(..., gt=0)
    height: int = Field(..., gt=0)
    faces: list[FaceDetection] = Field(default_factory=list)
    objects: list[ObjectDetection] = Field(default_factory=list)
    saliency: SaliencyInfo = Field(default_factory=SaliencyInfo)
    dead_space: DeadSpaceBands = Field(default_factory=DeadSpaceBands)
    subjects: list[SubjectCluster] = Field(default_factory=list)
    quality: QualityMetrics = Field(default_factory=QualityMetrics)
    caption: str | None = None
    weight_hint: float = Field(1.0, ge=0.5, le=2.0)
    archetype: str = "landscape"
    provider_trace: dict[str, Any] = Field(default_factory=dict)
