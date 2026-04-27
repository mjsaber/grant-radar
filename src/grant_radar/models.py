from dataclasses import dataclass
from typing import Any, Literal

from grant_radar.time_utils import validate_utc_timestamp


SourceStatus = Literal["fetched", "parsed", "partial", "parse_error"]
Track = Literal["academic", "startup"]
RuleSeverity = Literal["caveat", "block_apply_now", "hard_block"]


@dataclass(frozen=True)
class RawRecord:
    source_system: str
    source_record_id: str
    official_url: str
    fetched_at: str
    retrieval_query: str
    raw_payload_path: str
    parsed_fields_hash: str | None
    parser_version: str | None
    source_status: SourceStatus
    content_sha256: str

    def __post_init__(self) -> None:
        validate_utc_timestamp(self.fetched_at)
        if self.source_status not in ("fetched", "parsed", "partial", "parse_error"):
            raise ValueError(f"invalid source_status: {self.source_status}")
        if not self.official_url.startswith(("http://", "https://")):
            raise ValueError(f"official_url must be an HTTP URL: {self.official_url}")


@dataclass(frozen=True)
class ScoreWeights:
    version_id: str
    scientific_fit_weight: float
    historical_precedent_weight: float
    eligibility_mechanism_weight: float
    strategic_value_weight: float
    deadline_effort_weight: float

    def __post_init__(self) -> None:
        total = (
            self.scientific_fit_weight
            + self.historical_precedent_weight
            + self.eligibility_mechanism_weight
            + self.strategic_value_weight
            + self.deadline_effort_weight
        )
        if abs(total - 1.0) > 0.000001:
            raise ValueError(f"score weights must sum to 1.0, got {total}")


@dataclass(frozen=True)
class ScoreBreakdown:
    scientific_fit_score: float
    historical_precedent_score: float
    eligibility_mechanism_score: float
    strategic_value_score: float
    deadline_effort_score: float
    risk_penalty: float
    confidence_score: float

    def total_score(self, weights: ScoreWeights) -> float:
        weighted = (
            self.scientific_fit_score * weights.scientific_fit_weight
            + self.historical_precedent_score * weights.historical_precedent_weight
            + self.eligibility_mechanism_score * weights.eligibility_mechanism_weight
            + self.strategic_value_score * weights.strategic_value_weight
            + self.deadline_effort_score * weights.deadline_effort_weight
        )
        return round(max(0.0, weighted - self.risk_penalty), 2)


@dataclass(frozen=True)
class EligibilityRule:
    rule_id: str
    rule_version: str
    track: Track
    agencies: tuple[str, ...]
    mechanisms: tuple[str, ...]
    condition: str
    outcome: str
    severity: RuleSeverity
    official_policy_url: str
    manual_confirmation_required: bool

    def __post_init__(self) -> None:
        if self.track not in ("academic", "startup"):
            raise ValueError(f"invalid eligibility track: {self.track}")
        if self.severity not in ("caveat", "block_apply_now", "hard_block"):
            raise ValueError(f"invalid eligibility severity: {self.severity}")
        if not self.agencies:
            raise ValueError("eligibility rule must target at least one agency")
        if not self.mechanisms:
            raise ValueError("eligibility rule must target at least one mechanism")


@dataclass(frozen=True)
class ResearchProfile:
    profile_id: str
    generated_at: str
    wiki_commit: str
    generator_version: str
    topic_terms: tuple[str, ...]
    query_families: tuple[dict[str, Any], ...]
    source_refs: tuple[str, ...]
    embedding_refs: tuple[str, ...]
    academic_track: dict[str, Any]
    startup_track: dict[str, Any]
    eligibility_refs: tuple[str, ...]
    negative_filters: tuple[str, ...]

    def __post_init__(self) -> None:
        validate_utc_timestamp(self.generated_at)
        if not isinstance(self.profile_id, str) or not self.profile_id:
            raise ValueError("profile_id is required")
        if not isinstance(self.wiki_commit, str) or not self.wiki_commit:
            raise ValueError("wiki_commit is required")
        if not isinstance(self.generator_version, str) or not self.generator_version:
            raise ValueError("generator_version is required")
        if not self.source_refs:
            raise ValueError("at least one source_ref is required")
