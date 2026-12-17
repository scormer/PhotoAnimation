"""Project bundle: save / open a whole editing session as a ``<Name>.beatframe`` folder.

Layout (format ``beatframe.bundle/1``)::

    MyTrip.beatframe/
      bundle.json        manifest: format, save time, media paths (absolute + relative to bundle)
      project.json       ProjectDocument: timeline, locked edits, style, song range, music_map,
                         fit report, pipeline_config (the session's live engine config)
      analyses.json      {asset_id: ImageAnalysis}: faces / saliency / quality / VLM results
      history.json.xz    undo/redo stack (deduplicated snapshots, LZMA-compressed)

Media (photos, song) is referenced, not copied. On open, a path that no longer exists is looked
up relative to the bundle (so a folder moved together with its photos still opens), and anything
still missing is reported back rather than failing the open.
"""

from __future__ import annotations

import datetime as _dt
import json
import lzma
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from beatframe.core.commands import CommandHistory, HistoryEntry
from beatframe.core.config import PipelineConfig
from beatframe.schema.project import ProjectDocument
from beatframe.schema.vision import ImageAnalysis

BUNDLE_FORMAT = "beatframe.bundle/1"
_FORMAT_MAJOR = 1
BUNDLE_SUFFIX = ".beatframe"
MANIFEST = "bundle.json"
PROJECT_FILE = "project.json"
ANALYSES_FILE = "analyses.json"
HISTORY_FILE = "history.json.xz"
#: Undo steps kept in a saved bundle (the in-memory stack may hold more).
MAX_SAVED_HISTORY = 100


class BundleError(ValueError):
    """The path is not a usable project bundle (or saving there would clobber other files)."""


@dataclass
class LoadedBundle:
    path: Path
    project: ProjectDocument
    analyses: dict[str, ImageAnalysis]
    config: PipelineConfig
    history: CommandHistory
    #: Media files that could not be found (absolute paths as saved).
    missing_media: list[str] = field(default_factory=list)
    #: Media found relative to the bundle and re-pointed there.
    relinked_media: list[str] = field(default_factory=list)


def normalize_bundle_path(path: str | Path) -> Path:
    """Accept a bundle folder, a file inside it (e.g. project.json), or a bare name to save to."""
    p = Path(path).expanduser()
    if p.is_file() or p.name in (PROJECT_FILE, MANIFEST):
        p = p.parent
    if p.suffix.lower() != BUNDLE_SUFFIX and not (p / PROJECT_FILE).exists():
        p = p.with_name(p.name + BUNDLE_SUFFIX)
    return p.resolve()


def is_bundle(path: Path) -> bool:
    return (path / PROJECT_FILE).is_file()


def _rel(target: str, base: Path) -> str | None:
    try:
        return os.path.relpath(target, base)
    except ValueError:  # different drive on Windows
        return None


def _write_atomic(path: Path, data: bytes) -> None:
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(data)
    os.replace(tmp, path)


def _dump_json(obj: Any) -> bytes:
    return json.dumps(obj, indent=2, ensure_ascii=False).encode("utf-8")


# ---------------------------------------------------------------- history (de)serialisation


def _history_to_blob(history: CommandHistory) -> bytes:
    """Snapshots are stored once in a pool (consecutive entries share before/after states)."""
    undo = history._undo[-MAX_SAVED_HISTORY:]
    redo = history._redo[-MAX_SAVED_HISTORY:]
    pool: list[str] = []
    index: dict[str, int] = {}

    def ref(snapshot: str) -> int:
        if snapshot not in index:
            index[snapshot] = len(pool)
            pool.append(snapshot)
        return index[snapshot]

    def enc(entries: list[HistoryEntry]) -> list[dict[str, Any]]:
        return [
            {"label": e.label, "before": ref(e.before_json), "after": ref(e.after_json)}
            for e in entries
        ]

    payload = {"undo": enc(undo), "redo": enc(redo), "snapshots": pool}
    return lzma.compress(json.dumps(payload, separators=(",", ":")).encode("utf-8"))


def _history_from_blob(blob: bytes) -> CommandHistory:
    data = json.loads(lzma.decompress(blob).decode("utf-8"))
    pool: list[str] = data["snapshots"]

    def dec(entries: list[dict[str, Any]]) -> list[HistoryEntry]:
        return [HistoryEntry(e["label"], pool[e["before"]], pool[e["after"]]) for e in entries]

    hist = CommandHistory()
    hist._undo = dec(data.get("undo", []))
    hist._redo = dec(data.get("redo", []))
    return hist


# ---------------------------------------------------------------- save / load


