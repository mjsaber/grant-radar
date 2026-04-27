from dataclasses import dataclass, field

from grant_radar.config import AppPaths
from grant_radar.models import LiveOpportunity, OpportunityAlias, OpportunityGroup
from grant_radar.opportunity_identity import build_group_id, group_key_for_opportunity
from grant_radar.repositories import OpportunityGroupRepository


@dataclass(frozen=True)
class LiveFetchSummary:
    profile_id: str
    sources_planned: tuple[str, ...]
    sources_fetched: int = 0
    items_seen: int = 0
    raw_records_written: int = 0
    opportunities_parsed: int = 0
    opportunities_partial: int = 0
    parse_errors: int = 0
    groups_assigned: int = 0
    errors: tuple[str, ...] = field(default_factory=tuple)


def assign_group_for_opportunity(
    paths: AppPaths,
    live_opportunity_id: int,
    opportunity: LiveOpportunity,
) -> str:
    key = group_key_for_opportunity(opportunity)
    group_id = build_group_id(key.canonical_key)
    repository = OpportunityGroupRepository(paths)
    stored_group_id = repository.upsert_group(
        OpportunityGroup(
            group_id=group_id,
            canonical_key=key.canonical_key,
            canonical_opportunity_number=key.canonical_opportunity_number,
            agency=opportunity.agency,
            title=opportunity.title,
            status=opportunity.status,
        )
    )
    repository.upsert_alias(
        OpportunityAlias(
            group_id=stored_group_id,
            live_opportunity_id=live_opportunity_id,
            source_system=opportunity.source_system,
            source_record_id=opportunity.source_record_id,
            match_basis=key.match_basis,
            confidence=key.confidence,
        )
    )
    return stored_group_id
