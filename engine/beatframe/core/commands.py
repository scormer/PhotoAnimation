"""Undoable command operations on ProjectDocument with automatic lock preservation."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from beatframe.schema.planning import (
    NLE_COMPATIBLE_TRANSITIONS,
    EaseType,
    ExportClass,
    MotionSource,
    NormalizedRect,
    TransitionAnchor,
    TransitionType,
)
from beatframe.schema.project import ProjectDocument


@dataclass
class HistoryEntry:
    label: str
    before_json: str
    after_json: str


class CommandHistory:
    """In-memory unlimited undo/redo stack storing deterministic ProjectDocument snapshots."""

    def __init__(self, max_entries: int = 200) -> None:
        self._undo: list[HistoryEntry] = []
        self._redo: list[HistoryEntry] = []
        self._max = max_entries

    @property
    def can_undo(self) -> bool:
        return bool(self._undo)

    @property
    def can_redo(self) -> bool:
        return bool(self._redo)

    def record(self, label: str, before: ProjectDocument, after: ProjectDocument) -> None:
        self._undo.append(
            HistoryEntry(
                label=label,
                before_json=before.model_dump_json(by_alias=True),
                after_json=after.model_dump_json(by_alias=True),
            )
        )
        if len(self._undo) > self._max:
            self._undo.pop(0)
        self._redo.clear()

    def undo(self) -> ProjectDocument | None:
        if not self._undo:
            return None
        entry = self._undo.pop()
        self._redo.append(entry)
        return ProjectDocument.model_validate_json(entry.before_json)

    def redo(self) -> ProjectDocument | None:
        if not self._redo:
            return None
        entry = self._redo.pop()
        self._undo.append(entry)
        return ProjectDocument.model_validate_json(entry.after_json)


def roll_edit_cut(
    project: ProjectDocument,
    shot_index: int,
    new_cut_frame: int,
    min_shot_frames: int = 12,
) -> ProjectDocument:
    """Roll edit between shot[shot_index] and shot[shot_index+1], keeping total length constant."""
    shots = project.timeline.shots
    if shot_index < 0 or shot_index >= len(shots) - 1:
        raise IndexError("shot_index must refer to an interior cut boundary")

    left = shots[shot_index]
    right = shots[shot_index + 1]
    lo = left.in_frame + min_shot_frames
    hi = right.out_frame - min_shot_frames
    clamped = max(lo, min(hi, new_cut_frame))

    left.out_frame = clamped
    right.in_frame = clamped
    left.cut_locked = True
    right.cut_locked = True
    return project


def update_shot_motion(
    project: ProjectDocument,
    shot_id: str,
    *,
    start: list[float] | None = None,
    end: list[float] | None = None,
    ease: EaseType | None = None,
    locked: bool | None = None,
) -> ProjectDocument:
    """Apply manual framing edits and automatically lock the shot against Re-plan."""
    shot = next((s for s in project.timeline.shots if s.id == shot_id), None)
    if shot is None:
        raise KeyError(f"Shot not found: {shot_id}")

    if start is not None:
        shot.motion.start = NormalizedRect.from_list(start).as_list()
        shot.motion.source = MotionSource.USER
        shot.motion.locked = True
    if end is not None:
        shot.motion.end = NormalizedRect.from_list(end).as_list()
        shot.motion.source = MotionSource.USER
        shot.motion.locked = True
    if ease is not None:
        shot.motion.ease = ease
        shot.motion.locked = True
    if locked is not None:
        shot.motion.locked = locked
    return project


def swap_shot_motion(project: ProjectDocument, shot_id: str) -> ProjectDocument:
    shot = next((s for s in project.timeline.shots if s.id == shot_id), None)
    if shot is None:
        raise KeyError(f"Shot not found: {shot_id}")
    shot.motion.start, shot.motion.end = shot.motion.end, shot.motion.start
    shot.motion.source = MotionSource.USER
    shot.motion.locked = True
    return project


def cycle_motion_suggestion(project: ProjectDocument, shot_id: str) -> ProjectDocument:
    """Cycle to the next AI-ranked candidate framing for a shot."""
    shot = next((s for s in project.timeline.shots if s.id == shot_id), None)
    if shot is None:
        raise KeyError(f"Shot not found: {shot_id}")
    if not shot.motion.candidates:
        return project
    nxt = (shot.motion.active_candidate_idx + 1) % len(shot.motion.candidates)
    cand = shot.motion.candidates[nxt]
    shot.motion.active_candidate_idx = nxt
    shot.motion.start = list(cand.start)
    shot.motion.end = list(cand.end)
    shot.motion.ease = cand.ease
    shot.motion.why = cand.why
    shot.motion.source = MotionSource.AI_AUTO
    shot.motion.locked = True
    return project


def set_motion_mode(project: ProjectDocument, shot_id: str, mode: str) -> ProjectDocument:
    """muvee-style per-photo motion mode.

    auto:   restore the AI's top-ranked framing and unlock (Re-plan may update it).
    static: no zoom/pan; hold the AI's face-safe wide framing (or current start) and lock.
    """
    shot = next((s for s in project.timeline.shots if s.id == shot_id), None)
    if shot is None:
        raise KeyError(f"Shot not found: {shot_id}")
    cands = shot.motion.candidates
    if mode == "auto":
        if cands:
            cand = cands[0]
            shot.motion.start = list(cand.start)
            shot.motion.end = list(cand.end)
            shot.motion.ease = cand.ease
            shot.motion.why = cand.why
            shot.motion.active_candidate_idx = 0
        shot.motion.source = MotionSource.AI_AUTO
        shot.motion.locked = False
    elif mode == "static":
        static = next((c for c in cands if c.why.pattern.startswith("static")), None)
        rect = list(static.start) if static else list(shot.motion.start)
        shot.motion.start = rect
        shot.motion.end = list(rect)
        shot.motion.source = MotionSource.USER
        shot.motion.locked = True
    else:
        raise ValueError(f"Unknown motion mode: {mode}")
    return project


def update_shot_transition(
    project: ProjectDocument,
    shot_id: str,
    *,
    trans_type: TransitionType | None = None,
    frames: int | None = None,
    anchor: TransitionAnchor | None = None,
    locked: bool | None = None,
) -> ProjectDocument:
    shot = next((s for s in project.timeline.shots if s.id == shot_id), None)
    if shot is None:
        raise KeyError(f"Shot not found: {shot_id}")
    if trans_type is not None:
        shot.transition_in.type = trans_type
        shot.transition_in.export_class = (
            ExportClass.COMPATIBLE
            if trans_type.value in NLE_COMPATIBLE_TRANSITIONS
            else ExportClass.BAKE_ONLY
        )
        shot.transition_in.locked = True
    if frames is not None:
        idx = project.timeline.shots.index(shot)
        shot.transition_in.frames = max(0, min(frames, max_transition_frames(project, idx)))
        shot.transition_in.locked = True
    if anchor is not None:
        shot.transition_in.anchor = anchor
        shot.transition_in.locked = True
    if locked is not None:
        shot.transition_in.locked = locked
    return project


def max_transition_frames(project: ProjectDocument, idx: int) -> int:
    """A transition may use at most 45% of the shorter of the two shots it joins."""
    shots = project.timeline.shots
    if idx <= 0 or idx >= len(shots):
        return 0
    a, b = shots[idx - 1], shots[idx]
    return int(0.45 * min(a.out_frame - a.in_frame, b.out_frame - b.in_frame))


def apply_transition_to_all(
    project: ProjectDocument, trans_type: TransitionType, frames: int
) -> ProjectDocument:
    """Set the same transition into every photo (except the first), clamped per cut; locks them."""
    for idx, shot in enumerate(project.timeline.shots):
        if idx == 0:
            continue
        f = (
            0
            if trans_type == TransitionType.CUT
            else min(frames, max_transition_frames(project, idx))
        )
        t = trans_type if (trans_type == TransitionType.CUT or f >= 2) else TransitionType.CUT
        update_shot_transition(
            project, shot.id, trans_type=t, frames=f if t != TransitionType.CUT else 0
        )
    return project


def export_project_json_schema() -> dict[str, Any]:
    return ProjectDocument.model_json_schema(by_alias=True)
