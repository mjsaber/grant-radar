from dataclasses import dataclass
from typing import Any, Literal

from grant_radar.time_utils import validate_utc_timestamp


SourceStatus = Literal["fetched", "parsed", "partial", "parse_error"]
ParseStatus = Literal["parsed", "partial", "parse_error"]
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
class HistoricalAward:
    raw_record_id: int
    source_system: str
    source_record_id: str
    official_url: str
    title: str
    abstract: str | None
    agency: str | None
    institute_or_division: str | None
    program: str | None
    mechanism_or_award_type: str | None
    opportunity_number: str | None
    study_section: str | None
    program_officers_json: tuple[str, ...]
    pi_names_json: tuple[str, ...]
    awardee: str | None
    start_date: str | None
    end_date: str | None
    fiscal_year: int | None
    amount: float | None
    parsed_fields_hash: str
    parser_version: str
    parse_status: ParseStatus
    parse_notes: str | None

    def __post_init__(self) -> None:
        if self.raw_record_id < 0:
            raise ValueError("raw_record_id must be non-negative")
        if not self.source_system:
            raise ValueError("source_system is required")
        if not self.source_record_id:
            raise ValueError("source_record_id is required")
        if not self.official_url.startswith(("http://", "https://")):
            raise ValueError(f"official_url must be an HTTP URL: {self.official_url}")
        if not self.title:
            raise ValueError("title is required")
        if self.parse_status not in ("parsed", "partial", "parse_error"):
            raise ValueError(f"invalid parse_status: {self.parse_status}")
        if len(self.parsed_fields_hash) != 64:
            raise ValueError("parsed_fields_hash must be a SHA-256 hex digest")
        if not self.parser_version:
            raise ValueError("parser_version is required")


@dataclass(frozen=True)
class FundingPath:
    path_id: str
    query_family: str
    agency: str | None
    institute_or_division: str | None
    program: str | None
    mechanism: str | None
    opportunity_numbers_json: tuple[str, ...]
    study_sections_json: tuple[str, ...]
    program_officers_json: tuple[str, ...]
    keywords_json: tuple[str, ...]
    supporting_award_ids_json: tuple[str, ...]
    precedent_strength_score: float
    path_miner_version: str
    generated_at: str

    def __post_init__(self) -> None:
        validate_utc_timestamp(self.generated_at)
        if not self.path_id:
            raise ValueError("path_id is required")
        if not self.query_family:
            raise ValueError("query_family is required")
        if not self.supporting_award_ids_json:
            raise ValueError("supporting_award_ids_json is required")
        if self.precedent_strength_score < 0 or self.precedent_strength_score > 100:
            raise ValueError("precedent_strength_score must be between 0 and 100")
        if not self.path_miner_version:
            raise ValueError("path_miner_version is required")


@dataclass(frozen=True)
class LiveOpportunity:
    raw_record_id: int
    source_system: str
    source_record_id: str
    official_url: str
    title: str
    synopsis: str | None
    agency: str | None
    mechanism: str | None
    applicant_types_json: tuple[str, ...]
    eligibility_text: str | None
    posted_date: str | None
    close_date: str | None
    status: str
    parsed_fields_hash: str
    parser_version: str
    parse_status: ParseStatus
    parse_notes: str | None

    def __post_init__(self) -> None:
        if self.raw_record_id < 0:
            raise ValueError("raw_record_id must be non-negative")
        if not self.source_system:
            raise ValueError("source_system is required")
        if not self.source_record_id:
            raise ValueError("source_record_id is required")
        if not self.official_url.startswith(("http://", "https://")):
            raise ValueError(f"official_url must be an HTTP URL: {self.official_url}")
        if not self.title:
            raise ValueError("title is required")
        if not self.status:
            raise ValueError("status is required")
        if len(self.parsed_fields_hash) != 64:
            raise ValueError("parsed_fields_hash must be a SHA-256 hex digest")
        if not self.parser_version:
            raise ValueError("parser_version is required")
        if self.parse_status not in ("parsed", "partial", "parse_error"):
            raise ValueError(f"invalid parse_status: {self.parse_status}")


