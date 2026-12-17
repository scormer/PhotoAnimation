"""Canonical ProjectDocument schema (beatframe.project/1.0)."""

from __future__ import annotations

from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field

from beatframe.schema.music import MusicMap
from beatframe.schema.planning import FitReport, Timeline


class PaceMode(StrEnum):
    AUTO = "auto"
    RELAXED = "relaxed"
    BALANCED = "balanced"
    ENERGETIC = "energetic"


class MovementStyle(StrEnum):
    SUBTLE = "subtle"
    NORMAL = "normal"
    DRAMATIC = "dramatic"


class TransitionStyle(StrEnum):
    SMOOTH = "smooth"
    PUNCHY = "punchy"
    MIXED = "mixed"
    CUTS_ONLY = "cuts_only"


class LicenceProfile(StrEnum):
    PERMISSIVE = "permissive"
    PERSONAL = "personal"


# Output format presets (aspect -> frame size). Mirrored in ui/src/outputFormats.ts.
OUTPUT_FORMATS: dict[str, tuple[int, int]] = {
    "16:9": (1920, 1080),  # landscape (TV, YouTube)
    "9:16": (1080, 1920),  # vertical (Reels, TikTok, Shorts)
    "1:1": (1080, 1080),  # square
    "4:5": (1080, 1350),  # portrait feed post
}


class OutputSpec(BaseModel):
    aspect: str = "16:9"
    width: int = Field(1920, gt=0)
    height: int = Field(1080, gt=0)
    fps: tuple[int, int] = (60, 1)
    colorspace: str = "bt709"

    @classmethod
    def for_aspect(cls, aspect: str, *, fps: tuple[int, int] = (60, 1)) -> OutputSpec:
        """Build the preset frame size for an aspect such as '9:16'."""
        if aspect not in OUTPUT_FORMATS:
            raise ValueError(
                f"Unknown output format {aspect!r}; choose one of {', '.join(OUTPUT_FORMATS)}"
            )
        w, h = OUTPUT_FORMATS[aspect]
        return cls(aspect=aspect, width=w, height=h, fps=fps)

    @property
    def fps_float(self) -> float:
        return self.fps[0] / self.fps[1]

    @property
    def aspect_ratio(self) -> float:
        return self.width / self.height


class StyleConfig(BaseModel):
    pace: PaceMode = PaceMode.AUTO
    movement: MovementStyle = MovementStyle.NORMAL
    transitions: TransitionStyle = TransitionStyle.MIXED
    seed: int = 42
    licence_profile: LicenceProfile = LicenceProfile.PERMISSIVE
    sync_offset_ms: float = Field(0.0, ge=-150.0, le=150.0)


class AudioRange(BaseModel):
    in_s: float = Field(0.0, ge=0.0, alias="in")
    out_s: float = Field(..., gt=0.0, alias="out")

    model_config = {"populate_by_name": True}


class MusicTrackRef(BaseModel):
    asset: str = "a1"
    wav: str
    src: str
    sha256: str = ""
    range: AudioRange
    fade_out_s: float = Field(2.5, ge=0.0)
    gain_db: float = 0.0


class ExifInfo(BaseModel):
    datetime: str | None = None
    orientation: int = 1
    gps: tuple[float, float] | None = None


class PhotoAsset(BaseModel):
    id: str
    path: str
    filename: str
    sha256: str
    w: int = Field(..., gt=0)
    h: int = Field(..., gt=0)
    exif: ExifInfo = Field(default_factory=ExifInfo)
    proxy_path: str | None = None
    analysis_path: str | None = None
    excluded: bool = False
    is_hero: bool = False


class ProjectDocument(BaseModel):
    schema_id: str = Field("beatframe.project/1.0", alias="schema")
    project_id: str = "default"
    name: str = "Untitled BeatFrame Project"
    output: OutputSpec = Field(default_factory=OutputSpec)
    style: StyleConfig = Field(default_factory=StyleConfig)
    pipeline_config: dict[str, Any] = Field(
        default_factory=dict,
        description="Resolved modular PipelineConfig snapshot used to build this project",
    )
    music: list[MusicTrackRef] = Field(default_factory=list)
    assets: dict[str, PhotoAsset] = Field(default_factory=dict)
    asset_order: list[str] = Field(default_factory=list)
    music_map: MusicMap | None = None
    fit_report: FitReport | None = None
    timeline: Timeline = Field(default_factory=Timeline)

    model_config = {"populate_by_name": True}
