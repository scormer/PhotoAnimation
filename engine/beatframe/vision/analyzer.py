"""ImageAnalyzer orchestrator: wires modular vision plugins, builds subjects/archetypes, caches."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from PIL import Image, ImageOps

from beatframe.core.cache import ContentCache
from beatframe.core.config import PipelineConfig
from beatframe.core.registry import hash_params, registry
from beatframe.schema.project import PhotoAsset
from beatframe.schema.vision import (
    BBox,
    FaceDetection,
    ImageAnalysis,
    ObjectDetection,
    SaliencyInfo,
    SubjectCluster,
)


def _boxes_close(a: BBox, b: BBox, pad: float = 0.06) -> bool:
    return not (a.x2 + pad < b.x or b.x2 + pad < a.x or a.y2 + pad < b.y or b.y2 + pad < a.y)


def _union_box(boxes: list[BBox]) -> BBox:
    x1 = min(b.x for b in boxes)
    y1 = min(b.y for b in boxes)
    x2 = max(b.x2 for b in boxes)
    y2 = max(b.y2 for b in boxes)
    return BBox(
        x=round(x1, 5),
        y=round(y1, 5),
        w=round(max(1e-4, x2 - x1), 5),
        h=round(max(1e-4, y2 - y1), 5),
    )


def _build_subject_clusters(
    faces: list[FaceDetection],
    objects: list[ObjectDetection],
    saliency: SaliencyInfo,
) -> list[SubjectCluster]:
    """Merge nearby face/object/salient boxes into ranked SubjectClusters (PRD §10.2)."""
    items: list[tuple[str, BBox, float, bool]] = []
    for f in faces:
        # Larger and higher-confidence faces weigh more
        imp = 1.0 * (0.4 + 0.6 * f.score) * (0.5 + 3.0 * f.box.area)
        items.append((f.id, f.padded_box, imp, True))
    for o in objects:
        w = 0.6 if o.label == "person" else 0.35
        items.append((o.id, o.box, w * o.score * (0.5 + o.box.area), False))
    if not faces and saliency.box_75 is not None and saliency.confidence >= 0.20:
        items.append(("salient0", saliency.box_75, 0.5 * saliency.confidence, False))

    clusters: list[dict[str, Any]] = []
    for mid, box, imp, has_face in items:
        merged = False
        for cl in clusters:
            if _boxes_close(cl["box"], box, pad=0.04):
                cl["box"] = _union_box([cl["box"], box])
                cl["importance"] += imp
                cl["members"].append(mid)
                cl["has_face"] = cl["has_face"] or has_face
                merged = True
                break
        if not merged:
            clusters.append({"box": box, "importance": imp, "members": [mid], "has_face": has_face})

    clusters.sort(key=lambda c: (c["has_face"], c["importance"]), reverse=True)
    return [
        SubjectCluster(
            id=f"subj{idx}",
            box=c["box"],
            importance=round(float(c["importance"]), 4),
            members=c["members"],
            has_face=bool(c["has_face"]),
        )
        for idx, c in enumerate(clusters)
    ]


def _classify_archetype_and_weight(
    w: int,
    h: int,
    faces: list[FaceDetection],
    saliency: SaliencyInfo,
) -> tuple[str, float]:
    aspect = w / float(max(1, h))
    if aspect >= 2.2:
        return "panorama", 1.5
    if aspect <= 0.80:
        return "portrait", 1.15 if faces else 1.05
    if len(faces) == 1:
        return "single_face", 1.0
    if len(faces) >= 2:
        u = _union_box([f.padded_box for f in faces])
        weight = 1.3 if len(faces) >= 3 else 1.15
        if u.w > 0.78 or len(faces) >= 4:
            return "group_wide", weight
        return "group_compact", weight
    if saliency.box_75 is not None and saliency.confidence >= 0.28 and saliency.box_75.area < 0.72:
        return "salient_object", 1.0
    return "landscape", 1.0


def _hamming_hex(a: str, b: str) -> int:
    if not a or not b or len(a) != len(b):
        return 64
    return (int(a, 16) ^ int(b, 16)).bit_count()


class ImageAnalyzer:
    """Modular per-photo analyzer resolving face/saliency/object/VLM/quality slots via registry."""

    def __init__(self, config: PipelineConfig, cache: ContentCache) -> None:
        self.config = config
        self.cache = cache
        self._face_res = registry.resolve_from_config(config, "vision", "face_detector")
        self._sal_res = registry.resolve_from_config(config, "vision", "saliency_detector")
        self._obj_res = registry.resolve_from_config(config, "vision", "object_detector")
        self._vlm_res = registry.resolve_from_config(config, "vision", "vlm_grounder")
        self._qual_res = registry.resolve_from_config(config, "vision", "quality_scorer")

        self._provider_trace = {
            "face_detector": self._face_res.trace_dict(),
            "saliency_detector": self._sal_res.trace_dict(),
            "object_detector": self._obj_res.trace_dict(),
            "vlm_grounder": self._vlm_res.trace_dict(),
            "quality_scorer": self._qual_res.trace_dict(),
        }
        self._composite_id = "+".join(
            [
                self._face_res.spec.name,
                self._sal_res.spec.name,
                self._obj_res.spec.name,
                self._vlm_res.spec.name,
                self._qual_res.spec.name,
            ]
        )
        self._composite_ver = "+".join(
            [
                self._face_res.spec.version,
                self._sal_res.spec.version,
                self._obj_res.spec.version,
                self._vlm_res.spec.version,
                self._qual_res.spec.version,
            ]
        )
        self._cfg_hash = hash_params(
            {
                "face": self._face_res.params,
                "sal": self._sal_res.params,
                "obj": self._obj_res.params,
                "vlm": self._vlm_res.params,
                "qual": self._qual_res.params,
            }
        )

    def _load_bgr(self, asset: PhotoAsset) -> np.ndarray:
        src = (
            Path(asset.proxy_path)
            if asset.proxy_path and Path(asset.proxy_path).exists()
            else Path(asset.path)
        )
        with Image.open(src) as img:
            oriented = ImageOps.exif_transpose(img).convert("RGB")
            rgb = np.asarray(oriented)
        return cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)

    def analyze_asset(self, asset: PhotoAsset, *, use_cache: bool = True) -> ImageAnalysis:
        if use_cache:
            hit = self.cache.get_json_with_path(
                asset_hash=asset.sha256,
                stage="image_analysis",
                provider_id=self._composite_id,
                provider_version=self._composite_ver,
                config_hash=self._cfg_hash,
            )
            if hit is not None:
                cached, blob = hit
                asset.analysis_path = str(blob)
                return ImageAnalysis.model_validate(cached)

        bgr = self._load_bgr(asset)
        faces = self._face_res.instance.detect(bgr)
        sal_res = self._sal_res.instance.detect(bgr)
        objects = self._obj_res.instance.detect(bgr)
        vlm_objs, caption = self._vlm_res.instance.ground(
            Path(asset.proxy_path or asset.path), faces, sal_res.info
        )
        objects = list(objects) + list(vlm_objs)
        quality = self._qual_res.instance.score(bgr)

        subjects = _build_subject_clusters(faces, objects, sal_res.info)
        archetype, weight_hint = _classify_archetype_and_weight(
            asset.w, asset.h, faces, sal_res.info
        )

        analysis = ImageAnalysis(
            asset_sha256=asset.sha256,
            width=asset.w,
            height=asset.h,
            faces=faces,
            objects=objects,
            saliency=sal_res.info,
            dead_space=sal_res.dead_space,
            subjects=subjects,
            quality=quality,
            caption=caption,
            weight_hint=weight_hint,
            archetype=archetype,
            provider_trace=self._provider_trace,
        )

        if use_cache:
            blob = self.cache.put_json(
                asset_hash=asset.sha256,
                stage="image_analysis",
                provider_id=self._composite_id,
                provider_version=self._composite_ver,
                config_hash=self._cfg_hash,
                data=analysis.model_dump(mode="json"),
            )
            asset.analysis_path = str(blob)

        return analysis

    def analyze_batch(
        self,
        assets: list[PhotoAsset],
        *,
        use_cache: bool = True,
        dup_hamming_threshold: int = 8,
        known: dict[str, ImageAnalysis] | None = None,
        progress_cb: Callable[[int, int], None] | None = None,
    ) -> dict[str, ImageAnalysis]:
        """Analyze photos in order; ``progress_cb(done, total)`` is called after each one.

        ``known`` holds photos already analyzed: they are not analyzed again, only compared
        against to spot near-duplicates.
        """
        results: dict[str, ImageAnalysis] = {}
        seen_hashes: list[tuple[str, str, float]] = [  # (asset_id, phash, overall)
            (aid, a.quality.perceptual_hash, a.quality.overall) for aid, a in (known or {}).items()
        ]

        for n, asset in enumerate(assets, start=1):
            ana = self.analyze_asset(asset, use_cache=use_cache)
            if progress_cb:
                progress_cb(n, len(assets))
            ph = ana.quality.perceptual_hash
            for prev_id, prev_hash, prev_q in seen_hashes:
                if _hamming_hex(ph, prev_hash) <= dup_hamming_threshold:
                    if ana.quality.overall <= prev_q:
                        ana.quality.is_near_duplicate_of = prev_id
                        ana.weight_hint = min(ana.weight_hint, 0.8)
                    break
            seen_hashes.append((asset.id, ph, ana.quality.overall))
            results[asset.id] = ana
        return results
