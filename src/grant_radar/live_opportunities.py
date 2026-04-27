from dataclasses import dataclass, field

from grant_radar.config import AppPaths
from grant_radar.models import LiveOpportunity, OpportunityAlias, OpportunityGroup
from grant_radar.opportunity_identity import build_group_id, group_key_for_opportunity
from grant_radar.profiles import require_research_profile
from grant_radar.repositories import OpportunityGroupRepository


DEFAULT_LIVE_SOURCES = ("grants_gov", "nih_guide", "nsf_funding", "nsf_due_dates")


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


def validate_live_sources(sources: tuple[str, ...]) -> tuple[str, ...]:
    for source in sources:
        if source not in DEFAULT_LIVE_SOURCES:
            raise ValueError(f"unknown live opportunity source: {source}")
    return sources


def combine_summaries(
    profile_id: str,
    planned: tuple[str, ...],
    summaries: list[LiveFetchSummary],
) -> LiveFetchSummary:
    errors: list[str] = []
    for summary in summaries:
        errors.extend(summary.errors)
    return LiveFetchSummary(
        profile_id=profile_id,
        sources_planned=planned,
        sources_fetched=sum(summary.sources_fetched for summary in summaries),
        items_seen=sum(summary.items_seen for summary in summaries),
        raw_records_written=sum(summary.raw_records_written for summary in summaries),
        opportunities_parsed=sum(summary.opportunities_parsed for summary in summaries),
        opportunities_partial=sum(summary.opportunities_partial for summary in summaries),
        parse_errors=sum(summary.parse_errors for summary in summaries),
        groups_assigned=sum(summary.groups_assigned for summary in summaries),
        errors=tuple(errors),
    )


def run_live_opportunity_fetch(
    paths: AppPaths,
    *,
    sources: tuple[str, ...] = DEFAULT_LIVE_SOURCES,
    fetched_at: str | None = None,
    max_pages: int | None = 1,
    page_size: int = 25,
    dry_run: bool = False,
) -> LiveFetchSummary:
    selected = validate_live_sources(sources)
    profile = require_research_profile(paths)
    if dry_run:
        return LiveFetchSummary(profile_id=profile.profile_id, sources_planned=selected)

    from grant_radar.grants_gov import run_grants_gov_source
    from grant_radar.rss_live_sources import (
        NIH_GUIDE_FEED_URL,
        NSF_DUE_DATES_FEED_URL,
        NSF_FUNDING_FEED_URL,
        parse_nih_guide_item,
        parse_nsf_due_date_item,
        parse_nsf_funding_item,
        run_rss_live_source,
    )

    summaries: list[LiveFetchSummary] = []
    for source in selected:
        try:
            if source == "grants_gov":
                summaries.append(
                    run_grants_gov_source(
                        paths,
                        fetched_at=fetched_at,
                        max_pages=max_pages,
                        page_size=page_size,
                    )
                )
            elif source == "nih_guide":
                summaries.append(
                    run_rss_live_source(
                        paths,
                        source_name="nih_guide",
                        feed_url=NIH_GUIDE_FEED_URL,
                        parser=parse_nih_guide_item,
                        fetched_at=fetched_at,
                    )
                )
            elif source == "nsf_funding":
                summaries.append(
                    run_rss_live_source(
                        paths,
                        source_name="nsf_funding",
                        feed_url=NSF_FUNDING_FEED_URL,
                        parser=parse_nsf_funding_item,
                        fetched_at=fetched_at,
                    )
                )
            elif source == "nsf_due_dates":
                summaries.append(
                    run_rss_live_source(
                        paths,
                        source_name="nsf_due_dates",
                        feed_url=NSF_DUE_DATES_FEED_URL,
                        parser=parse_nsf_due_date_item,
                        fetched_at=fetched_at,
                    )
                )
        except Exception as error:
            summaries.append(
                LiveFetchSummary(
                    profile_id=profile.profile_id,
                    sources_planned=(source,),
                    errors=(f"{source}: {error}",),
                )
            )
    return combine_summaries(profile.profile_id, selected, summaries)
