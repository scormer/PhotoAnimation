"""Subject-zoom framing defaults: full frame -> faces at a muvee-manual-like ~1.5-2.4x zoom, face-safe."""

import math

import pytest

from beatframe.planner.framing_planner import ArchetypeRuleFramingPlanner, faces_safe_in_rect
from beatframe.schema.planning import NormalizedRect
from beatframe.schema.project import MovementStyle, OutputSpec, PhotoAsset
from beatframe.schema.vision import BBox, FaceDetection, ImageAnalysis
from beatframe.vision.faces import _make_padded_box


def _scale(r: list[float]) -> float:
    return math.sqrt(r[2] * r[3])


def _plan(
    movement: MovementStyle,
    duration_s: float = 3.0,
    out: tuple[int, int] = (1920, 1080),
    face_h: float = 0.13,
):
    asset = PhotoAsset(id="a", path="a.jpg", filename="a.jpg", sha256="x", w=4032, h=3024)
    box = BBox(x=0.45, y=0.30, w=0.10, h=face_h)
    face = FaceDetection(
        id="f0",
        box=box,
        padded_box=_make_padded_box(box),
        eye_y=0.35,
        score=0.95,
    )
    analysis = ImageAnalysis(
        asset_sha256="x", width=4032, height=3024, faces=[face], archetype="single_face"
    )
    # Two shots: the final shot deliberately prefers a zoom-out ending, so inspect the first.
    spec = {"asset_id": "a", "duration_s": duration_s, "intensity": 0.5, "section_label": "verse"}
    plans = ArchetypeRuleFramingPlanner().plan_sequence(
        [{"id": "s0", **spec}, {"id": "s1", **spec}],
        {"a": asset},
        {"a": analysis},
        output=OutputSpec(width=out[0], height=out[1]),
        movement=movement,
    )
    return plans[0], face


def test_normal_movement_zooms_into_single_face():
    plan, face = _plan(MovementStyle.NORMAL)
    ratio = max(_scale(plan.start), _scale(plan.end)) / min(_scale(plan.start), _scale(plan.end))
    assert plan.why.pattern.startswith("zoom_in"), plan.why.pattern
    assert 1.5 <= ratio <= 2.45, ratio
    for r in (plan.start, plan.end):
        assert faces_safe_in_rect(NormalizedRect(x=r[0], y=r[1], w=r[2], h=r[3]), [face])


def test_subtle_zooms_less_than_dramatic():
    subtle, _ = _plan(MovementStyle.SUBTLE)
    dramatic, _ = _plan(MovementStyle.DRAMATIC)
    z = lambda p: max(_scale(p.start), _scale(p.end)) / min(_scale(p.start), _scale(p.end))  # noqa: E731
    assert z(subtle) < z(dramatic)
    assert z(subtle) <= 1.36


def test_short_shot_speed_limit():
    plan, _ = _plan(MovementStyle.NORMAL, duration_s=0.8)
    ratio = max(_scale(plan.start), _scale(plan.end)) / min(_scale(plan.start), _scale(plan.end))
    assert ratio <= math.exp(0.45 * 0.8) + 1e-3


@pytest.mark.parametrize("out", [(1920, 1080), (1080, 1920)])
@pytest.mark.parametrize("face_h", [0.10, 0.13, 0.20])
def test_faces_sit_about_a_third_from_the_top(out: tuple[int, int], face_h: float):
    plan, face = _plan(MovementStyle.NORMAL, out=out, face_h=face_h)
    assert plan.why.pattern == "zoom_in_face"
    x, y, w, h = plan.end
    assert 2 / 7 <= (face.box.cy - y) / h <= 0.365
    assert faces_safe_in_rect(NormalizedRect(x=x, y=y, w=w, h=h), [face])
