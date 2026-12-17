"""Swappable SectionSegmenter plugins: librosa Laplacian recurrence + fixed phrase baseline."""

from __future__ import annotations

import librosa
import numpy as np

from beatframe.core.registry import registry
from beatframe.music.protocols import BeatTrackResult, IntensityResult, SectionResult
from beatframe.schema.music import MusicSection


def _mean_intensity(intensity: IntensityResult, start: float, end: float) -> float:
    mask = (intensity.times >= start) & (intensity.times <= end)
    if np.any(mask):
        return float(np.mean(intensity.values[mask]))
    if len(intensity.values) > 0:
        idx = int(np.argmin(np.abs(intensity.times - 0.5 * (start + end))))
        return float(intensity.values[idx])
    return intensity.I_glob


def _phrase_starts_from_sections(
    sections: list[MusicSection],
    beats: BeatTrackResult,
    bars_per_phrase: int = 4,
) -> list[float]:
    db_times = beats.beat_times[beats.downbeat_mask]
    if len(db_times) == 0:
        return [s.start for s in sections]

    phrases: set[float] = set()
    for sec in sections:
        phrases.add(round(sec.start, 4))
        in_sec = db_times[(db_times >= sec.start - 0.05) & (db_times < sec.end - 0.25)]
        for t in in_sec[::bars_per_phrase]:
            phrases.add(round(float(t), 4))
    return sorted(phrases)


