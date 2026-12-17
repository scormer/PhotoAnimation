"""Per-photo analysis progress (engine + API) and BiRefNet's GPU -> CPU fallback."""

from __future__ import annotations

from pathlib import Path
from typing import Any, cast

import numpy as np
import pytest
from fastapi.testclient import TestClient
from test_end_to_end_and_api import _build_fixture  # same folder (rootdir-relative import)

from beatframe.api.server import create_app
from beatframe.core.config import load_pipeline_config
from beatframe.pipeline import BeatFrameEngine
from beatframe.providers.onnx_runtime import OnnxRuntimeProvider
from beatframe.schema.project import OutputSpec
from beatframe.vision import analyzer as analyzer_mod
from beatframe.vision.saliency import BiRefNetLiteSaliencyDetector


def test_create_project_reports_progress_per_photo(tmp_path: Path) -> None:
    photos, wav = _build_fixture(tmp_path)
    engine = BeatFrameEngine(load_pipeline_config("fast_dev"), cache_dir=tmp_path / "cache")
    events: list[tuple[str, float]] = []
    engine.create_project(
        [photos],
        wav,
        output=OutputSpec(aspect="16:9", width=640, height=360, fps=(30, 1)),
        progress_cb=lambda msg, frac: events.append((msg, frac)),
    )
    photo_msgs = [m for m, _ in events if m.startswith("Analyzing photo ") and " of " in m]
    assert photo_msgs == [f"Analyzing photo {i} of 6..." for i in range(1, 7)]
    fractions = [f for _, f in events]
    assert fractions == sorted(fractions), "progress must never go backwards"
    assert events[-1] == ("Done", 1.0)


def test_progress_endpoint_reports_while_project_is_created(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    photos, wav = _build_fixture(tmp_path)
    app = create_app()
    client = TestClient(app)
    seen: list[dict[str, Any]] = []
    original = analyzer_mod.ImageAnalyzer.analyze_asset

    def spy(self: Any, asset: Any, *, use_cache: bool = True) -> Any:
        # Poll the endpoint from inside the running request, like the UI does.
        seen.append(TestClient(app).get("/api/progress/job-1").json())
        return original(self, asset, use_cache=use_cache)

    monkeypatch.setattr(analyzer_mod.ImageAnalyzer, "analyze_asset", spy)
    r = client.post(
        "/api/projects",
        json={
            "photo_paths": [str(photos)],
            "audio_path": str(wav),
            "profile": "fast_dev",
            "progress_id": "job-1",
        },
    )
    assert r.status_code == 200, r.text
    assert seen[0]["message"].startswith("Analyzing photo faces")
    assert seen[-1]["message"] == "Analyzing photo 5 of 6..."
    assert 0.65 < seen[-1]["fraction"] < 0.85
    # finished requests are cleaned up; unknown ids read as "not started"
    assert client.get("/api/progress/job-1").json() == {"message": None, "fraction": None}


class _FakeSession:
    def __init__(self, providers: list[str], fail: bool = False) -> None:
        self._providers = providers
        self._fail = fail
        self.calls = 0

    def get_providers(self) -> list[str]:
        return self._providers

    def run(self, _outputs: Any, feeds: dict[str, np.ndarray], _opts: Any = None) -> list[Any]:
        self.calls += 1
        if self._fail:
            raise RuntimeError("CUDA out of memory")
        return [np.zeros((1, 1, 8, 8), np.float32)]


def test_birefnet_falls_back_to_cpu_when_the_gpu_run_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cpu = _FakeSession(["CPUExecutionProvider"])
    monkeypatch.setattr(
        OnnxRuntimeProvider, "create_session", staticmethod(lambda path, device="auto": cpu)
    )
    # bypass __init__ (no model file / GPU needed); the registry decorator hides the class type
    det: Any = object.__new__(cast(type, BiRefNetLiteSaliencyDetector))
    det._path = Path("model.onnx")
    det.session = _FakeSession(["CUDAExecutionProvider", "CPUExecutionProvider"], fail=True)
    det.input_name = "input_image"
    det.input_size = 64
    det._run_opts = None

    det.detect(np.zeros((48, 64, 3), np.uint8))
    det.detect(np.zeros((48, 64, 3), np.uint8))
    assert det.session is cpu and cpu.calls == 2, "later photos stay on the CPU session"
