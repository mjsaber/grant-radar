import hashlib
from dataclasses import dataclass
from pathlib import Path

from grant_radar.config import AppPaths
from grant_radar.time_utils import validate_utc_timestamp


@dataclass(frozen=True)
class RawPayload:
    path: Path
    content_sha256: str
    content_type: str


CONTENT_TYPE_EXTENSIONS = {
    "application/json": ".json",
    "application/rss+xml": ".xml",
    "application/xml": ".xml",
    "text/xml": ".xml",
    "text/html": ".html",
}


def extension_for_content_type(content_type: str) -> str:
    return CONTENT_TYPE_EXTENSIONS.get(content_type.lower(), ".bin")


def write_raw_payload(
    paths: AppPaths,
    source_system: str,
    fetched_at: str,
    payload_bytes: bytes,
    content_type: str,
) -> RawPayload:
    validate_utc_timestamp(fetched_at)

    content_sha256 = hashlib.sha256(payload_bytes).hexdigest()
    directory = paths.raw_dir / source_system / content_sha256[:2]
    directory.mkdir(parents=True, exist_ok=True)
    raw_path = directory / f"{content_sha256}{extension_for_content_type(content_type)}"
    if not raw_path.exists():
        raw_path.write_bytes(payload_bytes)
    return RawPayload(
        path=raw_path,
        content_sha256=content_sha256,
        content_type=content_type,
    )
