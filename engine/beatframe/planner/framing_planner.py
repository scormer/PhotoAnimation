"""Swappable FramingPlanner plugins: Rule-based Archetype Planner (PRD §10) + Static baseline.

Hard invariants enforced on every output:
  1. Exact aspect lock: w / h == R_T / R_I (within 1e-4).
  2. Hard bounds clamp: 0 <= x, y and x + w <= 1, y + h <= 1 (no black bars ever).
  3. Resolution ceiling: zoom <= Z_max (unless allow_soft_zoom enabled).
  4. 0% face cuts: every detected face box (and top of head-and-shoulders P_j) stays inside
     both start and end rects (and by linear edge interpolation, every intermediate frame).
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass

from beatframe.core.registry import registry
from beatframe.schema.planning import (
    EaseType,
    ExportClass,
    MotionCandidate,
    MotionPlan,
    MotionSource,
    MotionWhy,
    NormalizedRect,
)
from beatframe.schema.project import MovementStyle, OutputSpec, PhotoAsset, TransitionStyle
from beatframe.schema.vision import BBox, FaceDetection, ImageAnalysis

MOVEMENT_RHO = {
    MovementStyle.SUBTLE: 0.02,
    MovementStyle.NORMAL: 0.04,
    MovementStyle.DRAMATIC: 0.07,
}
MOVEMENT_PAN = {
    MovementStyle.SUBTLE: 0.03,
    MovementStyle.NORMAL: 0.06,
    MovementStyle.DRAMATIC: 0.10,
}
# Subject-zoom targets, calibrated against a user's hand-made muvee magicSpot edits (60 photos):
# zoom ratio wide->tight median 1.85x (IQR 1.44-2.45); face-union fills ~52% of tight-rect height,
# centred horizontally at ~0.5 and vertically at ~0.42 (faces now sit higher: see FACE_CENTER_Y).
MOVEMENT_FACE_FILL = {
    MovementStyle.SUBTLE: 0.34,
    MovementStyle.NORMAL: 0.56,
    MovementStyle.DRAMATIC: 0.62,
}
MOVEMENT_ZOOM_CAP = {
    MovementStyle.SUBTLE: 1.35,
    MovementStyle.NORMAL: 2.4,
    MovementStyle.DRAMATIC: 3.0,
}
# Max zoom speed, ln(zoom)/second: keeps short shots from lurching (1 s shot -> <= ~1.6x on Normal)
MOVEMENT_ZOOM_SPEED = {
    MovementStyle.SUBTLE: 0.20,
    MovementStyle.NORMAL: 0.45,
    MovementStyle.DRAMATIC: 0.60,
}
SUBJECT_CENTER_Y = 0.42  # salient objects
# Faces sit between 2/7 and 1/3 from the top so some of the body shows (user preference). Large
# faces may sit slightly lower, up to FACE_CENTER_Y_MAX, to keep headroom without losing much zoom.
FACE_CENTER_Y = 0.32
FACE_CENTER_Y_MAX = 0.36


def _subject_zoom_rect(
    boxes: list[BBox],
    faces: list[FaceDetection],
    w_max: float,
    h_max: float,
    z_cap: float,
    fill: float,
) -> NormalizedRect | None:
    """Tight aspect-locked rect where the subject union fills `fill` of the frame height (or width).

    Steps down the zoom until the rect is face-safe. Returns None if no zoom > 1.05 is achievable.
    """
    if not boxes:
        return None
    x1 = min(b.x for b in boxes)
    y1 = min(b.y for b in boxes)
    x2 = max(b.x2 for b in boxes)
    y2 = max(b.y2 for b in boxes)
    uh, uw = max(1e-3, y2 - y1), max(1e-3, x2 - x1)
    # Height-driven fill, but never let a wide group exceed ~85% of the frame width
    z_h = h_max * fill / uh
    z_w = w_max * 0.85 / uw
    z = min(z_cap, z_h, z_w)
    cx = 0.5 * (x1 + x2)
    cy_sub = 0.5 * (y1 + y2)
    targets = (FACE_CENTER_Y, 0.34, FACE_CENTER_Y_MAX) if faces else (SUBJECT_CENTER_Y,)
    while z > 1.05:
        h = h_max / z
        for target_y in targets:
            rect = make_rect(cx, cy_sub + (0.5 - target_y) * h, z, w_max, h_max)
            if not faces or faces_safe_in_rect(rect, faces):
                return rect
        z /= 1.06
    return None


def max_inscribed_size(img_w: int, img_h: int, out_aspect: float) -> tuple[float, float]:
    """Return (w_max, h_max) of maximum aspect-locked normalized crop inside image (PRD §10.3)."""
    r_i = img_w / float(max(1, img_h))
    if r_i >= out_aspect:
        return out_aspect / r_i, 1.0
    return 1.0, r_i / out_aspect


def make_rect(
    cx: float,
    cy: float,
    zoom: float,
    w_max: float,
    h_max: float,
) -> NormalizedRect:
    """Create an aspect-locked, bounds-clamped NormalizedRect centered near (cx, cy) at zoom >= 1."""
    z = max(1.0, float(zoom))
    w = min(1.0, w_max / z)
    h = min(1.0, h_max / z)
    x = max(0.0, min(1.0 - w, cx - 0.5 * w))
    y = max(0.0, min(1.0 - h, cy - 0.5 * h))
    return NormalizedRect(x=x, y=y, w=w, h=h)


def faces_safe_in_rect(rect: NormalizedRect, faces: list[FaceDetection], eps: float = 1e-3) -> bool:
    """Hard invariant AF-5: every detected face box and top of head-and-shoulders P_j stays inside."""
    for f in faces:
        b = f.box
        p = f.padded_box
        # Face box fully inside rect
        if b.x < rect.x - eps or b.x2 > rect.x2 + eps:
            return False
        if b.y < rect.y - eps or b.y2 > rect.y2 + eps:
            return False
        # Never decapitate: top of padded head-and-shoulders box stays inside
        if p.y < rect.y - 0.02:
            return False
    return True


def _fit_rect_covering_boxes(
    boxes: list[BBox],
    w_max: float,
    h_max: float,
    z_max: float,
    margin: float = 0.10,
    prefer_cx: float | None = None,
    faces: list[FaceDetection] | None = None,
) -> NormalizedRect:
    """Compute tightest aspect-locked rect containing all boxes + margin, respecting Z_max.

    With ``faces``, their union is placed at FACE_CENTER_Y as far as coverage and bounds allow.
    """
    if not boxes:
        return make_rect(0.5, 0.5, 1.0, w_max, h_max)

    x1 = max(0.0, min(b.x for b in boxes) - margin * 0.5)
    y1 = max(0.0, min(b.y for b in boxes) - margin * 0.5)
    x2 = min(1.0, max(b.x2 for b in boxes) + margin * 0.5)
    y2 = min(1.0, max(b.y2 for b in boxes) + margin * 0.5)
    req_w = max(1e-3, (x2 - x1) * (1.0 + margin))
    req_h = max(1e-3, (y2 - y1) * (1.0 + margin))

    # Minimum rect size that covers req_w and req_h while maintaining w/h = w_max/h_max
    z_for_w = w_max / req_w
    z_for_h = h_max / req_h
    z = max(1.0, min(z_max, z_for_w, z_for_h))
    w = w_max / z
    h = h_max / z

    cx = prefer_cx if prefer_cx is not None else 0.5 * (x1 + x2)
    cy = 0.5 * (y1 + y2)
    if faces:
        face_cy = 0.5 * (min(f.box.y for f in faces) + max(f.box.y2 for f in faces))
        cy = face_cy + (0.5 - FACE_CENTER_Y) * h

    rect = make_rect(cx, cy, z, w_max, h_max)

    # Shift rect if needed to guarantee coverage of raw boxes (or center if wider/taller than rect)
    raw_x1 = min(b.x for b in boxes)
    raw_y1 = min(b.y for b in boxes)
    raw_x2 = max(b.x2 for b in boxes)
    raw_y2 = max(b.y2 for b in boxes)
    rx, ry = rect.x, rect.y
    if raw_x2 - raw_x1 <= w:
        if raw_x1 < rx:
            rx = raw_x1
        if raw_x2 > rx + w:
            rx = raw_x2 - w
    else:
        rx = 0.5 * (raw_x1 + raw_x2) - 0.5 * w
    if raw_y2 - raw_y1 <= h:
        if raw_y1 < ry:
            ry = raw_y1
        if raw_y2 > ry + h:
            ry = raw_y2 - h
    elif faces:
        ry = min(ry, raw_y1)  # too tall to fit: keep the headroom, let the shoulders run out
    else:
        ry = 0.5 * (raw_y1 + raw_y2) - 0.5 * h
    rx = max(0.0, min(1.0 - w, rx))
    ry = max(0.0, min(1.0 - h, ry))
    return NormalizedRect(x=rx, y=ry, w=w, h=h)


def _composition_score(rect: NormalizedRect, analysis: ImageAnalysis) -> float:
    """Heuristic composition scorer: subject coverage, thirds alignment, headroom, dead-space penalty."""
    score = 0.5
    if analysis.faces:
        # Reward eye line near 1/3 from top & face inside rect
        primary = analysis.faces[0]
        rel_eye = (primary.eye_y - rect.y) / max(1e-4, rect.h)
        eye_err = abs(rel_eye - (1.0 / 3.0))
        score += 0.30 * max(0.0, 1.0 - eye_err * 2.5)
        rel_cx = (primary.box.cx - rect.x) / max(1e-4, rect.w)
        third_err = min(abs(rel_cx - 0.38), abs(rel_cx - 0.50), abs(rel_cx - 0.62))
        score += 0.15 * max(0.0, 1.0 - third_err * 3.0)
    elif analysis.saliency.box_75 is not None:
        sb = analysis.saliency.box_75
        ix1, iy1 = max(rect.x, sb.x), max(rect.y, sb.y)
        ix2, iy2 = min(rect.x2, sb.x2), min(rect.y2, sb.y2)
        inter = max(0.0, ix2 - ix1) * max(0.0, iy2 - iy1)
        cov = inter / max(1e-4, sb.area)
        score += 0.35 * cov
        scx, scy = analysis.saliency.centroid
        rel_x = (scx - rect.x) / max(1e-4, rect.w)
        rel_y = (scy - rect.y) / max(1e-4, rect.h)
        t_err = min(abs(rel_x - 0.33), abs(rel_x - 0.5), abs(rel_x - 0.67)) + min(
            abs(rel_y - 0.33), abs(rel_y - 0.5), abs(rel_y - 0.67)
        )
        score += 0.10 * max(0.0, 1.0 - t_err)

    # Penalize excessive dead space (sky/floor > 40% of frame)
    top_overlap = max(0.0, analysis.dead_space.top - rect.y) / max(1e-4, rect.h)
    bot_overlap = max(0.0, rect.y2 - (1.0 - analysis.dead_space.bottom)) / max(1e-4, rect.h)
    if top_overlap + bot_overlap > 0.40:
        score -= 0.25 * (top_overlap + bot_overlap - 0.40)

    return float(max(0.0, min(1.0, score)))


@dataclass
class _PrevShotContext:
    direction: str = ""  # zoom_in | zoom_out | pan_r | pan_l | tilt_u | tilt_d | static
    same_zoom_streak: int = 0
    static_streak: int = 0
    last_pan_dir: str = "pan_l"
    last_tilt_dir: str = "tilt_d"


@registry.register(
    slot="framing_planner",
    name="archetype_rule_v1",
    version="1.2.0",
    licence="MIT",
    description="Explainable rule-based Ken Burns framing planner with face safety & variety.",
    tags=("framing", "ken-burns", "face-safe"),
)
class ArchetypeRuleFramingPlanner:
    def __init__(
        self,
        max_zoom_normal: float = MOVEMENT_ZOOM_CAP[MovementStyle.NORMAL],
        max_zoom_dramatic: float = MOVEMENT_ZOOM_CAP[MovementStyle.DRAMATIC],
        upscale_tolerance: float = 1.15,
        allow_soft_zoom: bool = False,
    ) -> None:
        self.max_zoom_normal = float(max_zoom_normal)
        self.max_zoom_dramatic = float(max_zoom_dramatic)
        self.upscale_tolerance = float(upscale_tolerance)
        self.allow_soft_zoom = bool(allow_soft_zoom)

    def _compute_z_max(
        self, asset: PhotoAsset, output: OutputSpec, movement: MovementStyle
    ) -> tuple[float, bool]:
        w_max, _ = max_inscribed_size(asset.w, asset.h, output.aspect_ratio)
        z_res = (w_max * asset.w) / float(max(1, output.width)) * self.upscale_tolerance
        if movement == MovementStyle.DRAMATIC:
            z_style = self.max_zoom_dramatic
        elif movement == MovementStyle.SUBTLE:
            z_style = min(self.max_zoom_normal, MOVEMENT_ZOOM_CAP[MovementStyle.SUBTLE])
        else:
            z_style = self.max_zoom_normal
        z_max = min(z_style, z_res)
        if z_max < 1.05:
            if self.allow_soft_zoom:
                return 1.12, True
            return 1.0, False
        return float(z_max), False

    def _target_zoom(
        self,
        duration_s: float,
        intensity: float,
        movement: MovementStyle,
        z_max: float,
    ) -> float:
        rho = MOVEMENT_RHO[movement] * (0.6 + 0.8 * intensity)
        z = math.exp(rho * duration_s)
        # PRD §10.5 guards
        if duration_s < 2.0:
            z = min(z, 1.14)
        elif duration_s > 5.0 and movement != MovementStyle.SUBTLE:
            z = max(z, 1.14)
        return float(max(1.0, min(z_max, z)))

    def _choose_ease(
        self, duration_s: float, intensity: float, trans_style: TransitionStyle
    ) -> EaseType:
        if duration_s < 2.5 or intensity >= 0.65 or trans_style == TransitionStyle.SMOOTH:
            return EaseType.LINEAR
        return EaseType.EASE_IN_OUT

    def _build_candidates_for_shot(
        self,
        asset: PhotoAsset,
        analysis: ImageAnalysis,
        output: OutputSpec,
        duration_s: float,
        intensity: float,
        section_label: str,
        is_first_of_chorus: bool,
        is_final_shot: bool,
        movement: MovementStyle,
        trans_style: TransitionStyle,
        ctx: _PrevShotContext,
    ) -> tuple[list[tuple[MotionCandidate, str, float]], bool]:
        w_max, h_max = max_inscribed_size(asset.w, asset.h, output.aspect_ratio)
        z_max, soft_warn = self._compute_z_max(asset, output, movement)
        z_target = self._target_zoom(duration_s, intensity, movement, z_max)
        if is_first_of_chorus:
            z_target = min(z_max, max(z_target, min(1.28, z_target * 1.10)))
        ease = self._choose_ease(duration_s, intensity, trans_style)

        r_i = asset.w / float(max(1, asset.h))
        r_t = output.aspect_ratio
        mismatch = r_i / max(1e-4, r_t)
        faces = analysis.faces
        subj_ids = (
            [f.id for f in faces] if faces else ([s.id for s in analysis.subjects[:2]] or ["scene"])
        )

        # Determine wide rect (Rect_A) and focused rect (Rect_B) by archetype
        raw_pairs: list[
            tuple[NormalizedRect, NormalizedRect, str, str]
        ] = []  # (start, end, pattern, dir)

        # Safe wide rect covering all faces (if any) or saliency centroid
        if faces:
            face_union_rect = _fit_rect_covering_boxes(
                [f.padded_box for f in faces],
                w_max,
                h_max,
                min(z_max, 1.06),
                margin=0.06,
                faces=faces,
            )
        else:
            scx, scy = analysis.saliency.centroid
            wide_cx = 0.6 * 0.5 + 0.4 * scx
            wide_cy = 0.6 * 0.5 + 0.4 * scy
            # Bias away from flat top sky band
            if analysis.dead_space.top > 0.25:
                wide_cy = max(wide_cy, 0.52)
            face_union_rect = make_rect(wide_cx, wide_cy, min(z_max, 1.03), w_max, h_max)

        # 1. Panorama sweep (m >= 1.5)
        if mismatch >= 1.5 and (1.0 - w_max) > 0.12:
            z_pan = min(z_max, 1.02)
            left_r = make_rect(0.0, 0.5, z_pan, w_max, h_max)
            right_r = make_rect(1.0, 0.5, z_pan, w_max, h_max)
            if not faces or (
                faces_safe_in_rect(left_r, faces) and faces_safe_in_rect(right_r, faces)
            ):
                raw_pairs.append((left_r, right_r, "panorama_sweep_lr", "pan_r"))
                raw_pairs.append((right_r, left_r, "panorama_sweep_rl", "pan_l"))

        # 2. Portrait in landscape output (m < 0.75) -> tilt
        if mismatch < 0.75 and (1.0 - h_max) > 0.12:
            z_tilt = min(z_max, 1.04)
            if faces:
                top_r = _fit_rect_covering_boxes(
                    [f.padded_box for f in faces],
                    w_max,
                    h_max,
                    z_tilt,
                    margin=0.05,
                    faces=faces,
                )
                # Ensure tilt stays face-safe at both endpoints if possible
                bot_cy = min(0.75, max(top_r.cy + 0.12, 0.62))
                bot_r = make_rect(top_r.cx, bot_cy, z_tilt, w_max, h_max)
                if not faces_safe_in_rect(bot_r, faces):
                    # Lowest rect that keeps the headroom: faces near the top, more body below
                    head_y = min(f.padded_box.y for f in faces)
                    bot_r = make_rect(top_r.cx, head_y + 0.5 * top_r.h, z_tilt, w_max, h_max)
            else:
                top_r = make_rect(0.5, 0.25, z_tilt, w_max, h_max)
                bot_r = make_rect(0.5, 0.75, z_tilt, w_max, h_max)
            raw_pairs.append((bot_r, top_r, "tilt_reveal_up", "tilt_u"))
            raw_pairs.append((top_r, bot_r, "tilt_down", "tilt_d"))

        # Subject zoom budget: style cap, resolution ceiling, and a speed limit for short shots
        z_cap = min(z_max, math.exp(MOVEMENT_ZOOM_SPEED[movement] * max(0.5, duration_s)))
        fill = MOVEMENT_FACE_FILL[movement]

        # 3/4. Faces (single or group): full frame <-> faces filling ~half the frame height
        if faces:
            focused = _subject_zoom_rect([f.box for f in faces], faces, w_max, h_max, z_cap, fill)
            if focused is not None:
                kind = "face" if len(faces) == 1 else "group"
                raw_pairs.append((face_union_rect, focused, f"zoom_in_{kind}", "zoom_in"))
                raw_pairs.append((focused, face_union_rect, f"zoom_out_{kind}", "zoom_out"))

        # 5. No faces: salient object or landscape drift/zoom
        else:
            scx, scy = analysis.saliency.centroid
            if analysis.saliency.box_75 is not None and analysis.saliency.confidence >= 0.25:
                # Salient objects get a looser fill than faces (object should breathe in frame)
                focused = _subject_zoom_rect(
                    [analysis.saliency.box_75], [], w_max, h_max, min(z_cap, 2.0), fill * 1.3
                )
                if focused is not None:
                    raw_pairs.append((face_union_rect, focused, "zoom_in_subject", "zoom_in"))
                    raw_pairs.append((focused, face_union_rect, "zoom_out_subject", "zoom_out"))

            # Gentle zoom around centroid / thirds + lateral drift
            z_gentle = min(z_cap, max(1.0, max(z_target, 1.3)))
            g_focus = make_rect(
                scx, max(scy, analysis.dead_space.top + 0.15), z_gentle, w_max, h_max
            )
            raw_pairs.append((face_union_rect, g_focus, "zoom_in_scene", "zoom_in"))
            raw_pairs.append((g_focus, face_union_rect, "zoom_out_scene", "zoom_out"))

            # Lateral drift if pan room or zoom room exists
            pan_dist = min(0.14, MOVEMENT_PAN[movement] * duration_s)
            z_drift = min(z_max, max(1.0, 1.10 if (1.0 - w_max) < 0.08 else 1.02))
            p_left = make_rect(max(0.0, scx - pan_dist * 0.5), scy, z_drift, w_max, h_max)
            p_right = make_rect(min(1.0, scx + pan_dist * 0.5), scy, z_drift, w_max, h_max)
            if abs(p_right.x - p_left.x) > 0.02:
                raw_pairs.append((p_left, p_right, "pan_lr", "pan_r"))
                raw_pairs.append((p_right, p_left, "pan_rl", "pan_l"))

        # Always include a guaranteed-safe static fallback
        raw_pairs.append((face_union_rect, face_union_rect, "static_safe", "static"))

        # Filter by hard face safety & rank candidates (PRD §10.6)
        ranked: list[tuple[MotionCandidate, str, float]] = []
        seen_keys: set[tuple[tuple[float, ...], tuple[float, ...]]] = set()

        for start_r, end_r, pattern, direction in raw_pairs:
            if faces and not (
                faces_safe_in_rect(start_r, faces) and faces_safe_in_rect(end_r, faces)
            ):
                continue

            s_list = start_r.as_list()
            e_list = end_r.as_list()
            key = (tuple(round(v, 3) for v in s_list), tuple(round(v, 3) for v in e_list))
            if key in seen_keys:
                continue
            seen_keys.add(key)

            comp_s = _composition_score(start_r, analysis)
            comp_e = _composition_score(end_r, analysis)

            # Motion quality: reward actual tasteful motion when z_max permits
            travel = math.hypot(end_r.cx - start_r.cx, end_r.cy - start_r.cy) + abs(
                end_r.w - start_r.w
            )
            motion_q = (
                0.85
                if travel > 0.025
                else (0.75 if z_max <= 1.04 and (1.0 - w_max) < 0.05 else 0.35)
            )

            # Musical direction & variety bonus (PRD §10.4)
            variety = 0.5
            if direction == "zoom_in":
                variety += (
                    0.15  # house style: full frame -> subject (user's dominant manual choice)
                )
            if is_first_of_chorus and direction == "zoom_in":
                variety += 0.35
            if is_final_shot and direction == "zoom_out":
                variety += 0.35
            if section_label in ("intro", "outro") and direction == "zoom_out":
                variety += 0.12
            if section_label == "chorus" and direction == "zoom_in":
                variety += 0.12

            # Avoid > 4 consecutive same-direction zooms or > 3 statics
            if (
                direction in ("zoom_in", "zoom_out")
                and direction == ctx.direction
                and ctx.same_zoom_streak >= 4
            ):
                variety -= 0.45
            if direction == "static" and ctx.static_streak >= 2:
                variety -= 0.40
            if direction in ("pan_r", "pan_l") and direction != ctx.last_pan_dir:
                variety += 0.18
            if direction in ("tilt_u", "tilt_d") and direction != ctx.last_tilt_dir:
                variety += 0.18
            if trans_style == TransitionStyle.PUNCHY and direction != ctx.direction:
                variety += 0.10
            elif (
                trans_style == TransitionStyle.SMOOTH
                and direction == ctx.direction
                and ctx.same_zoom_streak < 2
            ):
                variety += 0.08

            total_score = round(
                0.35 * comp_s
                + 0.45 * comp_e
                + 0.10 * motion_q
                + 0.10 * max(0.0, min(1.0, variety)),
                4,
            )
            expl = (
                f"{pattern.replace('_', ' ').title()} · {len(faces)} face(s) · "
                f"{section_label or 'main'} · {duration_s:.1f}s (I={intensity:.2f})"
            )
            cand = MotionCandidate(
                start=s_list,
                end=e_list,
                ease=ease,
                why=MotionWhy(
                    pattern=pattern,
                    subjects=subj_ids,
                    score=total_score,
                    explanation=expl,
                ),
            )
            ranked.append((cand, direction, total_score))

        # Ultimate face-safe fallback if every tight candidate was rejected
        if not ranked:
            safe_r = (
                _fit_rect_covering_boxes(
                    [f.box for f in faces], w_max, h_max, 1.0, margin=0.0, faces=faces
                )
                if faces
                else make_rect(0.5, 0.5, 1.0, w_max, h_max)
            )
            cand = MotionCandidate(
                start=safe_r.as_list(),
                end=safe_r.as_list(),
                ease=EaseType.LINEAR,
                why=MotionWhy(
                    pattern="static_face_safe",
                    subjects=subj_ids,
                    score=0.5,
                    explanation=f"Face-safe static framing · {duration_s:.1f}s",
                ),
            )
            ranked.append((cand, "static", 0.5))

        ranked.sort(key=lambda item: item[2], reverse=True)
        return ranked, soft_warn

    def plan_sequence(
        self,
        shot_specs: list[dict],
        assets: dict[str, PhotoAsset],
        analyses: dict[str, ImageAnalysis],
        *,
        output: OutputSpec,
        movement: MovementStyle = MovementStyle.NORMAL,
        trans_style: TransitionStyle = TransitionStyle.MIXED,
        seed: int = 42,
        existing_locked: dict[str, MotionPlan] | None = None,
    ) -> list[MotionPlan]:
        rng = random.Random(seed)
        ctx = _PrevShotContext()
        plans: list[MotionPlan] = []
        locked_map = existing_locked or {}
        prev_section = ""

        for idx, spec in enumerate(shot_specs):
            shot_id = spec["id"]
            if shot_id in locked_map and locked_map[shot_id].locked:
                plans.append(locked_map[shot_id])
                continue

            asset = assets[spec["asset_id"]]
            analysis = analyses.get(asset.id) or ImageAnalysis(
                asset_sha256=asset.sha256, width=asset.w, height=asset.h
            )
            sec_label = spec.get("section_label", "")
            is_first_chorus = sec_label == "chorus" and prev_section != "chorus"
            is_final = idx == len(shot_specs) - 1

            ranked, soft_warn = self._build_candidates_for_shot(
                asset=asset,
                analysis=analysis,
                output=output,
                duration_s=float(spec["duration_s"]),
                intensity=float(spec["intensity"]),
                section_label=sec_label,
                is_first_of_chorus=is_first_chorus,
                is_final_shot=is_final,
                movement=movement,
                trans_style=trans_style,
                ctx=ctx,
            )

            # Deterministic micro tie-break with seed when top two scores are within 0.015
            pick_idx = 0
            if (
                len(ranked) >= 2
                and abs(ranked[0][2] - ranked[1][2]) < 0.015
                and rng.random() < 0.35
            ):
                pick_idx = 1

            chosen_cand, chosen_dir, _ = ranked[pick_idx]
            candidates = [c for c, _, _ in ranked[:8]]

            plans.append(
                MotionPlan(
                    start=list(chosen_cand.start),
                    end=list(chosen_cand.end),
                    ease=chosen_cand.ease,
                    export_class=ExportClass.COMPATIBLE,
                    source=MotionSource.AI_AUTO,
                    locked=False,
                    why=chosen_cand.why,
                    candidates=candidates,
                    active_candidate_idx=pick_idx if pick_idx < len(candidates) else 0,
                    soft_zoom_warning=soft_warn,
                )
            )

            # Update sequence variety tracker
            if chosen_dir == ctx.direction and chosen_dir in ("zoom_in", "zoom_out"):
                ctx.same_zoom_streak += 1
            elif chosen_dir in ("zoom_in", "zoom_out"):
                ctx.same_zoom_streak = 1
            else:
                ctx.same_zoom_streak = 0
            ctx.static_streak = ctx.static_streak + 1 if chosen_dir == "static" else 0
            if chosen_dir in ("pan_r", "pan_l"):
                ctx.last_pan_dir = chosen_dir
            if chosen_dir in ("tilt_u", "tilt_d"):
                ctx.last_tilt_dir = chosen_dir
            ctx.direction = chosen_dir
            prev_section = sec_label

        return plans


@registry.register(
    slot="framing_planner",
    name="static_center",
    version="1.0.0",
    licence="MIT",
    description="Static maximum-inscribed centered framing baseline (for A/B testing).",
    tags=("baseline",),
)
class StaticCenterFramingPlanner:
    def plan_sequence(
        self,
        shot_specs: list[dict],
        assets: dict[str, PhotoAsset],
        analyses: dict[str, ImageAnalysis],
        *,
        output: OutputSpec,
        movement: MovementStyle = MovementStyle.NORMAL,
        trans_style: TransitionStyle = TransitionStyle.MIXED,
        seed: int = 42,
        existing_locked: dict[str, MotionPlan] | None = None,
    ) -> list[MotionPlan]:
        locked_map = existing_locked or {}
        plans: list[MotionPlan] = []
        for spec in shot_specs:
            sid = spec["id"]
            if sid in locked_map and locked_map[sid].locked:
                plans.append(locked_map[sid])
                continue
            asset = assets[spec["asset_id"]]
            w_max, h_max = max_inscribed_size(asset.w, asset.h, output.aspect_ratio)
            r = make_rect(0.5, 0.5, 1.0, w_max, h_max).as_list()
            plans.append(
                MotionPlan(
                    start=r,
                    end=list(r),
                    ease=EaseType.LINEAR,
                    export_class=ExportClass.COMPATIBLE,
                    source=MotionSource.AI_AUTO,
                    locked=False,
                    why=MotionWhy(pattern="static_center", explanation="Static baseline framing"),
                )
            )
        return plans
