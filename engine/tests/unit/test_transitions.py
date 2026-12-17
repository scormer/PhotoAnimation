"""Every transition type renders through the shared GLSL shader and goes cleanly from A to B."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from beatframe.core.config import load_pipeline_config
from beatframe.planner.transition_planner import LoudnessAdaptiveTransitionPlanner
from beatframe.render.glsl_renderer import TRANS_TYPE_CODE, ModernGlRenderer
from beatframe.schema.music import MusicMap, MusicSection
from beatframe.schema.planning import TransitionType
from beatframe.schema.project import TransitionStyle

FULL = (0.0, 0.0, 1.0, 1.0)


def test_every_transition_type_has_a_shader_code() -> None:
    assert set(TRANS_TYPE_CODE) == set(TransitionType)
    assert sorted(TRANS_TYPE_CODE.values()) == list(range(len(TransitionType)))


@pytest.mark.parametrize("ttype", [t for t in TransitionType if t != TransitionType.CUT])
def test_transition_runs_from_a_to_b(tmp_path: Path, ttype: TransitionType) -> None:
    red, blue = tmp_path / "red.png", tmp_path / "blue.png"
    Image.new("RGB", (320, 180), (220, 30, 30)).save(red)
    Image.new("RGB", (320, 180), (30, 30, 220)).save(blue)
    try:
        r = ModernGlRenderer(supersample=1)
        frames = {
            p: r.render_single_frame(
                red, FULL, 160, 90, image_b=blue, rect_b=FULL, trans_type=ttype, trans_p=p
            ).astype(float)
            for p in (0.0, 0.5, 1.0)
        }
    except Exception as exc:  # no GL context on this machine
        pytest.skip(f"moderngl unavailable: {exc}")
    a, b = np.array([220, 30, 30]), np.array([30, 30, 220])
    assert np.abs(frames[0.0].reshape(-1, 3).mean(0) - a).max() < 12, ttype
    assert np.abs(frames[1.0].reshape(-1, 3).mean(0) - b).max() < 12, ttype
    # Mid-transition must differ from both endpoints (something is actually happening)
    mid = frames[0.5].reshape(-1, 3).mean(0)
    assert np.abs(mid - a).max() > 20 and np.abs(mid - b).max() > 20, ttype


def _music(dur: float = 60.0) -> MusicMap:
    return MusicMap(
        duration_s=dur,
        trim_in_s=0.0,
        trim_out_s=dur,
        tempo_bpm=120.0,
        sections=[
            MusicSection(start=0, end=20, label="verse", I=0.3),
            MusicSection(start=20, end=40, label="chorus", I=0.8),
            MusicSection(start=40, end=60, label="verse", I=0.3),
        ],
    )


def test_loudness_adaptive_dissolves_soft_and_flashes_loud() -> None:
    mm = _music()
    metas = []
    for i in range(30):
        t = i * 2.0
        label = "chorus" if 20 <= t < 40 else "verse"
        metas.append(
            {
                "id": f"s{i + 1:03d}",
                "start_s": t,
                "duration_frames": 120,
                "intensity": 0.85 if label == "chorus" else 0.25,
                "section_label": label,
            }
        )
    plans = LoudnessAdaptiveTransitionPlanner().plan(metas, mm, style=TransitionStyle.MIXED)
    by_idx = {i: p.type for i, p in enumerate(plans)}
    assert by_idx[0] == TransitionType.CUT
    assert by_idx[10] == TransitionType.FLASH  # chorus entrance at t=20
    soft = [by_idx[i] for i in range(2, 9)]
    loud = [by_idx[i] for i in range(11, 19)]
    assert all(t == TransitionType.DISSOLVE for t in soft)
    assert TransitionType.DIP_WHITE in loud and TransitionType.DISSOLVE not in loud
    cuts_only = LoudnessAdaptiveTransitionPlanner().plan(metas, mm, style=TransitionStyle.CUTS_ONLY)
    assert all(p.type == TransitionType.CUT for p in cuts_only)


def test_profiles_default_to_loudness_adaptive() -> None:
    for prof in ("fast_dev", "lite_cpu", "full_gpu"):
        cfg = load_pipeline_config(prof)
        assert cfg.planner.transition_planner.provider == "loudness_adaptive"


def test_transition_api_set_apply_all_and_auto() -> None:
    from fastapi.testclient import TestClient

    from beatframe.api.server import create_app

    client = TestClient(create_app())
    proj = client.post("/api/projects/demo?profile=fast_dev").json()["project"]
    pid = proj["project_id"]
    shots = proj["timeline"]["shots"]
    sid = shots[3]["id"]

    # pick from the list; an over-long request is clamped to 45% of the shorter neighbour
    p = client.post(
        f"/api/projects/{pid}/shots/{sid}/transition", json={"type": "iris", "frames": 10_000}
    ).json()["project"]
    s3, s2 = p["timeline"]["shots"][3], p["timeline"]["shots"][2]
    assert s3["transition_in"]["type"] == "iris" and s3["transition_in"]["locked"]
    lim = int(0.45 * min(s3["out_frame"] - s3["in_frame"], s2["out_frame"] - s2["in_frame"]))
    assert s3["transition_in"]["frames"] == lim
    assert s3["transition_in"]["export_class"] == "bake_only"

    # Auto unlocks and lets the planner choose again
    p = client.post(f"/api/projects/{pid}/shots/{sid}/transition/auto").json()["project"]
    assert p["timeline"]["shots"][3]["transition_in"]["locked"] is False

    # Apply to all (one undo step)
    res = client.post(
        f"/api/projects/{pid}/transitions/apply-all", json={"type": "push_left", "frames": 12}
    ).json()
    ts = [s["transition_in"] for s in res["project"]["timeline"]["shots"]]
    assert ts[0]["type"] == "cut"
    assert all(t["type"] in ("push_left", "cut") and t["locked"] for t in ts[1:])
    undone = client.post(f"/api/projects/{pid}/undo").json()["project"]
    assert (
        undone["timeline"]["shots"][1]["transition_in"]["type"] != "push_left"
        or not (undone["timeline"]["shots"][1]["transition_in"]["locked"])
    )
