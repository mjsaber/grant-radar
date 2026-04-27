from dataclasses import dataclass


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
    source_status: str
    content_sha256: str


@dataclass(frozen=True)
class ScoreWeights:
    version_id: str
    scientific_fit_weight: float
    historical_precedent_weight: float
    eligibility_mechanism_weight: float
    strategic_value_weight: float
    deadline_effort_weight: float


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
    track: str
    agencies: tuple[str, ...]
    mechanisms: tuple[str, ...]
    condition: str
    outcome: str
    severity: str
    official_policy_url: str
    manual_confirmation_required: bool
