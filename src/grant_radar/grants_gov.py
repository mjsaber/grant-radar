import dataclasses
from dataclasses import dataclass
from datetime import UTC, datetime
import hashlib
import json
from typing import Any
from urllib.request import Request, urlopen

from grant_radar.config import AppPaths
from grant_radar.live_opportunities import LiveFetchSummary, assign_group_for_opportunity
from grant_radar.models import LiveOpportunity, RawRecord
from grant_radar.profiles import require_research_profile, stable_json
from grant_radar.raw_store import write_raw_payload
from grant_radar.repositories import LiveOpportunityRepository, RawRecordRepository


GRANTS_GOV_SEARCH_URL = "https://api.grants.gov/v1/api/search2"
GRANTS_GOV_PARSER_VERSION = "grants-gov:v1"


@dataclass(frozen=True)
class GrantsGovPlannedQuery:
    query_family_name: str
    payload: dict[str, Any]


class GrantsGovQueryBuilder:
    def __init__(self, page_size: int = 25):
        self.page_size = page_size

    def build(self, profile) -> list[GrantsGovPlannedQuery]:
        planned = []
        families = profile.query_families or ({"name": "topic_terms"},)
        for index, family in enumerate(families):
            terms = tuple(family.get("terms", ())) or profile.topic_terms
            keyword = " OR ".join(str(term) for term in terms if str(term).strip())
            if not keyword:
                continue
            planned.append(
                GrantsGovPlannedQuery(
                    query_family_name=str(family.get("name") or f"query_family_{index}"),
                    payload={
                        "keyword": keyword,
                        "oppStatuses": "forecasted|posted",
                        "rows": self.page_size,
                        "startRecordNum": 0,
                    },
                )
            )
        return planned

    def page_for(
        self, planned_query: GrantsGovPlannedQuery, start_record_num: int
    ) -> GrantsGovPlannedQuery:
        payload = json.loads(stable_json(planned_query.payload))
        payload["startRecordNum"] = start_record_num
        return dataclasses.replace(planned_query, payload=payload)


class GrantsGovClient:
    def __init__(
        self,
        endpoint: str = GRANTS_GOV_SEARCH_URL,
        user_agent: str = "grant-radar/0.1",
        timeout_seconds: int = 30,
    ):
        self.endpoint = endpoint
        self.user_agent = user_agent
        self.timeout_seconds = timeout_seconds

    def search(self, payload: dict[str, Any]) -> dict[str, Any]:
        request = Request(
            self.endpoint,
            data=stable_json(payload).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "User-Agent": self.user_agent,
            },
            method="POST",
        )
        with urlopen(request, timeout=self.timeout_seconds) as response:
            return json.loads(response.read().decode("utf-8"))


def utc_now_timestamp() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def relative_raw_path(paths: AppPaths, raw_path) -> str:
    try:
        return raw_path.relative_to(paths.repo_root).as_posix()
    except ValueError:
        return raw_path.as_posix()


def grants_gov_detail_url(record_id: str) -> str:
    return f"https://www.grants.gov/search-results-detail/{record_id}"


def parse_mmddyyyy(value: str | None) -> str | None:
    if not value:
        return None
    try:
        return datetime.strptime(value, "%m/%d/%Y").date().isoformat()
    except ValueError:
        return None


def normalize_grants_gov_agency(value: str | None, agency_code: str | None) -> str | None:
    combined = " ".join(part for part in (value, agency_code) if part).upper()
    if "NIH" in combined or "NATIONAL INSTITUTES OF HEALTH" in combined:
        return "NIH"
    if "NSF" in combined or "NATIONAL SCIENCE FOUNDATION" in combined:
        return "NSF"
    return value


class GrantsGovParser:
    def parse_hit(self, hit: dict[str, Any], raw_record_id: int) -> LiveOpportunity:
        source_record_id = str(hit.get("id") or "").strip()
        title = str(hit.get("title") or "").strip()
        if not source_record_id:
            raise ValueError("Grants.gov hit missing id")
        if not title:
            raise ValueError("Grants.gov hit missing title")

        parsed_payload = {
            "source_record_id": source_record_id,
            "number": hit.get("number"),
            "title": title,
            "agency": hit.get("agency"),
            "agencyCode": hit.get("agencyCode"),
            "openDate": hit.get("openDate"),
            "closeDate": hit.get("closeDate"),
            "oppStatus": hit.get("oppStatus"),
            "docType": hit.get("docType"),
            "cfdaList": hit.get("cfdaList"),
        }
        digest = hashlib.sha256(stable_json(parsed_payload).encode("utf-8")).hexdigest()
        return LiveOpportunity(
            raw_record_id=raw_record_id,
            source_system="grants_gov",
            source_record_id=source_record_id,
            official_url=grants_gov_detail_url(source_record_id),
            title=title,
            synopsis=None,
            agency=normalize_grants_gov_agency(hit.get("agency"), hit.get("agencyCode")),
            mechanism=hit.get("number"),
            applicant_types_json=(),
            eligibility_text=None,
            posted_date=parse_mmddyyyy(hit.get("openDate")),
            close_date=parse_mmddyyyy(hit.get("closeDate")),
            status=str(hit.get("oppStatus") or "unknown"),
            parsed_fields_hash=digest,
            parser_version=GRANTS_GOV_PARSER_VERSION,
            parse_status="partial",
            parse_notes="summary search result lacks full synopsis and eligibility text",
        )


