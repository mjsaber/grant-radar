import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from grant_radar.config import AppPaths


@dataclass(frozen=True)
class RawPayload:
    path: Path
    content_sha256: str


def canonical_json(payload: Any) -> str:
    return json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def write_raw_payload(
    paths: AppPaths,
    source_system: str,
    fetched_at: str,
    payload: Any,
) -> RawPayload:
    if "T" not in fetched_at or not fetched_at.endswith("Z"):
        raise ValueError(
            f"fetched_at must be an ISO-8601 UTC timestamp ending with Z: {fetched_at}"
        )

    content = canonical_json(payload)
    content_sha256 = hashlib.sha256(content.encode("utf-8")).hexdigest()
    directory = paths.raw_dir / source_system / content_sha256[:2]
    directory.mkdir(parents=True, exist_ok=True)
    raw_path = directory / f"{content_sha256}.json"
    if not raw_path.exists():
        raw_path.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True),
            encoding="utf-8",
        )
    return RawPayload(path=raw_path, content_sha256=content_sha256)