@dataclass(frozen=True)
class OpportunityGroup:
    group_id: str
    canonical_key: str
    canonical_opportunity_number: str | None
    agency: str | None
    title: str
    status: str

    def __post_init__(self) -> None:
        if not self.group_id:
            raise ValueError("group_id is required")
        if not self.canonical_key:
            raise ValueError("canonical_key is required")
        if not self.title:
            raise ValueError("title is required")
        if not self.status:
            raise ValueError("status is required")


@dataclass(frozen=True)
class OpportunityAlias:
    group_id: str
    live_opportunity_id: int
    source_system: str
    source_record_id: str
    match_basis: str
    confidence: float

    def __post_init__(self) -> None:
        if not self.group_id:
            raise ValueError("group_id is required")
        if self.live_opportunity_id < 1:
            raise ValueError("live_opportunity_id must be positive")
        if not self.source_system:
            raise ValueError("source_system is required")
        if not self.source_record_id:
            raise ValueError("source_record_id is required")
        if self.match_basis not in (
            "opportunity_number",
            "source_number",
            "canonical_url",
            "title_close_date",
        ):
            raise ValueError(f"invalid match_basis: {self.match_basis}")
        if self.confidence < 0 or self.confidence > 1:
            raise ValueError("confidence must be between 0 and 1")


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
class MatchDossier:
    opportunity_id: int
    profile_id: str
    score_weight_version_id: str
    track: Track
    bucket: str
    total_score: float
    scientific_fit_score: float
    historical_precedent_score: float
    eligibility_mechanism_score: float
    strategic_value_score: float
    deadline_effort_score: float
    risk_penalty: float
    confidence_score: float
    matched_funding_paths_json: tuple[Any, ...]
    matched_deer_sources_json: tuple[str, ...]
    precedent_award_links_json: tuple[str, ...]
    official_opportunity_link: str
    raw_payload_link: str
    applied_rule_versions_json: tuple[str, ...]
    scoring_engine_version: str
    eligibility_caveats_json: tuple[str, ...]
    why_fit_summary: str
    why_not_summary: str
    recommended_next_action: str
    generated_at: str

    def __post_init__(self) -> None:
        validate_utc_timestamp(self.generated_at)
        if self.opportunity_id < 1:
            raise ValueError("opportunity_id must be positive")
        if not self.profile_id:
            raise ValueError("profile_id is required")
        if not self.score_weight_version_id:
            raise ValueError("score_weight_version_id is required")
        if self.track not in ("academic", "startup"):
            raise ValueError(f"invalid track: {self.track}")
        if self.bucket not in ("Apply now", "Watch", "Ignore"):
            raise ValueError(f"invalid bucket: {self.bucket}")
        for field_name, value in (
            ("total_score", self.total_score),
            ("scientific_fit_score", self.scientific_fit_score),
            ("historical_precedent_score", self.historical_precedent_score),
            ("eligibility_mechanism_score", self.eligibility_mechanism_score),
            ("strategic_value_score", self.strategic_value_score),
            ("deadline_effort_score", self.deadline_effort_score),
            ("confidence_score", self.confidence_score),
        ):
            if value < 0 or value > 100:
                raise ValueError(f"{field_name} must be between 0 and 100")
        if self.risk_penalty < 0:
            raise ValueError("risk_penalty must be non-negative")
        if not self.official_opportunity_link.startswith(("http://", "https://")):
            raise ValueError("official_opportunity_link must be an HTTP URL")
        if not self.raw_payload_link:
            raise ValueError("raw_payload_link is required")
        if not self.scoring_engine_version:
            raise ValueError("scoring_engine_version is required")
        if not self.why_fit_summary:
            raise ValueError("why_fit_summary is required")
        if not self.why_not_summary:
            raise ValueError("why_not_summary is required")
        if not self.recommended_next_action:
            raise ValueError("recommended_next_action is required")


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
