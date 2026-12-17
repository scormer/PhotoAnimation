"""End-to-end headless pipeline, MP4 render + Sync Audit, Resolve export, and FastAPI endpoint tests."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import soundfile as sf
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw

from beatframe.api.server import create_app
from beatframe.core.config import load_pipeline_config
from beatframe.export.audit import run_sync_audit
from beatframe.pipeline import BeatFrameEngine
from beatframe.schema.project import OutputSpec, PaceMode, StyleConfig, TransitionStyle


def _build_fixture(tmp_path: Path) -> tuple[Path, Path]:
    photos = tmp_path / "photos"
    photos.mkdir()
    colors = [
        (200, 40, 40),
        (40, 200, 40),
        (40, 60, 210),
        (220, 190, 30),
        (190, 40, 190),
        (40, 190, 200),
    ]
    for i, col in enumerate(colors):
        img = Image.new("RGB", (1280, 720), col)
        draw = ImageDraw.Draw(img)
        draw.ellipse([420, 180, 860, 540], fill=(255, 255, 255))
        img.save(photos / f"img_{i:02d}.jpg", quality=92)

    sr = 48000
    dur = 8.0
    t = np.linspace(0, dur, int(sr * dur), endpoint=False, dtype=np.float32)
    y = 0.08 * np.sin(2 * np.pi * 220 * t)
    for bt in np.arange(0.0, dur, 0.5):
        s0 = int(bt * sr)
        s1 = min(len(y), s0 + int(0.04 * sr))
        env = np.exp(-np.linspace(0, 6, s1 - s0))
        y[s0:s1] += 0.65 * env * np.sin(2 * np.pi * 660 * np.arange(s1 - s0) / sr)
    wav = tmp_path / "track.wav"
    sf.write(str(wav), np.column_stack([y, y]), sr, subtype="PCM_24")
    return photos, wav


def test_end_to_end_render_audit_and_determinism(tmp_path: Path) -> None:
    photos, wav = _build_fixture(tmp_path)
    cfg = load_pipeline_config("fast_dev")
    engine = BeatFrameEngine(cfg, cache_dir=tmp_path / "cache")

    out_spec = OutputSpec(aspect="16:9", width=640, height=360, fps=(30, 1))
    style = StyleConfig(pace=PaceMode.BALANCED, transitions=TransitionStyle.CUTS_ONLY, seed=99)

    p1, _ = engine.create_project([photos], wav, output=out_spec, style=style)
    p2, _ = engine.create_project([photos], wav, output=out_spec, style=style)

    # Determinism check (excluding wall-clock elapsed_ms)
    d1 = p1.model_dump(mode="json", by_alias=True)
    d2 = p2.model_dump(mode="json", by_alias=True)
    d1["timeline"]["planner_trace"].pop("elapsed_ms", None)
    d2["timeline"]["planner_trace"].pop("elapsed_ms", None)
    assert d1 == d2

    # Render MP4 and run Sync Audit
    mp4_path = tmp_path / "out.mp4"
    engine.render_mp4(p1, mp4_path)
    assert mp4_path.exists() and mp4_path.stat().st_size > 10_000

    audit = run_sync_audit(mp4_path, p1)
    assert audit.passed, f"Sync Audit failed: {audit}"
    assert audit.median_abs_offset_frames <= 0.5
    assert audit.pct_within_1_frame >= 98.0

    # Export Resolve A1 & A2 packages
    res_a1 = engine.export_nle(p1, tmp_path / "resolve_a1", exporter_override="fcpxml_a1_pan_rect")
    res_a2 = engine.export_nle(p1, tmp_path / "resolve_a2", exporter_override="fcpxml_a2_transform")
    assert res_a1.fcpxml_path.exists()
    assert res_a2.fcpxml_path.exists()
    assert (res_a1.package_dir / "HOW_TO_OPEN_IN_RESOLVE.txt").exists()


def test_fastapi_studio_workflow() -> None:
    client = TestClient(create_app())

    r = client.get("/api/health")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"

    reg = client.get("/api/registry").json()
    assert "cut_planner" in reg["slots"]
    assert "beat_tracker" in reg["slots"]

    shaders = client.get("/api/shaders").json()
    assert "#version 300 es" in shaders["vertex"]
    assert "u_rect_a" in shaders["fragment"]

    # Create demo project
    demo = client.post("/api/projects/demo?profile=fast_dev")
    assert demo.status_code == 200
    payload = demo.json()
    pid = payload["project"]["project_id"]
    first_shot = payload["project"]["timeline"]["shots"][0]

    # Swap motion -> locks shot and records undo history
    swapped = client.post(f"/api/projects/{pid}/shots/{first_shot['id']}/swap").json()
    assert swapped["can_undo"] is True
    swapped_shot = swapped["project"]["timeline"]["shots"][0]
    assert swapped_shot["motion"]["locked"] is True
    assert swapped_shot["motion"]["start"] == first_shot["motion"]["end"]

    # muvee-style motion modes: "static" holds one rect and locks; "auto" restores AI pick and unlocks
    sid = first_shot["id"]
    static = client.post(
        f"/api/projects/{pid}/shots/{sid}/motion-mode", json={"mode": "static"}
    ).json()
    st_motion = static["project"]["timeline"]["shots"][0]["motion"]
    assert st_motion["locked"] is True and st_motion["start"] == st_motion["end"]
    auto = client.post(f"/api/projects/{pid}/shots/{sid}/motion-mode", json={"mode": "auto"}).json()
    au_motion = auto["project"]["timeline"]["shots"][0]["motion"]
    assert au_motion["locked"] is False and au_motion["source"] == "ai_auto"
    assert au_motion["start"] == au_motion["candidates"][0]["start"]
    assert (
        client.post(
            f"/api/projects/{pid}/shots/{sid}/motion-mode", json={"mode": "bogus"}
        ).status_code
        == 422
    )
    swapped = client.post(f"/api/projects/{pid}/shots/{sid}/swap").json()

    # Re-plan with a DIFFERENT cut planner algorithm live via config override -> preserves locked shot motion!
    replanned = client.post(
        f"/api/projects/{pid}/replan",
        json={"overrides": {"planner.cut_planner.provider": "greedy_beat_snap"}},
    ).json()
    assert (
        replanned["project"]["timeline"]["planner_trace"]["cut_planner"]["provider"]
        == "greedy_beat_snap"
    )
    assert (
        replanned["project"]["timeline"]["shots"][0]["motion"]["start"]
        == first_shot["motion"]["end"]
    )

    # Undo restores previous state
    undone = client.post(f"/api/projects/{pid}/undo").json()
    assert undone["can_redo"] is True


def test_vertical_output_format_replan_and_fcpxml(tmp_path: Path) -> None:
    client = TestClient(create_app())
    payload = client.post("/api/projects/demo?profile=fast_dev").json()
    pid = payload["project"]["project_id"]
    assert payload["project"]["output"]["aspect"] == "16:9"
    sid = payload["project"]["timeline"]["shots"][0]["id"]
    client.post(f"/api/projects/{pid}/shots/{sid}/swap")  # a manual (locked) edit

    vert = client.post(f"/api/projects/{pid}/replan", json={"aspect": "9:16"}).json()["project"]
    out = vert["output"]
    assert (out["aspect"], out["width"], out["height"]) == ("9:16", 1080, 1920)
    assert out["fps"] == payload["project"]["output"]["fps"]
    # Old 16:9 locks cannot survive; every rect is re-framed to the vertical shape
    for shot in vert["timeline"]["shots"]:
        assert shot["motion"]["locked"] is False
        asset = vert["assets"][shot["asset"]]
        expected = (1080 / 1920) / (asset["w"] / asset["h"])
        for rect in (shot["motion"]["start"], shot["motion"]["end"]):
            assert abs(rect[2] / rect[3] - expected) < 1e-3

    assert client.post(f"/api/projects/{pid}/replan", json={"aspect": "7:3"}).status_code == 400

    # Vertical FCPXML: custom format (no 16:9 preset name) with portrait dimensions
    res = client.post(
        f"/api/projects/{pid}/export/resolve",
        json={"out_path": str(tmp_path / "vert"), "exporter": "fcpxml_a1_pan_rect"},
    )
    assert res.status_code == 200
    xml = Path(res.json()["fcpxml_path"]).read_text(encoding="utf-8")
    assert 'width="1080"' in xml and 'height="1920"' in xml
    assert "FFVideoFormat" not in xml

    undone = client.post(f"/api/projects/{pid}/undo").json()["project"]
    assert undone["output"]["aspect"] == "16:9"
    assert undone["timeline"]["shots"][0]["motion"]["locked"] is True

    sq = client.post("/api/projects/demo?profile=fast_dev&aspect=1:1").json()["project"]
    assert (sq["output"]["width"], sq["output"]["height"]) == (1080, 1080)
