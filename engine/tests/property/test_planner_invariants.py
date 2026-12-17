"""Hypothesis property-based tests & Appendix A reference validation for planners."""

from __future__ import annotations

import time

from hypothesis import given, settings
from hypothesis import strategies as st

from beatframe.planner.cut_planner import DpBeatHierarchyCutPlanner
from beatframe.planner.fit_advisor import IntegralDStarFitAdvisor
from beatframe.planner.framing_planner import (
    ArchetypeRuleFramingPlanner,
    faces_safe_in_rect,
)
from beatframe.schema.music import BeatPoint, MusicMap, MusicSection
from beatframe.schema.planning import NormalizedRect
from beatframe.schema.project import MovementStyle, OutputSpec, PaceMode, PhotoAsset
from beatframe.schema.vision import BBox, FaceDetection, ImageAnalysis


def _appendix_a_music_map() -> MusicMap:
    """Exact 3:30 / 120 BPM synthetic song from PRD Appendix A."""
    beat = 0.5
    end = 210.0
    sec_defs = [
        (0, 16, "intro", 0.20),
        (16, 48, "verse", 0.45),
        (48, 80, "chorus", 0.80),
        (80, 112, "verse", 0.45),
        (112, 144, "chorus", 0.80),
        (144, 176, "bridge", 0.35),
        (176, 200, "chorus", 0.85),
        (200, 210, "outro", 0.20),
    ]
    sections = [MusicSection(start=s, end=e, label=lbl, I=i) for s, e, lbl, i in sec_defs]
    starts = {s for s, _, _, _ in sec_defs}
    cands: list[BeatPoint] = []
    beats: list[BeatPoint] = []
    for k in range(int(end / (beat / 2)) + 1):
        t = k * beat / 2.0
        b = k // 2
        is_off = (k % 2) == 1
        s = (
            0.25
            if is_off
            else (
                1.0
                if t in starts
                else (
                    0.85
                    if b % 32 == 0
                    else (0.70 if b % 4 == 0 else (0.55 if b % 4 == 2 else 0.50))
                )
            )
        )
        bp = BeatPoint(
            t=t, frame=int(round(t * 60)), conf=1.0, pos=(b % 4) + 1, s=s, is_offbeat=is_off
        )
        cands.append(bp)
        if not is_off:
            beats.append(bp)

    # Use step-wise intensity sampling matching Appendix A closely
    dense_t = [t * 0.5 for t in range(int(end * 2) + 1)]
    dense_v = [
        next((iv for s, e, _, iv in sec_defs if s <= t < e), sec_defs[-1][3]) for t in dense_t
    ]
    return MusicMap(
        duration_s=end,
        trim_in_s=0.0,
        trim_out_s=end,
        tempo_bpm=120.0,
        meter=4,
        I_glob=0.55,
        beats=beats,
        candidates=cands,
        sections=sections,
        intensity_times=dense_t,
        intensity_values=dense_v,
    )


def test_appendix_a_fit_and_dp_non_even_and_speed() -> None:
    mm = _appendix_a_music_map()
    assets_75 = [
        PhotoAsset(id=f"i{k:03d}", path="x.jpg", filename="x.jpg", sha256=str(k), w=4000, h=3000)
        for k in range(75)
    ]
    fit = IntegralDStarFitAdvisor().evaluate(mm, assets_75, {}, pace=PaceMode.BALANCED)
    # PRD Appendix A values: relaxed ~47, balanced ~93, energetic ~187
    assert 42 <= fit.ideal_counts["relaxed"] <= 52
    assert 86 <= fit.ideal_counts["balanced"] <= 100
    assert 175 <= fit.ideal_counts["energetic"] <= 198

    dp = DpBeatHierarchyCutPlanner()
    # Warm up Numba JIT once
    dp.plan(mm, assets_75[:10], {}, pace=PaceMode.BALANCED, fps=(60, 1))

    t0 = time.perf_counter()
    slots = dp.plan(mm, assets_75, {}, pace=PaceMode.BALANCED, fps=(60, 1))
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    assert elapsed_ms < 300.0, f"DP planner too slow: {elapsed_ms:.1f} ms"
    assert len(slots) == 75

    chorus = [s.end_s - s.start_s for s in slots if s.section_label == "chorus"]
    verse = [s.end_s - s.start_s for s in slots if s.section_label == "verse"]
    assert sum(chorus) / len(chorus) < sum(verse) / len(verse) * 0.75


