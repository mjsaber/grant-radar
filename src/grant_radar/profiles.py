import json
import sqlite3
from pathlib import Path
from typing import Any

from grant_radar.config import AppPaths
from grant_radar.models import ResearchProfile


REQUIRED_PROFILE_FIELDS = (
    "profile_id",
    "generated_at",
    "wiki_commit",
    "generator_version",
    "topic_terms",
    "query_families",
    "source_refs",
    "embedding_refs",
    "academic_track",
    "startup_track",
    "eligibility_refs",
    "negative_filters",
)


class ProfileNotFoundError(RuntimeError):
    pass


def require_field(payload: dict[str, Any], field_name: str) -> Any:
    if field_name not in payload:
        raise ValueError(f"missing required profile field: {field_name}")
    return payload[field_name]


def tuple_of_strings(value: Any, field_name: str) -> tuple[str, ...]:
    if not isinstance(value, list):
        raise ValueError(f"{field_name} must be a list")
    if not all(isinstance(item, str) for item in value):
        raise ValueError(f"{field_name} must contain only strings")
    return tuple(value)


def tuple_of_dicts(value: Any, field_name: str) -> tuple[dict[str, Any], ...]:
    if not isinstance(value, list):
        raise ValueError(f"{field_name} must be a list")
    if not all(isinstance(item, dict) for item in value):
        raise ValueError(f"{field_name} must contain only objects")
    return tuple(value)


def dict_field(value: Any, field_name: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ValueError(f"{field_name} must be an object")
    return value


def non_empty_string(value: Any, field_name: str) -> str:
    if not isinstance(value, str) or not value:
        raise ValueError(f"{field_name} must be a non-empty string")
    return value


def profile_from_dict(payload: dict[str, Any]) -> ResearchProfile:
    for field_name in REQUIRED_PROFILE_FIELDS:
        require_field(payload, field_name)

    return ResearchProfile(
        profile_id=non_empty_string(payload["profile_id"], "profile_id"),
        generated_at=non_empty_string(payload["generated_at"], "generated_at"),
        wiki_commit=non_empty_string(payload["wiki_commit"], "wiki_commit"),
        generator_version=non_empty_string(
            payload["generator_version"], "generator_version"
        ),
        topic_terms=tuple_of_strings(payload["topic_terms"], "topic_terms"),
        query_families=tuple_of_dicts(payload["query_families"], "query_families"),
        source_refs=tuple_of_strings(payload["source_refs"], "source_refs"),
        embedding_refs=tuple_of_strings(payload["embedding_refs"], "embedding_refs"),
        academic_track=dict_field(payload["academic_track"], "academic_track"),
        startup_track=dict_field(payload["startup_track"], "startup_track"),
        eligibility_refs=tuple_of_strings(payload["eligibility_refs"], "eligibility_refs"),
        negative_filters=tuple_of_strings(payload["negative_filters"], "negative_filters"),
    )


def load_research_profile_json(profile_path: Path) -> ResearchProfile:
    try:
        payload = json.loads(profile_path.read_text(encoding="utf-8"))
    except FileNotFoundError as error:
        raise ValueError(f"profile JSON not found: {profile_path}") from error
    except json.JSONDecodeError as error:
        raise ValueError(f"invalid profile JSON: {profile_path}") from error
    if not isinstance(payload, dict):
        raise ValueError("profile JSON must be an object")
    return profile_from_dict(payload)


def stable_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def profile_json_columns(profile: ResearchProfile) -> dict[str, str]:
    return {
        "topic_terms_json": stable_json(list(profile.topic_terms)),
        "query_families_json": stable_json(list(profile.query_families)),
        "source_refs_json": stable_json(list(profile.source_refs)),
        "embedding_refs_json": stable_json(list(profile.embedding_refs)),
        "academic_track_json": stable_json(profile.academic_track),
        "startup_track_json": stable_json(profile.startup_track),
        "eligibility_refs_json": stable_json(list(profile.eligibility_refs)),
        "negative_filters_json": stable_json(list(profile.negative_filters)),
    }


def profile_content_signature(profile: ResearchProfile) -> str:
    return stable_json(
        {
            "wiki_commit": profile.wiki_commit,
            "generator_version": profile.generator_version,
            "topic_terms": list(profile.topic_terms),
            "query_families": list(profile.query_families),
            "source_refs": list(profile.source_refs),
            "embedding_refs": list(profile.embedding_refs),
            "academic_track": profile.academic_track,
            "startup_track": profile.startup_track,
            "eligibility_refs": list(profile.eligibility_refs),
            "negative_filters": list(profile.negative_filters),
        }
    )


def profile_from_row(row: tuple[Any, ...]) -> ResearchProfile:
    return ResearchProfile(
        profile_id=row[0],
        generated_at=row[1],
        wiki_commit=row[2],
        generator_version=row[3],
        topic_terms=tuple(json.loads(row[4])),
        query_families=tuple(json.loads(row[5])),
        source_refs=tuple(json.loads(row[6])),
        embedding_refs=tuple(json.loads(row[7])),
        academic_track=json.loads(row[8]),
        startup_track=json.loads(row[9]),
        eligibility_refs=tuple(json.loads(row[10])),
        negative_filters=tuple(json.loads(row[11])),
    )


def require_research_profile(paths: AppPaths) -> ResearchProfile:
    from grant_radar.repositories import ResearchProfileRepository

    try:
        return ResearchProfileRepository(paths).get_latest()
    except (ProfileNotFoundError, sqlite3.OperationalError) as error:
        raise ProfileNotFoundError(
            "No research profile found. Run profile import with a generated profile "
            "JSON before running Grant Radar workflow."
        ) from error
