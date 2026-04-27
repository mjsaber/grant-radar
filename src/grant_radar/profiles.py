import json
from pathlib import Path
from typing import Any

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


def profile_from_dict(payload: dict[str, Any]) -> ResearchProfile:
    for field_name in REQUIRED_PROFILE_FIELDS:
        require_field(payload, field_name)

    return ResearchProfile(
        profile_id=str(payload["profile_id"]),
        generated_at=str(payload["generated_at"]),
        wiki_commit=str(payload["wiki_commit"]),
        generator_version=str(payload["generator_version"]),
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
    except json.JSONDecodeError as error:
        raise ValueError(f"invalid profile JSON: {profile_path}") from error
    if not isinstance(payload, dict):
        raise ValueError("profile JSON must be an object")
    return profile_from_dict(payload)
