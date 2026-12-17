"""Model manager: manifest loading, on-demand download, SHA-256 verification, licence inspection."""

from __future__ import annotations

import hashlib
import json
import logging
import os
from pathlib import Path
from typing import Any

import httpx

from beatframe.core.config import REPO_ROOT

logger = logging.getLogger(__name__)

MANIFEST_PATH = REPO_ROOT / "models" / "manifest.json"


def default_models_dir() -> Path:
    local_app = os.environ.get("LOCALAPPDATA")
    if local_app:
        return Path(local_app) / "BeatFrame" / "models"
    return Path.home() / ".cache" / "beatframe" / "models"


class ModelManager:
    def __init__(
        self,
        manifest_path: Path | None = None,
        models_dir: Path | None = None,
    ) -> None:
        self.manifest_path = manifest_path or MANIFEST_PATH
        self.models_dir = (models_dir or default_models_dir()).resolve()
        self.models_dir.mkdir(parents=True, exist_ok=True)
        self._manifest = self._load_manifest()

    def _load_manifest(self) -> dict[str, Any]:
        if not self.manifest_path.exists():
            return {"models": {}}
        return json.loads(self.manifest_path.read_text(encoding="utf-8"))

    def list_models(self) -> list[dict[str, Any]]:
        result = []
        for model_id, meta in self._manifest.get("models", {}).items():
            local_path = self.models_dir / meta["filename"]
            result.append(
                {
                    "id": model_id,
                    "filename": meta["filename"],
                    "licence": meta.get("licence", "unknown"),
                    "tier": meta.get("tier", "full"),
                    "slot": meta.get("slot", ""),
                    "size_bytes": meta.get("size_bytes", 0),
                    "downloaded": local_path.exists(),
                    "local_path": str(local_path),
                }
            )
        return result

    def get_local_path(self, model_id: str) -> Path | None:
        meta = self._manifest.get("models", {}).get(model_id)
        if not meta:
            return None
        path = self.models_dir / meta["filename"]
        return path if path.exists() else None

    def ensure_model(self, model_id: str, allow_download: bool = True) -> Path | None:
        """Return verified local model path, downloading if permitted and missing."""
        meta = self._manifest.get("models", {}).get(model_id)
        if not meta:
            return None
        target = self.models_dir / meta["filename"]
        if target.exists():
            if self._verify_checksum(target, meta.get("sha256")):
                return target
            logger.warning("Checksum mismatch for %s; re-downloading", model_id)
            target.unlink(missing_ok=True)

        if not allow_download:
            return None

        url = meta.get("url")
        if not url:
            return None

        tmp = target.with_suffix(target.suffix + ".part")
        try:
            logger.info("Downloading model %s from %s", model_id, url)
            with httpx.stream("GET", url, follow_redirects=True, timeout=60.0) as resp:
                resp.raise_for_status()
                with tmp.open("wb") as fh:
                    for chunk in resp.iter_bytes(chunk_size=65536):
                        fh.write(chunk)
            if not self._verify_checksum(tmp, meta.get("sha256")):
                tmp.unlink(missing_ok=True)
                raise ValueError(f"Checksum mismatch after downloading {model_id}")
            tmp.replace(target)
            return target
        except Exception as exc:
            tmp.unlink(missing_ok=True)
            logger.warning("Could not download model %s: %s", model_id, exc)
            return None

    @staticmethod
    def _verify_checksum(path: Path, expected_sha256: str | None) -> bool:
        if not expected_sha256:
            return path.stat().st_size > 0
        h = hashlib.sha256()
        with path.open("rb") as fh:
            for chunk in iter(lambda: fh.read(1024 * 1024), b""):
                h.update(chunk)
        return h.hexdigest().lower() == expected_sha256.lower()
