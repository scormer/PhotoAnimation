"""Declarative PipelineConfig with YAML profiles and dot-path runtime overrides."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, Field

from beatframe.schema.project import LicenceProfile

REPO_ROOT = Path(__file__).resolve().parents[3]
PROFILES_DIR = REPO_ROOT / "configs" / "profiles"


class ProviderEntry(BaseModel):
    provider: str
    model_config = {"extra": "allow"}

    def params(self) -> dict[str, Any]:
        data = self.model_dump()
        data.pop("provider", None)
        return data


class SlotConfig(BaseModel):
    """Configures a single modular slot via either a single provider or an ordered fallback chain."""

    provider: str | None = None
    chain: list[ProviderEntry] = Field(default_factory=list)
    model_config = {"extra": "allow"}

    def resolved_chain(self) -> list[ProviderEntry]:
        if self.chain:
            return self.chain
        if self.provider:
            extra = self.model_dump(exclude={"provider", "chain"})
            return [ProviderEntry(provider=self.provider, **extra)]
        return []


class MusicPipelineConfig(BaseModel):
    decoder: SlotConfig = Field(
        default_factory=lambda: SlotConfig(
            provider="ffmpeg_canonical_wav",
            sample_rate=48000,
            channels=2,
            auto_trim_lufs=-45.0,
            pre_roll_s=0.15,
        )
    )
    beat_tracker: SlotConfig = Field(
        default_factory=lambda: SlotConfig(
            chain=[
                ProviderEntry(provider="beat_this", checkpoint="final0"),
                ProviderEntry(provider="beat_this", checkpoint="small0"),
                ProviderEntry(provider="librosa_plp"),
            ]
        )
    )
    section_segmenter: SlotConfig = Field(
        default_factory=lambda: SlotConfig(
            provider="repetition_chorus", min_section_s=8.0, n_clusters=4
        )
    )
    intensity_model: SlotConfig = Field(
        default_factory=lambda: SlotConfig(
            provider="two_level_lra", lambda_global=0.50, lra_floor=3.0, lra_span=6.0
        )
    )
    clarity_gate: SlotConfig = Field(
        default_factory=lambda: SlotConfig(
            provider="peak_ibi_stability", flow_threshold=0.35, ambient_onset_floor=0.15
        )
    )


class VisionPipelineConfig(BaseModel):
    face_detector: SlotConfig = Field(
        default_factory=lambda: SlotConfig(
            chain=[
                ProviderEntry(provider="opencv_yunet", min_conf=0.65, bg_face_area_ratio=0.012),
                ProviderEntry(provider="opencv_haar_fallback"),
            ]
        )
    )
    saliency_detector: SlotConfig = Field(
        default_factory=lambda: SlotConfig(
            chain=[
                ProviderEntry(provider="birefnet_lite", input_size=1024),
                ProviderEntry(provider="opencv_spectral_residual"),
            ]
        )
    )
    object_detector: SlotConfig = Field(default_factory=lambda: SlotConfig(provider="null"))
    vlm_grounder: SlotConfig = Field(default_factory=lambda: SlotConfig(provider="null"))
    quality_scorer: SlotConfig = Field(default_factory=lambda: SlotConfig(provider="cv_quality_v1"))


class PlannerPipelineConfig(BaseModel):
    fit_advisor: SlotConfig = Field(
        default_factory=lambda: SlotConfig(provider="integral_dstar", d_min_s=0.5, d_max_s=10.0)
    )
    cut_planner: SlotConfig = Field(
        default_factory=lambda: SlotConfig(
            provider="dp_beat_hierarchy",
            alpha_duration=1.0,
            beta_beat_strength=0.6,
            gamma_section_crossing=2.0,
            rhythm_smoothing="section_dstar",
        )
    )
    framing_planner: SlotConfig = Field(
        default_factory=lambda: SlotConfig(
            provider="archetype_rule_v1",
            max_zoom_normal=1.5,
            max_zoom_dramatic=1.65,
            upscale_tolerance=1.15,
            allow_soft_zoom=False,
        )
    )
    transition_planner: SlotConfig = Field(
        default_factory=lambda: SlotConfig(provider="loudness_adaptive")
    )


class OutputPipelineConfig(BaseModel):
    renderer: SlotConfig = Field(
        default_factory=lambda: SlotConfig(
            provider="moderngl_glsl", supersample=2, motion_extend_into_handles="clamp"
        )
    )
    encoder: SlotConfig = Field(
        default_factory=lambda: SlotConfig(
            chain=[
                ProviderEntry(provider="ffmpeg_nvenc", codec="h264_nvenc", cq=19, preset="p5"),
                ProviderEntry(provider="ffmpeg_x264", codec="libx264", crf=18, preset="medium"),
            ]
        )
    )
    nle_exporter: SlotConfig = Field(
        default_factory=lambda: SlotConfig(provider="fcpxml_a1_pan_rect")
    )


class PipelineConfig(BaseModel):
    profile: str = "full_gpu"
    licence_profile: LicenceProfile = LicenceProfile.PERMISSIVE
    device: str = "auto"  # auto | cuda | cpu
    music: MusicPipelineConfig = Field(default_factory=MusicPipelineConfig)
    vision: VisionPipelineConfig = Field(default_factory=VisionPipelineConfig)
    planner: PlannerPipelineConfig = Field(default_factory=PlannerPipelineConfig)
    output: OutputPipelineConfig = Field(default_factory=OutputPipelineConfig)

    def slot_config(self, group: str, slot: str) -> SlotConfig:
        grp = getattr(self, group)
        return getattr(grp, slot)

    def canonical_hash(self) -> str:
        payload = json.dumps(self.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


def _coerce_value(raw: str) -> Any:
    lowered = raw.lower()
    if lowered == "true":
        return True
    if lowered == "false":
        return False
    if lowered in ("none", "null"):
        return "null"
    try:
        return int(raw)
    except ValueError:
        pass
    try:
        return float(raw)
    except ValueError:
        pass
    return raw


def apply_overrides(data: dict[str, Any], overrides: list[str] | dict[str, Any]) -> dict[str, Any]:
    """Apply dot-path overrides like 'planner.cut_planner.provider=greedy_beat_snap'."""
    items: list[tuple[str, Any]]
    if isinstance(overrides, dict):
        items = list(overrides.items())
    else:
        items = []
        for entry in overrides:
            if "=" not in entry:
                raise ValueError(f"Invalid override '{entry}'; expected key=value")
            k, v = entry.split("=", 1)
            items.append((k.strip(), _coerce_value(v.strip())))

    for key_path, value in items:
        parts = key_path.split(".")
        cursor = data
        for part in parts[:-1]:
            if part not in cursor or not isinstance(cursor[part], dict):
                cursor[part] = {}
            cursor = cursor[part]
        leaf = parts[-1]
        # If overriding provider on a slot, reset chain and previous provider-specific keys
        if leaf == "provider" and cursor.get("provider") != value:
            cursor.clear()
        cursor[leaf] = value
    return data


#: Virtual profile: resolves to full_gpu or lite_cpu from the detected hardware (core/hardware.py).
AUTO_PROFILE = "auto"


def list_profiles() -> list[str]:
    if not PROFILES_DIR.exists():
        return [AUTO_PROFILE, "full_gpu", "lite_cpu", "fast_dev"]
    return [AUTO_PROFILE, *sorted(p.stem for p in PROFILES_DIR.glob("*.yaml"))]


def resolve_profile_name(profile: str | Path) -> str | Path:
    if str(profile) == AUTO_PROFILE:
        from beatframe.core.hardware import recommended_profile

        return recommended_profile()[0]
    return profile


def load_pipeline_config(
    profile: str | Path = AUTO_PROFILE,
    overrides: list[str] | dict[str, Any] | None = None,
) -> PipelineConfig:
    """Load a named profile from configs/profiles/ or a custom YAML/JSON file with overrides.

    ``auto`` picks full_gpu when the AI models can run on a GPU, lite_cpu otherwise.
    """
    profile = resolve_profile_name(profile)
    path = Path(profile)
    if not path.exists():
        candidate = PROFILES_DIR / f"{profile}.yaml"
        if candidate.exists():
            path = candidate
        else:
            if profile in ("full_gpu", "lite_cpu", "fast_dev"):
                data = PipelineConfig(profile=str(profile)).model_dump(mode="json")
                if overrides:
                    apply_overrides(data, overrides)
                return PipelineConfig.model_validate(data)
            raise FileNotFoundError(f"Pipeline profile not found: {profile}")

    raw_text = path.read_text(encoding="utf-8")
    data = yaml.safe_load(raw_text) or {}
    if overrides:
        apply_overrides(data, overrides)
    return PipelineConfig.model_validate(data)
