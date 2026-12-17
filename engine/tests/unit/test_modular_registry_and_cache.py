"""Tests for modular StageRegistry, fallback chains, licence gating, YAML config overrides, and ContentCache."""

from __future__ import annotations

from pathlib import Path

from beatframe.core.cache import ContentCache
from beatframe.core.config import SlotConfig, load_pipeline_config
from beatframe.core.registry import StageRegistry
from beatframe.schema.project import LicenceProfile


def test_profiles_and_dot_overrides() -> None:
    cfg = load_pipeline_config(
        "full_gpu",
        overrides=[
            "planner.cut_planner.provider=greedy_beat_snap",
            "music.intensity_model.provider=rms_normalized",
            "music.beat_tracker.provider=librosa_plp",
        ],
    )
    assert cfg.planner.cut_planner.provider == "greedy_beat_snap"
    assert cfg.music.intensity_model.provider == "rms_normalized"
    # Overriding provider cleanly replaces chain
    assert cfg.music.beat_tracker.provider == "librosa_plp"
    assert cfg.music.beat_tracker.chain == []


def test_registry_fallback_and_licence_gate() -> None:
    reg = StageRegistry()

    @reg.register(slot="demo_ai", name="nc_model", licence="CC-BY-NC-SA")
    class NcModel:
        pass

    @reg.register(
        slot="demo_ai",
        name="missing_vendor",
        licence="MIT",
        availability_check=lambda: (False, "SDK not installed"),
    )
    class MissingVendor:
        pass

    @reg.register(slot="demo_ai", name="open_fallback", licence="MIT")
    class OpenFallback:
        def __init__(self, alpha: float = 1.0) -> None:
            self.alpha = alpha

    slot_cfg = SlotConfig(
        chain=[
            {"provider": "nc_model"},
            {"provider": "missing_vendor"},
            {"provider": "open_fallback", "alpha": 2.5},
        ]
    )

    # Under permissive profile, NC model is blocked, missing vendor skipped -> open_fallback selected
    resolved = reg.resolve("demo_ai", slot_cfg, licence_profile=LicenceProfile.PERMISSIVE)
    assert resolved.spec.name == "open_fallback"
    assert resolved.instance.alpha == 2.5
    assert len(resolved.fallback_reasons) == 2
    assert "blocked" in resolved.fallback_reasons[0]

    # Under personal profile, NC model is permitted
    resolved_personal = reg.resolve("demo_ai", slot_cfg, licence_profile=LicenceProfile.PERSONAL)
    assert resolved_personal.spec.name == "nc_model"


def test_content_cache_invalidates_only_changed_provider(tmp_path: Path) -> None:
    cache = ContentCache(root=tmp_path / "cache")
    cache.put_json(
        asset_hash="abc123",
        stage="music_map",
        provider_id="beat_this",
        provider_version="1.0.0",
        config_hash="cfgA",
        data={"tempo": 120},
    )
    assert cache.get_json(
        asset_hash="abc123",
        stage="music_map",
        provider_id="beat_this",
        provider_version="1.0.0",
        config_hash="cfgA",
    ) == {"tempo": 120}

    # Switching vendor or config invalidates lookup cleanly
    assert (
        cache.get_json(
            asset_hash="abc123",
            stage="music_map",
            provider_id="librosa_plp",
            provider_version="1.0.0",
            config_hash="cfgA",
        )
        is None
    )
    assert (
        cache.get_json(
            asset_hash="abc123",
            stage="music_map",
            provider_id="beat_this",
            provider_version="1.0.0",
            config_hash="cfgB",
        )
        is None
    )
