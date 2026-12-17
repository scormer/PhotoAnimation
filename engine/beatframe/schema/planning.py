"""Planning, timeline, motion, transition, and Fit Advisor schemas."""

from __future__ import annotations

from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field, model_validator


class FitState(StrEnum):
    TOO_FEW = "too_few"
    GOOD = "good"
    TOO_MANY = "too_many"


class FitFix(BaseModel):
    id: str
    action: str = Field(..., description="trim_song | change_pace | drop_weakest | keep_all")
    label: str
    description: str
    params: dict[str, Any] = Field(default_factory=dict)


class FitReport(BaseModel):
    photo_count: int = Field(..., ge=0)
    music_duration_s: float = Field(..., gt=0.0)
    selected_pace: str
    ideal_counts: dict[str, int] = Field(default_factory=dict)
    comfort_range: tuple[int, int]
    feasible_range: tuple[int, int]
    state: FitState
    avg_seconds_per_photo: float = Field(..., ge=0.0)
    message: str
    fixes: list[FitFix] = Field(default_factory=list)
    provider_id: str = "integral_dstar"


class EaseType(StrEnum):
    LINEAR = "linear"
    EASE_IN = "ease_in"
    EASE_OUT = "ease_out"
    EASE_IN_OUT = "ease_in_out"


class ExportClass(StrEnum):
    COMPATIBLE = "compatible"
    BAKE_ONLY = "bake_only"


class MotionSource(StrEnum):
    AI_AUTO = "ai_auto"
    USER = "user"


class NormalizedRect(BaseModel):
    """Aspect-locked crop rectangle in normalized image coordinates [0, 1]."""

    x: float = Field(..., ge=-1e-5, le=1.0 + 1e-5)
    y: float = Field(..., ge=-1e-5, le=1.0 + 1e-5)
    w: float = Field(..., gt=0.0, le=1.0 + 1e-5)
    h: float = Field(..., gt=0.0, le=1.0 + 1e-5)

    @model_validator(mode="after")
    def _clamp_eps(self) -> NormalizedRect:
        self.x = max(0.0, min(1.0, self.x))
        self.y = max(0.0, min(1.0, self.y))
        self.w = max(1e-4, min(1.0 - self.x, self.w))
        self.h = max(1e-4, min(1.0 - self.y, self.h))
        return self

    def as_list(self) -> list[float]:
        return [round(self.x, 6), round(self.y, 6), round(self.w, 6), round(self.h, 6)]

    @classmethod
    def from_list(cls, vals: list[float] | tuple[float, float, float, float]) -> NormalizedRect:
        return cls(x=float(vals[0]), y=float(vals[1]), w=float(vals[2]), h=float(vals[3]))

    @property
    def cx(self) -> float:
        return self.x + self.w * 0.5

    @property
    def cy(self) -> float:
        return self.y + self.h * 0.5

    @property
    def x2(self) -> float:
        return self.x + self.w

    @property
    def y2(self) -> float:
        return self.y + self.h


class MotionWhy(BaseModel):
    pattern: str
    subjects: list[str] = Field(default_factory=list)
    score: float = 0.0
    explanation: str = ""


class MotionCandidate(BaseModel):
    start: list[float] = Field(..., min_length=4, max_length=4)
    end: list[float] = Field(..., min_length=4, max_length=4)
    ease: EaseType = EaseType.LINEAR
    why: MotionWhy


class MotionPlan(BaseModel):
    start: list[float] = Field(..., min_length=4, max_length=4)
    end: list[float] = Field(..., min_length=4, max_length=4)
    ease: EaseType = EaseType.LINEAR
    export_class: ExportClass = ExportClass.COMPATIBLE
    source: MotionSource = MotionSource.AI_AUTO
    locked: bool = False
    why: MotionWhy = Field(default_factory=lambda: MotionWhy(pattern="static"))
    candidates: list[MotionCandidate] = Field(default_factory=list)
    active_candidate_idx: int = 0
    soft_zoom_warning: bool = False


class TransitionType(StrEnum):
    CUT = "cut"
    DISSOLVE = "dissolve"
    DIP_BLACK = "dip_black"
    DIP_WHITE = "dip_white"
    FLASH = "flash"
    WIPE_LEFT = "wipe_left"
    WIPE_RIGHT = "wipe_right"
    PUSH_LEFT = "push_left"
    PUSH_RIGHT = "push_right"
    ZOOM_THROUGH = "zoom_through"
    IRIS = "iris"


# Transitions an editable FCPXML can express natively; others are baked or downgraded.
NLE_COMPATIBLE_TRANSITIONS = frozenset({"cut", "dissolve", "dip_black", "dip_white"})


class TransitionAnchor(StrEnum):
    CENTER = "center"
    END_ON_BEAT = "end_on_beat"
    START_ON_BEAT = "start_on_beat"
    PEAK_VELOCITY = "peak_velocity"


class TransitionPlan(BaseModel):
    type: TransitionType = TransitionType.CUT
    frames: int = Field(0, ge=0)
    anchor: TransitionAnchor = TransitionAnchor.CENTER
    export_class: ExportClass = ExportClass.COMPATIBLE
    locked: bool = False


class CutAnchor(BaseModel):
    beat_index: int = 0
    level: str = "beat"  # section | phrase | downbeat | beat | offbeat | flow | boundary
    beat_time_s: float = 0.0
    strength: float = 0.5


class Shot(BaseModel):
    id: str
    asset: str
    in_frame: int = Field(..., ge=0)
    out_frame: int = Field(..., gt=0)
    anchor: CutAnchor = Field(default_factory=CutAnchor)
    section_label: str = ""
    intensity: float = Field(0.5, ge=0.0, le=1.0)
    archetype: str = "landscape"
    motion: MotionPlan
    transition_in: TransitionPlan = Field(default_factory=TransitionPlan)
    cut_locked: bool = False
    fx: list[dict[str, Any]] = Field(default_factory=list)

    @property
    def duration_frames(self) -> int:
        return self.out_frame - self.in_frame


class Timeline(BaseModel):
    shots: list[Shot] = Field(default_factory=list)
    total_frames: int = 0
    planner_trace: dict[str, Any] = Field(default_factory=dict)
