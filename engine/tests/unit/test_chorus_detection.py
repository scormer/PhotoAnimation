"""Repetition-based chorus detection on a synthetic song with known structure and flat loudness."""

from __future__ import annotations

import numpy as np

from beatframe.music.intensity import TwoLevelLraIntensityEstimator
from beatframe.music.protocols import BeatTrackResult
from beatframe.music.sections import RepetitionChorusSegmenter

SR = 22050
BPM = 120.0
BAR = 4 * 60.0 / BPM

# Chord roots (Hz) per bar for each section type; same key, different progressions.
VERSE = [220.00, 174.61, 261.63, 196.00]  # Am F C G
CHORUS = [174.61, 196.00, 220.00, 220.00]  # F G Am Am
INTRO = [220.00, 220.00, 220.00, 220.00]


def _section(roots: list[float], bars: int, bright: bool) -> np.ndarray:
    out = []
    for b in range(bars):
        root = roots[b % len(roots)]
        t = np.arange(int(BAR * SR)) / SR
        tone = sum(np.sin(2 * np.pi * root * r * t) for r in (1.0, 1.26, 1.5))
        if bright:  # chorus: denser drums + brighter timbre, same overall level after normalising
            tone = tone + 0.6 * np.sin(2 * np.pi * root * 4 * t)
        beat_n = 8 if bright else 4
        drum = np.zeros_like(t)
        for k in range(beat_n):
            i0 = int(k * len(t) / beat_n)
            env = np.exp(-np.arange(len(t) - i0) / (0.03 * SR))
            drum[i0:] += env * np.random.default_rng(b * 10 + k).normal(0, 1, len(t) - i0)
        x = tone / 3 + 0.5 * drum
        out.append(x / (np.sqrt(np.mean(x**2)) + 1e-9) * 0.1)  # brick-wall-ish: equal RMS
    return np.concatenate(out)


def test_chorus_found_on_flat_loudness_song() -> None:
    plan = [
        ("intro", INTRO, 4, False),
        ("verse", VERSE, 8, False),
        ("chorus", CHORUS, 8, True),
        ("verse", VERSE, 8, False),
        ("chorus", CHORUS, 8, True),
        ("chorus", CHORUS, 4, True),
    ]
    y = np.concatenate([_section(r, n, br) for _, r, n, br in plan]).astype(np.float32)
    # Exact beat grid (the segmenter is under test, not the beat tracker), with the downbeat
    # phase deliberately one bar off, as real downbeat trackers often are.
    beats = np.arange(0.0, len(y) / SR - 0.01, 60.0 / BPM)
    mask = np.zeros(len(beats), dtype=bool)
    mask[4::4] = True
    bt = BeatTrackResult(
        beat_times=beats,
        beat_confidences=np.ones(len(beats)),
        downbeat_mask=mask,
        meter=4,
        tempo_bpm=BPM,
        onset_times=beats,
        onset_env=np.ones(len(beats)),
        accent_times=beats[::4],
        accent_strengths=np.ones(len(beats[::4])),
    )
    inten = TwoLevelLraIntensityEstimator().estimate(np.stack([y, y], axis=1), y, SR, bt)
    res = RepetitionChorusSegmenter().segment(y, SR, bt, inten)

    def label_at(t: float) -> str:
        return next(s.label for s in res.sections if s.start <= t < s.end)

    # truth: intro 0-4 bars, verse 4-12, chorus 12-20, verse 20-28, chorus 28-40
    assert label_at(14 * BAR) == "chorus"
    assert label_at(18 * BAR) == "chorus"
    assert label_at(30 * BAR) == "chorus"
    assert label_at(38 * BAR) == "chorus"
    assert label_at(6 * BAR) != "chorus"
    assert label_at(24 * BAR) != "chorus"
    chorus_i = [s.intensity for s in res.sections if s.label == "chorus"]
    other_i = [s.intensity for s in res.sections if s.label != "chorus"]
    assert min(chorus_i) > max(other_i)  # chorus paces faster even though RMS is flat
