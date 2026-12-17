"""Media ingest: canonical WAV decoding with dead-air trim, EXIF photo normalization & proxies."""

from beatframe.ingest.audio import FfmpegCanonicalWavDecoder, decode_canonical_audio
from beatframe.ingest.photos import ingest_photo, ingest_photos_from_paths

__all__ = [
    "FfmpegCanonicalWavDecoder",
    "decode_canonical_audio",
    "ingest_photo",
    "ingest_photos_from_paths",
]