def save_bundle(
    path: str | Path,
    project: ProjectDocument,
    analyses: dict[str, ImageAnalysis],
    config: PipelineConfig,
    history: CommandHistory | None = None,
) -> Path:
    """Write the session to ``path`` (a ``.beatframe`` folder). Returns the bundle folder."""
    bundle = normalize_bundle_path(path)
    if bundle.exists():
        if not bundle.is_dir():
            raise BundleError(f"{bundle} exists and is not a folder")
        if any(bundle.iterdir()) and not is_bundle(bundle):
            raise BundleError(
                f"{bundle} already contains other files; choose a new name or an existing project"
            )
    bundle.mkdir(parents=True, exist_ok=True)

    doc = project.model_copy(deep=True)
    # The session config is the truth (replan may have switched profile/providers)
    doc.pipeline_config = config.model_dump(mode="json")

    media: dict[str, Any] = {
        "photos": {
            aid: {"path": a.path, "rel": _rel(a.path, bundle)} for aid, a in doc.assets.items()
        },
        "music": [{"src": m.src, "rel": _rel(m.src, bundle)} for m in doc.music],
    }
    manifest = {
        "format": BUNDLE_FORMAT,
        "project_schema": doc.schema_id,
        "name": doc.name,
        "saved_at": _dt.datetime.now(_dt.UTC).isoformat(timespec="seconds"),
        "media": media,
    }

    _write_atomic(
        bundle / PROJECT_FILE, doc.model_dump_json(indent=2, by_alias=True).encode("utf-8")
    )
    _write_atomic(
        bundle / ANALYSES_FILE,
        _dump_json({k: v.model_dump(mode="json") for k, v in analyses.items()}),
    )
    if history is not None and (history.can_undo or history.can_redo):
        _write_atomic(bundle / HISTORY_FILE, _history_to_blob(history))
    else:
        (bundle / HISTORY_FILE).unlink(missing_ok=True)
    # Manifest last: its presence/timestamp marks a complete save
    _write_atomic(bundle / MANIFEST, _dump_json(manifest))
    return bundle


def load_bundle(path: str | Path) -> LoadedBundle:
    """Read a bundle back. Does NOT re-plan: the timeline comes back exactly as saved."""
    bundle = normalize_bundle_path(path)
    if not is_bundle(bundle):
        raise BundleError(f"{bundle} is not a BeatFrame project (no {PROJECT_FILE})")

    manifest: dict[str, Any] = {}
    if (bundle / MANIFEST).is_file():
        manifest = json.loads((bundle / MANIFEST).read_text(encoding="utf-8"))
        fmt = str(manifest.get("format", BUNDLE_FORMAT))
        kind, _, ver = fmt.partition("/")
        if kind != BUNDLE_FORMAT.split("/")[0] or not ver.isdigit() or int(ver) > _FORMAT_MAJOR:
            raise BundleError(
                f"Unsupported project format {fmt!r} (this app reads {BUNDLE_FORMAT})"
            )

    project = ProjectDocument.model_validate_json(
        (bundle / PROJECT_FILE).read_text(encoding="utf-8")
    )
    config = (
        PipelineConfig.model_validate(project.pipeline_config)
        if project.pipeline_config
        else PipelineConfig()
    )

    analyses: dict[str, ImageAnalysis] = {}
    if (bundle / ANALYSES_FILE).is_file():
        raw = json.loads((bundle / ANALYSES_FILE).read_text(encoding="utf-8"))
        analyses = {
            k: ImageAnalysis.model_validate(v) for k, v in raw.items() if k in project.assets
        }

    history = CommandHistory()
    if (bundle / HISTORY_FILE).is_file():
        try:
            history = _history_from_blob((bundle / HISTORY_FILE).read_bytes())
        except (lzma.LZMAError, ValueError, KeyError, IndexError):
            history = CommandHistory()  # history is a convenience; never block opening

    # ---- relink media
    saved_media = manifest.get("media", {})
    photo_rel = {k: v.get("rel") for k, v in saved_media.get("photos", {}).items()}
    music_rel = [m.get("rel") for m in saved_media.get("music", [])]
    missing: list[str] = []
    relinked: list[str] = []

    def locate(abs_path: str, rel: str | None) -> str | None:
        if Path(abs_path).exists():
            return abs_path
        if rel:
            cand = (bundle / rel).resolve()
            if cand.exists():
                return str(cand)
        return None

    for aid, asset in project.assets.items():
        found = locate(asset.path, photo_rel.get(aid))
        if found is None:
            missing.append(asset.path)
        elif found != asset.path:
            relinked.append(found)
            asset.path = found
    for i, track in enumerate(project.music):
        found = locate(track.src, music_rel[i] if i < len(music_rel) else None)
        if found is None:
            if not Path(track.wav).exists():
                missing.append(track.src)
        elif found != track.src:
            relinked.append(found)
            track.src = found

    return LoadedBundle(
        path=bundle,
        project=project,
        analyses=analyses,
        config=config,
        history=history,
        missing_media=missing,
        relinked_media=relinked,
    )
