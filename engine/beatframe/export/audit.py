"""Post-export Sync Audit: verifies visual cut frames in exported MP4 match planned beat frames."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
from scenedetect import ContentDetector, detect

from beatframe.schema.project import ProjectDocument


@dataclass
class SyncAuditReport:
    video_path: str
    planned_cuts: int
    detected_cuts: int
    matched_cuts: int
    median_abs_offset_frames: float
    pct_within_1_frame: float
    offsets_frames: list[int] = field(default_factory=list)
    passed: bool = False


def run_sync_audit(
    video_path: Path,
    project: ProjectDocument,
    *,
    detector_threshold: float = 22.0,
    max_match_window_frames: int = 8,
) -> SyncAuditReport:
    """Detect visual cuts in rendered video and compare against planned Shot.in_frame boundaries."""
    video_path = Path(video_path).resolve()
    planned = [s.in_frame for s in project.timeline.shots[1:]]
    if not planned:
        return SyncAuditReport(
            video_path=str(video_path),
            planned_cuts=0,
            detected_cuts=0,
            matched_cuts=0,
            median_abs_offset_frames=0.0,
            pct_within_1_frame=100.0,
            passed=True,
        )

    scenes = detect(str(video_path), ContentDetector(threshold=detector_threshold))
    detected = [int(start.frame_num) for start, _ in scenes[1:]]

    offsets: list[int] = []
    for p_frame in planned:
        if not detected:
            continue
        nearest = min(detected, key=lambda d: abs(d - p_frame))
        err = nearest - p_frame
        if abs(err) <= max_match_window_frames:
            offsets.append(int(err))

    if not offsets:
        return SyncAuditReport(
            video_path=str(video_path),
            planned_cuts=len(planned),
            detected_cuts=len(detected),
            matched_cuts=0,
            median_abs_offset_frames=999.0,
            pct_within_1_frame=0.0,
            offsets_frames=[],
            passed=False,
        )

    abs_err = np.abs(np.array(offsets, dtype=np.float64))
    med = float(np.median(abs_err))
    pct_1f = float(np.mean(abs_err <= 1.0) * 100.0)
    passed = med <= 0.5 and pct_1f >= 98.0
    return SyncAuditReport(
        video_path=str(video_path),
        planned_cuts=len(planned),
        detected_cuts=len(detected),
        matched_cuts=len(offsets),
        median_abs_offset_frames=round(med, 3),
        pct_within_1_frame=round(pct_1f, 2),
        offsets_frames=offsets,
        passed=passed,
    )
