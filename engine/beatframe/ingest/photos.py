"""Photo ingest: EXIF orientation normalization, metadata extraction, SHA-256 hash, 2048px proxies."""

from __future__ import annotations

import logging
from datetime import datetime
from pathlib import Path

from PIL import ExifTags, Image, ImageOps

from beatframe.core.cache import ContentCache, file_sha256
from beatframe.schema.project import ExifInfo, PhotoAsset

try:
    import pillow_heif  # type: ignore

    pillow_heif.register_heif_opener()
except Exception:
    pass

logger = logging.getLogger(__name__)

SUPPORTED_IMAGE_EXTS = frozenset(
    {".jpg", ".jpeg", ".png", ".heic", ".heif", ".tif", ".tiff", ".webp", ".bmp"}
)

_EXIF_TAGS_BY_NAME = {v: k for k, v in ExifTags.TAGS.items()}
_TAG_ORIENTATION = _EXIF_TAGS_BY_NAME.get("Orientation", 274)
_TAG_DATETIME_ORIG = _EXIF_TAGS_BY_NAME.get("DateTimeOriginal", 36867)
_TAG_DATETIME = _EXIF_TAGS_BY_NAME.get("DateTime", 306)


def _parse_exif(img: Image.Image) -> ExifInfo:
    orientation = 1
    dt_iso: str | None = None
    try:
        exif = img.getexif()
        if exif:
            raw_orient = exif.get(_TAG_ORIENTATION)
            if isinstance(raw_orient, int):
                orientation = raw_orient
            raw_dt = exif.get(_TAG_DATETIME_ORIG) or exif.get(_TAG_DATETIME)
            if isinstance(raw_dt, str) and raw_dt.strip():
                try:
                    parsed = datetime.strptime(raw_dt.strip()[:19], "%Y:%m:%d %H:%M:%S")
                    dt_iso = parsed.isoformat()
                except ValueError:
                    dt_iso = raw_dt.strip()
    except Exception:
        pass
    return ExifInfo(datetime=dt_iso, orientation=orientation)


def ingest_photo(
    path: Path,
    asset_id: str,
    cache: ContentCache,
    proxy_long_edge: int = 2048,
) -> PhotoAsset | None:
    """Ingest a single photo, apply EXIF orientation, compute SHA-256, and build a 2048px proxy."""
    path = Path(path).resolve()
    if not path.exists() or path.suffix.lower() not in SUPPORTED_IMAGE_EXTS:
        return None

    try:
        sha = file_sha256(path)
        with Image.open(path) as raw_img:
            exif_info = _parse_exif(raw_img)
            oriented = ImageOps.exif_transpose(raw_img)
            w, h = oriented.size

            proxy_path = cache.proxies_dir / f"{sha}_{proxy_long_edge}.jpg"
            if not proxy_path.exists():
                rgb = oriented.convert("RGB")
                if max(w, h) > proxy_long_edge:
                    rgb.thumbnail((proxy_long_edge, proxy_long_edge), Image.Resampling.LANCZOS)
                tmp = proxy_path.with_suffix(".tmp.jpg")
                rgb.save(tmp, format="JPEG", quality=92, optimize=True)
                tmp.replace(proxy_path)

        return PhotoAsset(
            id=asset_id,
            path=str(path),
            filename=path.name,
            sha256=sha,
            w=w,
            h=h,
            exif=exif_info,
            proxy_path=str(proxy_path),
        )
    except Exception as exc:
        logger.warning("Skipping corrupt or unreadable photo %s: %s", path, exc)
        return None


def collect_image_paths(inputs: list[Path]) -> list[Path]:
    found: list[Path] = []
    for item in inputs:
        p = Path(item).resolve()
        if p.is_dir():
            for child in sorted(p.iterdir()):
                if child.is_file() and child.suffix.lower() in SUPPORTED_IMAGE_EXTS:
                    found.append(child)
        elif p.is_file() and p.suffix.lower() in SUPPORTED_IMAGE_EXTS:
            found.append(p)
    return found


def ingest_photos_from_paths(
    inputs: list[Path],
    cache: ContentCache,
    *,
    sort_by_exif: bool = True,
    proxy_long_edge: int = 2048,
) -> list[PhotoAsset]:
    paths = collect_image_paths(inputs)
    assets: list[PhotoAsset] = []
    for idx, p in enumerate(paths):
        asset = ingest_photo(
            p, asset_id=f"i{idx + 1:04d}", cache=cache, proxy_long_edge=proxy_long_edge
        )
        if asset is not None:
            assets.append(asset)

    if sort_by_exif:
        assets.sort(
            key=lambda a: (a.exif.datetime is None, a.exif.datetime or "", a.filename.lower())
        )
        # Re-assign stable sequential IDs after sort
        for idx, asset in enumerate(assets):
            asset.id = f"i{idx + 1:04d}"

    return assets