def hits_from_response(response: dict[str, Any]) -> list[dict[str, Any]]:
    data = response.get("data") if isinstance(response.get("data"), dict) else {}
    hits = data.get("oppHits") or response.get("oppHits") or []
    return [hit for hit in hits if isinstance(hit, dict)]


def run_grants_gov_source(
    paths: AppPaths,
    *,
    client: Any | None = None,
    fetched_at: str | None = None,
    max_pages: int | None = 1,
    page_size: int = 25,
    dry_run: bool = False,
) -> LiveFetchSummary:
    if max_pages is None or max_pages < 1:
        raise ValueError("max_pages must be positive for Grants.gov fetch")

    profile = require_research_profile(paths)
    fetched_at = fetched_at or utc_now_timestamp()
    builder = GrantsGovQueryBuilder(page_size=page_size)
    planned_queries = builder.build(profile)
    if dry_run:
        return LiveFetchSummary(
            profile_id=profile.profile_id,
            sources_planned=("grants_gov",),
        )

    active_client = client or GrantsGovClient()
    parser = GrantsGovParser()
    raw_repository = RawRecordRepository(paths)
    opportunity_repository = LiveOpportunityRepository(paths)

    items_seen = 0
    raw_record_ids_written: set[int] = set()
    opportunities_parsed = 0
    opportunities_partial = 0
    groups_assigned = 0
    errors: list[str] = []

    for planned_query in planned_queries:
        for page_index in range(max_pages):
            paged_query = builder.page_for(planned_query, page_index * page_size)
            response = active_client.search(paged_query.payload)
            hits = hits_from_response(response)
            if not hits:
                break

            for hit in hits:
                items_seen += 1
                source_record_id = str(hit.get("id") or "").strip()
                if not source_record_id:
                    source_record_id = (
                        "unknown:" + hashlib.sha256(stable_json(hit).encode("utf-8")).hexdigest()[:16]
                    )
                item_bytes = stable_json(hit).encode("utf-8")
                raw_payload = write_raw_payload(
                    paths,
                    "grants_gov",
                    fetched_at,
                    item_bytes,
                    "application/json",
                )
                try:
                    parsed = parser.parse_hit(hit, raw_record_id=0)
                    raw_record = RawRecord(
                        source_system="grants_gov",
                        source_record_id=parsed.source_record_id,
                        official_url=parsed.official_url,
                        fetched_at=fetched_at,
                        retrieval_query=stable_json(paged_query.payload),
                        raw_payload_path=relative_raw_path(paths, raw_payload.path),
                        parsed_fields_hash=parsed.parsed_fields_hash,
                        parser_version=parsed.parser_version,
                        source_status=parsed.parse_status,
                        content_sha256=raw_payload.content_sha256,
                    )
                    raw_record_id = raw_repository.upsert(raw_record)
                    raw_record_ids_written.add(raw_record_id)
                    opportunity = dataclasses.replace(parsed, raw_record_id=raw_record_id)
                    opportunity_id = opportunity_repository.upsert(opportunity)
                    assign_group_for_opportunity(paths, opportunity_id, opportunity)
                    groups_assigned += 1
                    if opportunity.parse_status == "parsed":
                        opportunities_parsed += 1
                    else:
                        opportunities_partial += 1
                except ValueError as error:
                    raw_record = RawRecord(
                        source_system="grants_gov",
                        source_record_id=source_record_id,
                        official_url=grants_gov_detail_url(source_record_id),
                        fetched_at=fetched_at,
                        retrieval_query=stable_json(paged_query.payload),
                        raw_payload_path=relative_raw_path(paths, raw_payload.path),
                        parsed_fields_hash=None,
                        parser_version=GRANTS_GOV_PARSER_VERSION,
                        source_status="parse_error",
                        content_sha256=raw_payload.content_sha256,
                    )
                    raw_record_id = raw_repository.upsert(raw_record)
                    raw_record_ids_written.add(raw_record_id)
                    errors.append(f"{planned_query.query_family_name}: {error}")

    return LiveFetchSummary(
        profile_id=profile.profile_id,
        sources_planned=("grants_gov",),
        sources_fetched=1 if planned_queries else 0,
        items_seen=items_seen,
        raw_records_written=len(raw_record_ids_written),
        opportunities_parsed=opportunities_parsed,
        opportunities_partial=opportunities_partial,
        groups_assigned=groups_assigned,
        parse_errors=len(errors),
        errors=tuple(errors),
    )
