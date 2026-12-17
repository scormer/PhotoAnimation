"""Content-addressed SQLite + filesystem stage cache.

Cache key = (asset_sha256, stage, provider_id, provider_version, config_hash).
Switching an AI model or algorithm parameter invalidates ONLY that stage and downstream stages.
"""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import time
from pathlib import Path
from typing import Any


def default_cache_dir() -> Path:
    local_app = os.environ.get("LOCALAPPDATA")
    if local_app:
        return Path(local_app) / "BeatFrame" / "cache"
    return Path.home() / ".cache" / "beatframe"


def file_sha256(path: Path, chunk_size: int = 1024 * 1024) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            chunk = fh.read(chunk_size)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


class ContentCache:
    """SQLite-indexed JSON/binary artifact cache keyed by input hash + provider metadata."""

    def __init__(self, root: Path | None = None) -> None:
        self.root = (root or default_cache_dir()).resolve()
        self.blobs_dir = self.root / "blobs"
        self.proxies_dir = self.root / "proxies"
        self.audio_dir = self.root / "audio"
        self.root.mkdir(parents=True, exist_ok=True)
        self.blobs_dir.mkdir(parents=True, exist_ok=True)
        self.proxies_dir.mkdir(parents=True, exist_ok=True)
        self.audio_dir.mkdir(parents=True, exist_ok=True)
        self.db_path = self.root / "index.sqlite3"
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=15.0)
        conn.execute("PRAGMA journal_mode=WAL;")
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS stage_cache (
                    cache_key TEXT PRIMARY KEY,
                    asset_hash TEXT NOT NULL,
                    stage TEXT NOT NULL,
                    provider_id TEXT NOT NULL,
                    provider_version TEXT NOT NULL,
                    config_hash TEXT NOT NULL,
                    blob_path TEXT NOT NULL,
                    created_at REAL NOT NULL
                )
                """
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_stage_asset ON stage_cache(asset_hash, stage)"
            )

    @staticmethod
    def make_key(
        asset_hash: str,
        stage: str,
        provider_id: str,
        provider_version: str,
        config_hash: str,
    ) -> str:
        raw = f"{asset_hash}|{stage}|{provider_id}|{provider_version}|{config_hash}"
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()

    def get_json_with_path(
        self,
        *,
        asset_hash: str,
        stage: str,
        provider_id: str,
        provider_version: str,
        config_hash: str,
    ) -> tuple[dict[str, Any], Path] | None:
        key = self.make_key(asset_hash, stage, provider_id, provider_version, config_hash)
        with self._connect() as conn:
            row = conn.execute(
                "SELECT blob_path FROM stage_cache WHERE cache_key = ?", (key,)
            ).fetchone()
        if not row:
            return None
        blob = Path(row[0])
        if not blob.exists():
            return None
        try:
            return json.loads(blob.read_text(encoding="utf-8")), blob
        except Exception:
            return None

    def get_json(
        self,
        *,
        asset_hash: str,
        stage: str,
        provider_id: str,
        provider_version: str,
        config_hash: str,
    ) -> dict[str, Any] | None:
        hit = self.get_json_with_path(
            asset_hash=asset_hash,
            stage=stage,
            provider_id=provider_id,
            provider_version=provider_version,
            config_hash=config_hash,
        )
        return hit[0] if hit is not None else None

    def put_json(
        self,
        *,
        asset_hash: str,
        stage: str,
        provider_id: str,
        provider_version: str,
        config_hash: str,
        data: dict[str, Any],
    ) -> Path:
        key = self.make_key(asset_hash, stage, provider_id, provider_version, config_hash)
        subdir = self.blobs_dir / stage
        subdir.mkdir(parents=True, exist_ok=True)
        blob_path = subdir / f"{key}.json"
        blob_path.write_text(json.dumps(data, separators=(",", ":")), encoding="utf-8")
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO stage_cache
                (cache_key, asset_hash, stage, provider_id, provider_version, config_hash, blob_path, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    key,
                    asset_hash,
                    stage,
                    provider_id,
                    provider_version,
                    config_hash,
                    str(blob_path),
                    time.time(),
                ),
            )
        return blob_path

    def stats(self) -> dict[str, Any]:
        with self._connect() as conn:
            rows = conn.execute("SELECT stage, COUNT(*) FROM stage_cache GROUP BY stage").fetchall()
        return {"root": str(self.root), "entries_by_stage": {r[0]: r[1] for r in rows}}