@registry.register(
    slot="section_segmenter",
    name="librosa_laplacian",
    version="1.0.0",
    licence="ISC",
    description="Beat-synchronous chroma+MFCC+RMS recurrence segmentation with chorus/verse labels.",
    tags=("structure", "sections", "cpu"),
)
class LibrosaLaplacianSegmenter:
    def __init__(self, min_section_s: float = 8.0, n_clusters: int = 4) -> None:
        self.min_section_s = float(min_section_s)
        self.n_clusters = max(2, int(n_clusters))

    def segment(
        self,
        y: np.ndarray,
        sr: int,
        beats: BeatTrackResult,
        intensity: IntensityResult,
    ) -> SectionResult:
        duration_s = len(y) / float(sr)
        if duration_s < self.min_section_s * 1.5 or len(beats.beat_times) < 12:
            sec = MusicSection(
                start=0.0, end=round(duration_s, 3), label="main", I=intensity.I_glob
            )
            return SectionResult(
                sections=[sec], phrase_starts=_phrase_starts_from_sections([sec], beats)
            )

        hop = 512
        beat_frames = librosa.time_to_frames(beats.beat_times, sr=sr, hop_length=hop)
        chroma = librosa.feature.chroma_cqt(y=y, sr=sr, hop_length=hop)
        mfcc = librosa.feature.mfcc(y=y, sr=sr, n_mfcc=13, hop_length=hop)
        rms = librosa.feature.rms(y=y, hop_length=hop)

        c_sync = librosa.util.sync(chroma, beat_frames, aggregate=np.median)
        m_sync = librosa.util.sync(mfcc, beat_frames, aggregate=np.mean)
        r_sync = librosa.util.sync(rms, beat_frames, aggregate=np.mean)

        def _zscore(mat: np.ndarray) -> np.ndarray:
            mu = np.mean(mat, axis=1, keepdims=True)
            sd = np.std(mat, axis=1, keepdims=True) + 1e-6
            return (mat - mu) / sd

        feats = np.vstack([_zscore(c_sync), 0.7 * _zscore(m_sync), 0.8 * _zscore(r_sync)])
        n_beats_feat = feats.shape[1]

        # Estimate target number of boundaries proportional to song length
        k_bounds = int(np.clip(round(duration_s / max(self.min_section_s * 2.2, 16.0)), 2, 12))
        k_bounds = min(k_bounds, max(2, n_beats_feat // 4))

        try:
            bounds = librosa.segment.agglomerative(feats, k=k_bounds)
            bound_times = [0.0]
            for b in bounds:
                if 0 < b < len(beats.beat_times):
                    t = float(beats.beat_times[b])
                    # Snap to nearest downbeat if close
                    db_times = beats.beat_times[beats.downbeat_mask]
                    if len(db_times) > 0:
                        nearest_db = float(db_times[int(np.argmin(np.abs(db_times - t)))])
                        if abs(nearest_db - t) <= 1.2:
                            t = nearest_db
                    if (
                        t - bound_times[-1] >= self.min_section_s
                        and duration_s - t >= self.min_section_s * 0.6
                    ):
                        bound_times.append(t)
            bound_times.append(duration_s)
        except Exception:
            step = max(self.min_section_s, duration_s / max(2, k_bounds))
            bound_times = list(np.arange(0.0, duration_s, step)) + [duration_s]

        # Compute per-segment feature centroid & cluster repetition to assign human-readable labels
        seg_means: list[np.ndarray] = []
        seg_intensities: list[float] = []
        raw_spans = [(bound_times[i], bound_times[i + 1]) for i in range(len(bound_times) - 1)]
        for s0, s1 in raw_spans:
            seg_intensities.append(_mean_intensity(intensity, s0, s1))
            idx0 = int(np.searchsorted(beats.beat_times, s0))
            idx1 = max(idx0 + 1, int(np.searchsorted(beats.beat_times, s1)))
            idx1 = min(idx1, feats.shape[1])
            seg_means.append(np.mean(feats[:, idx0:idx1], axis=1))

        # Simple cosine similarity clustering of segments
        cluster_ids: list[int] = []
        centroids: list[np.ndarray] = []
        for vec in seg_means:
            norm_v = vec / (np.linalg.norm(vec) + 1e-8)
            best_c = -1
            best_sim = 0.72
            for cid, cvec in enumerate(centroids):
                sim = float(np.dot(norm_v, cvec))
                if sim > best_sim:
                    best_sim = sim
                    best_c = cid
            if best_c == -1:
                best_c = len(centroids)
                centroids.append(norm_v)
            cluster_ids.append(best_c)

        # Identify chorus-like cluster: repeated (or highest-intensity) cluster
        counts: dict[int, int] = {}
        c_intensity: dict[int, list[float]] = {}
        for cid, inten in zip(cluster_ids, seg_intensities, strict=True):
            counts[cid] = counts.get(cid, 0) + 1
            c_intensity.setdefault(cid, []).append(inten)

        chorus_cluster = max(
            c_intensity.keys(),
            key=lambda cid: (counts[cid] >= 2, float(np.mean(c_intensity[cid]))),
        )
        mean_all = float(np.mean(seg_intensities)) if seg_intensities else 0.5

        sections: list[MusicSection] = []
        n_segs = len(raw_spans)
        for idx, ((s0, s1), inten, cid) in enumerate(
            zip(raw_spans, seg_intensities, cluster_ids, strict=True)
        ):
            if idx == 0 and n_segs >= 3 and inten < mean_all - 0.05:
                label = "intro"
            elif idx == n_segs - 1 and n_segs >= 3 and inten < mean_all - 0.05:
                label = "outro"
            elif cid == chorus_cluster and inten >= mean_all - 0.02:
                label = "chorus"
            elif counts[cid] >= 2:
                label = "verse"
            else:
                label = "bridge" if (0 < idx < n_segs - 1 and n_segs >= 4) else "verse"

            sections.append(
                MusicSection(
                    start=round(s0, 3),
                    end=round(s1, 3),
                    label=label,
                    I=round(float(np.clip(inten, 0.0, 1.0)), 4),
                    cluster_id=cid,
                )
            )

        phrases = _phrase_starts_from_sections(sections, beats)
        return SectionResult(sections=sections, phrase_starts=phrases)


def _diag_smooth(S: np.ndarray, w: int) -> np.ndarray:
    """Average each cell with its diagonal neighbours -> enhances repeated-progression stripes."""
    from scipy.ndimage import convolve

    return convolve(S, np.eye(w) / w, mode="nearest")


def _rank01(x: np.ndarray) -> np.ndarray:
    if len(x) <= 1:
        return np.full(len(x), 0.5)
    order = np.argsort(np.argsort(x))
    return order / (len(x) - 1)


@registry.register(
    slot="section_segmenter",
    name="repetition_chorus",
    version="1.0.0",
    licence="ISC",
    description=(
        "Phrase-aligned sections from a self-similarity novelty curve; the chorus is the most "
        "repeated, most energetic recurring section (chroma progression + density), so it works "
        "on loudness-compressed masters. Chorus sections get boosted intensity for faster pacing."
    ),
    tags=("structure", "sections", "chorus", "cpu", "default"),
)
class RepetitionChorusSegmenter:
    def __init__(self, min_section_bars: int = 4, kernel_bars: int = 4) -> None:
        self.min_bars = max(2, int(min_section_bars))
        self.kernel_bars = max(2, int(kernel_bars))

    # -------------------------------------------------------------------- features
    @staticmethod
    def _beat_features(y: np.ndarray, sr: int, beat_times: np.ndarray) -> dict[str, np.ndarray]:
        hop = 512
        bf = librosa.time_to_frames(beat_times, sr=sr, hop_length=hop)
        n_frames = 1 + len(y) // hop
        bf = np.clip(bf, 0, n_frames - 1)
        chroma = librosa.feature.chroma_cqt(y=y, sr=sr, hop_length=hop)
        mfcc = librosa.feature.mfcc(y=y, sr=sr, n_mfcc=14, hop_length=hop)
        rms = librosa.feature.rms(y=y, hop_length=hop)
        onset = librosa.onset.onset_strength(y=y, sr=sr, hop_length=hop)[np.newaxis, :]
        cent = librosa.feature.spectral_centroid(y=y, sr=sr, hop_length=hop)
        flat = librosa.feature.spectral_flatness(y=y, hop_length=hop)

        def sync(m: np.ndarray, agg=np.mean) -> np.ndarray:
            return librosa.util.sync(m, bf.tolist(), aggregate=agg)[:, : len(beat_times)]

        c = sync(chroma, np.median)
        c = c / (np.linalg.norm(c, axis=0, keepdims=True) + 1e-8)
        return {
            "chroma": c,
            "mfcc": sync(mfcc[1:]),
            "rms_db": 20 * np.log10(sync(rms)[0] + 1e-6),
            "onset": sync(onset)[0],
            "centroid": sync(cent)[0],
            "flatness": sync(flat)[0],
        }

    def segment(
        self,
        y: np.ndarray,
        sr: int,
        beats: BeatTrackResult,
        intensity: IntensityResult,
    ) -> SectionResult:
        from scipy.cluster.hierarchy import fcluster, linkage

        duration_s = len(y) / float(sr)
        bt = np.asarray(beats.beat_times, dtype=float)
        db_mask = np.asarray(beats.downbeat_mask, dtype=bool)
        if duration_s < 30.0 or len(bt) < 32:
            sec = MusicSection(
                start=0.0, end=round(duration_s, 3), label="main", I=intensity.I_glob, cluster_id=0
            )
            return SectionResult(
                sections=[sec], phrase_starts=_phrase_starts_from_sections([sec], beats)
            )

        f = self._beat_features(y, sr, bt)
        n = f["chroma"].shape[1]
        db = np.flatnonzero(db_mask)
        bpb = int(max(2, round(float(np.median(np.diff(db)))))) if len(db) >= 4 else 4
        if len(db) < 8:
            db = np.arange(0, n, bpb)

        # ---- 4-bar phrase blocks on the downbeat grid (pickup before 1st downbeat joins block 0)
        L = self.min_bars * bpb
        # Pick the phrase-grid phase (0..min_bars-1 bars): downbeat trackers are often a bar or
        # two off. The right phase is the one where phrase blocks find the clearest exact repeats.
        cc = f["chroma"] - f["chroma"].mean(axis=1, keepdims=True)

        def _grid(phase: int) -> list[int]:
            st = [int(s) for s in db[phase :: self.min_bars] if s < n - bpb]
            return st

        def _repeat_clarity(st: list[int]) -> float:
            vs = []
            for s in st:
                if s + L > n:
                    break
                v = cc[:, s : s + L].ravel()
                vs.append(v / (np.linalg.norm(v) + 1e-8))
            if len(vs) < 4:
                return 0.0
            G = np.stack(vs) @ np.stack(vs).T
            np.fill_diagonal(G, -1.0)
            return float(np.mean(np.max(G, axis=1)))

        phase = int(np.argmax([_repeat_clarity(_grid(p)) for p in range(self.min_bars)]))
        starts = [int(s) for s in db[phase :: self.min_bars] if s < n - bpb]
        if not starts or starts[0] > 0:
            starts = [0] + starts
        if len(starts) >= 2 and starts[1] - starts[0] < bpb:  # tiny pickup -> fold into next
            starts.pop(1)
        starts[0] = 0
        blocks = [(s, starts[k + 1] if k + 1 < len(starts) else n) for k, s in enumerate(starts)]
        if len(blocks) >= 2 and blocks[-1][1] - blocks[-1][0] < 2 * bpb:  # stub tail -> merge
            blocks[-2] = (blocks[-2][0], n)
            blocks.pop()
        m = len(blocks)

        # ---- block similarity: mean-centred chroma progression (contrast even within one key).
        # No transposition tolerance: rolling chroma by a tone makes diatonic verse/chorus
        # progressions look alike, which costs far more than missing a final key change.
        c = f["chroma"] - f["chroma"].mean(axis=1, keepdims=True)
        vecs = []
        for s0, s1 in blocks:
            a0 = s0 if s1 - s0 >= L else max(0, s1 - L)
            seq = c[:, a0 : a0 + L]
            if seq.shape[1] < L:
                seq = np.pad(seq, ((0, 0), (0, L - seq.shape[1])), mode="edge")
            v = seq.ravel()
            vecs.append(v / (np.linalg.norm(v) + 1e-8))
        V = np.stack(vecs)
        M = np.clip(V @ V.T, -1.0, 1.0)

        if m >= 2:
            dist = np.clip(1.0 - M, 0.0, 2.0)
            Z = linkage(dist[np.triu_indices(m, 1)], method="average")
            cluster = fcluster(Z, t=1.0 - 0.42, criterion="distance") - 1
        else:
            cluster = np.zeros(1, dtype=int)

        # ---- merge consecutive blocks of the same cluster into sections
        segs: list[tuple[int, int, int, list[int]]] = []  # (beat0, beat1, cluster, block idxs)
        for k, (s0, s1) in enumerate(blocks):
            if segs and segs[-1][2] == cluster[k]:
                b0, _, cl, ks = segs[-1]
                segs[-1] = (b0, s1, cl, ks + [k])
            else:
                segs.append((s0, s1, int(cluster[k]), [k]))
        ns = len(segs)

        # ---- energy per block from song-relative ranks (robust to brick-wall masters)
        def blk_mean(x: np.ndarray) -> np.ndarray:
            return np.array([float(np.mean(x[s0:s1])) for s0, s1 in blocks])

        b_energy = (
            _rank01(blk_mean(f["rms_db"])) * 1.5
            + _rank01(blk_mean(f["onset"]))
            + _rank01(blk_mean(f["centroid"]))
        ) / 3.5
        s_energy = np.array([float(np.mean(b_energy[ks])) for *_, ks in segs])

        runs: dict[int, list[int]] = {}
        for si, (_, _, cl, _) in enumerate(segs):
            runs.setdefault(cl, []).append(si)

        chorus_c, best_score = -1, -1.0
        for cl, sids in runs.items():
            if len(sids) < 2:
                continue
            spread = (segs[sids[-1]][0] - segs[sids[0]][0]) / n
            score = (
                0.6 * float(np.mean(s_energy[sids]))
                + 0.2 * min(1.0, (len(sids) - 1) / 2.0)
                + 0.2 * min(1.0, spread * 2.0)
            )
            if score > best_score:
                chorus_c, best_score = cl, score
        chorus_e = float(np.mean(s_energy[runs[chorus_c]])) if chorus_c >= 0 else 1.0
        if chorus_c < 0 and ns >= 3 and float(s_energy.max()) >= 0.65:
            chorus_c = segs[int(np.argmax(s_energy))][2]
            chorus_e = float(s_energy.max())

        labels: list[str] = []
        for si, (_, _, cl, ks) in enumerate(segs):
            e = float(s_energy[si])
            climax = (
                cl != chorus_c
                and len(ks) >= 2
                and segs[si][0] > n * 0.5
                and e >= chorus_e - 0.02
                and e >= 0.6
            )
            if (cl == chorus_c and e >= float(np.median(s_energy)) - 0.15) or climax:
                labels.append("chorus")
            elif si == 0 and ns >= 3 and (e < 0.45 or len(ks) == 1):
                labels.append("intro")
            elif si == ns - 1 and ns >= 3 and (e < 0.4 or (len(ks) == 1 and len(runs[cl]) == 1)):
                labels.append("outro")
            elif len(runs[cl]) >= 2:
                labels.append("verse")
            else:
                labels.append("bridge" if 0 < si < ns - 1 else "verse")

        # ---- section intensity: loudness-based, then shaped by structure so pacing contrasts
        base = np.array(
            [
                _mean_intensity(intensity, float(bt[b0]), float(bt[min(b1, n) - 1]))
                for b0, b1, _, _ in segs
            ]
        )
        hi = float(np.quantile(base, 0.85)) if ns > 1 else float(base[0])
        sections: list[MusicSection] = []
        for si, (b0, b1, cl, _) in enumerate(segs):
            t0 = 0.0 if si == 0 else float(bt[b0])
            t1 = duration_s if si == ns - 1 else float(bt[b1])
            lab = labels[si]
            iv = float(base[si])
            if lab == "chorus":
                iv = max(iv, hi) + 0.12
            elif lab in ("intro", "outro"):
                iv -= 0.10
            elif lab == "verse":
                iv -= 0.04
            sections.append(
                MusicSection(
                    start=round(t0, 3),
                    end=round(t1, 3),
                    label=lab,
                    I=round(float(np.clip(iv, 0.0, 1.0)), 4),
                    cluster_id=int(cl),
                )
            )
        return SectionResult(
            sections=sections, phrase_starts=_phrase_starts_from_sections(sections, beats)
        )


@registry.register(
    slot="section_segmenter",
    name="fixed_phrase_grid",
    version="1.0.0",
    licence="MIT",
    description="Deterministic 8-bar section grid baseline for benchmarking.",
    tags=("baseline",),
)
class FixedPhraseGridSegmenter:
    def __init__(self, bars_per_section: int = 8) -> None:
        self.bars_per_section = max(2, int(bars_per_section))

    def segment(
        self,
        y: np.ndarray,
        sr: int,
        beats: BeatTrackResult,
        intensity: IntensityResult,
    ) -> SectionResult:
        duration_s = len(y) / float(sr)
        db_times = beats.beat_times[beats.downbeat_mask]
        if len(db_times) < self.bars_per_section:
            step = max(8.0, duration_s / 4.0)
            bounds = list(np.arange(0.0, duration_s, step)) + [duration_s]
        else:
            bounds = [0.0] + [
                float(t) for t in db_times[self.bars_per_section :: self.bars_per_section]
            ]
            if duration_s - bounds[-1] > 2.0:
                bounds.append(duration_s)
            else:
                bounds[-1] = duration_s

        sections: list[MusicSection] = []
        for idx in range(len(bounds) - 1):
            s0, s1 = bounds[idx], bounds[idx + 1]
            inten = _mean_intensity(intensity, s0, s1)
            label = "chorus" if inten >= 0.65 else ("intro" if idx == 0 else "verse")
            sections.append(
                MusicSection(
                    start=round(s0, 3),
                    end=round(s1, 3),
                    label=label,
                    I=round(inten, 4),
                    cluster_id=idx,
                )
            )
        return SectionResult(
            sections=sections, phrase_starts=_phrase_starts_from_sections(sections, beats)
        )