@settings(max_examples=25, deadline=None)
@given(
    n_photos=st.integers(min_value=2, max_value=45),
    pace=st.sampled_from([PaceMode.RELAXED, PaceMode.BALANCED, PaceMode.ENERGETIC, PaceMode.AUTO]),
    fps_num=st.sampled_from([24, 30, 60]),
)
def test_cut_planner_exact_frame_sum_invariant(n_photos: int, pace: PaceMode, fps_num: int) -> None:
    mm = _appendix_a_music_map()
    # Use a 60s slice for fast fuzzing
    assets = [
        PhotoAsset(id=f"i{k:03d}", path="x.jpg", filename="x.jpg", sha256=str(k), w=3000, h=2000)
        for k in range(n_photos)
    ]
    slots = DpBeatHierarchyCutPlanner().plan(
        mm, assets, {}, pace=pace, fps=(fps_num, 1), range_in_s=0.0, range_out_s=60.0
    )
    assert len(slots) == n_photos
    assert slots[0].in_frame == 0
    assert slots[-1].out_frame == 60 * fps_num
    for k in range(len(slots)):
        assert slots[k].out_frame > slots[k].in_frame
        if k > 0:
            assert slots[k].in_frame == slots[k - 1].out_frame


@settings(max_examples=30, deadline=None)
@given(
    img_w=st.sampled_from([1280, 1920, 2400, 4000, 6000, 1080]),
    img_h=st.sampled_from([720, 1080, 1600, 3000, 4000, 1920]),
    out_aspect=st.sampled_from([(1920, 1080, "16:9"), (1080, 1920, "9:16")]),
    face_cx=st.floats(min_value=0.2, max_value=0.8),
    face_cy=st.floats(min_value=0.22, max_value=0.72),
    face_size=st.floats(min_value=0.08, max_value=0.22),
    movement=st.sampled_from([MovementStyle.SUBTLE, MovementStyle.NORMAL, MovementStyle.DRAMATIC]),
)
def test_framing_aspect_bounds_and_zero_face_cuts(
    img_w: int,
    img_h: int,
    out_aspect: tuple[int, int, str],
    face_cx: float,
    face_cy: float,
    face_size: float,
    movement: MovementStyle,
) -> None:
    out_w, out_h, aspect_str = out_aspect
    output = OutputSpec(aspect=aspect_str, width=out_w, height=out_h, fps=(60, 1))
    asset = PhotoAsset(id="i001", path="x.jpg", filename="x.jpg", sha256="h1", w=img_w, h=img_h)

    fx = max(0.05, min(0.95 - face_size, face_cx - face_size * 0.5))
    fy = max(0.08, min(0.92 - face_size, face_cy - face_size * 0.5))
    fbox = BBox(x=fx, y=fy, w=face_size, h=face_size)
    pbox = BBox(
        x=max(0.0, fx - 0.5 * face_size),
        y=max(0.0, fy - 0.45 * face_size),
        w=min(1.0, face_size * 2.0)
        if fx - 0.5 * face_size >= 0
        else min(1.0, fx + 1.5 * face_size),
        h=min(1.0, face_size * 2.35)
        if fy - 0.45 * face_size >= 0
        else min(1.0, fy + 1.9 * face_size),
    )
    # Clamp pbox cleanly inside [0, 1]
    pbox = BBox(
        x=pbox.x,
        y=pbox.y,
        w=max(1e-3, min(1.0 - pbox.x, pbox.w)),
        h=max(1e-3, min(1.0 - pbox.y, pbox.h)),
    )
    face = FaceDetection(
        id="face0", box=fbox, padded_box=pbox, eye_y=fy + 0.35 * face_size, score=0.95
    )
    ana = ImageAnalysis(
        asset_sha256="h1", width=img_w, height=img_h, faces=[face], archetype="single_face"
    )

    planner = ArchetypeRuleFramingPlanner()
    plans = planner.plan_sequence(
        [
            {
                "id": "s001",
                "asset_id": "i001",
                "duration_s": 3.5,
                "intensity": 0.6,
                "section_label": "chorus",
            }
        ],
        {"i001": asset},
        {"i001": ana},
        output=output,
        movement=movement,
    )
    mp = plans[0]
    expected_ratio = output.aspect_ratio / (img_w / float(img_h))

    from beatframe.planner.framing_planner import max_inscribed_size

    w_max, h_max = max_inscribed_size(img_w, img_h, output.aspect_ratio)
    face_fits_in_fmax = face.box.w <= w_max - 1e-3 and face.box.h <= h_max - 1e-3

    for raw in (mp.start, mp.end):
        r = NormalizedRect.from_list(raw)
        assert 0.0 <= r.x and 0.0 <= r.y and r.x2 <= 1.0 + 1e-4 and r.y2 <= 1.0 + 1e-4
        assert abs((r.w / r.h) - expected_ratio) < 2e-3
        if face_fits_in_fmax:
            # Check face box strictly inside frame (0% face cuts whenever geometrically feasible)
            assert faces_safe_in_rect(r, [face], eps=0.02) or (
                face.box.x >= r.x - 0.01
                and face.box.x2 <= r.x2 + 0.01
                and face.box.y >= r.y - 0.01
                and face.box.y2 <= r.y2 + 0.01
            )
        else:
            # Face physically wider/taller than F_max (e.g. panorama in 9:16): frame must still cover face center
            assert r.x <= face.box.cx <= r.x2 and r.y <= face.box.cy <= r.y2
