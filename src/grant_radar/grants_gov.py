import dataclasses
from dataclasses import dataclass
from datetime import UTC, datetime
import hashlib
import html
import json
import re
from typing import Any
from urllib.request import Request, urlopen

from grant_radar.config import AppPaths
from grant_radar.live_opportunities import LiveFetchSummary, assign_group_for_opportunity
from grant_radar.models import LiveOpportunity, RawRecord
from grant_radar.profiles import require_research_profile, stable_json
from grant_radar.raw_store import write_raw_payload
from grant_radar.repositories import LiveOpportunityRepository, RawRecordRepository


GRANTS_GOV_SEARCH_URL = "https://api.grants.gov/v1/api/search2"
GRANTS_GOV_FETCH_OPPORTUNITY_URL = "https://api.grants.gov/v1/api/fetchOpportunity"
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

    def fetch_opportunity(self, opportunity_id: str | int) -> dict[str, Any]:
        request = Request(
            GRANTS_GOV_FETCH_OPPORTUNITY_URL,
            data=stable_json({"opportunityId": int(opportunity_id)}).encode("utf-8"),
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


def grants_gov_retrieval_scope(payload: dict[str, Any]) -> dict[str, Any]:
    return {
        key: payload[key]
        for key in ("keyword", "oppStatuses")
        if key in payload
    }


def parse_mmddyyyy(value: str | None) -> str | None:
    if not value:
        return None
    try:
        return datetime.strptime(value, "%m/%d/%Y").date().isoformat()
    except ValueError:
        return None


def strip_html_text(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    text = re.sub(r"<[^>]+>", " ", value)
    text = html.unescape(text)
    text = re.sub(r"\s+", " ", text).strip()
    return text or None


def first_string(*values: Any) -> str | None:
    for value in values:
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None


def parse_grants_gov_date(value: Any) -> str | None:
    text = strip_html_text(value)
    if not text:
        return None
    parsed = parse_mmddyyyy(text)
    if parsed:
        return parsed
    if re.match(r"^\d{4}-\d{2}-\d{2}", text):
        return text[:10]
    without_timezone = re.sub(r"\s+[A-Z]{2,5}$", "", text)
    for date_format in (
        "%b %d, %Y %I:%M:%S %p",
        "%B %d, %Y %I:%M:%S %p",
        "%b %d, %Y",
        "%B %d, %Y",
    ):
        try:
            return datetime.strptime(without_timezone, date_format).date().isoformat()
        except ValueError:
            continue
    return None


def applicant_type_descriptions(items: Any) -> tuple[str, ...]:
    if not isinstance(items, list):
        return ()
    descriptions = []
    for item in items:
        if isinstance(item, dict):
            description = first_string(item.get("description"), item.get("name"), item.get("id"))
        else:
            description = first_string(item)
        if description and description not in descriptions:
            descriptions.append(description)
    return tuple(descriptions)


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

    def parse_detail(
        self,
        detail: dict[str, Any],
        raw_record_id: int,
        fallback_hit: dict[str, Any] | None = None,
    ) -> LiveOpportunity:
        fallback_hit = fallback_hit or {}
        data = detail.get("data") if isinstance(detail.get("data"), dict) else detail
        if not isinstance(data, dict):
            raise ValueError("Grants.gov detail missing data object")

        source_record_id = str(
            data.get("id") or fallback_hit.get("id") or ""
        ).strip()
        title = first_string(data.get("opportunityTitle"), fallback_hit.get("title"))
        if not source_record_id:
            raise ValueError("Grants.gov detail missing id")
        if not title:
            raise ValueError("Grants.gov detail missing title")

        synopsis = data.get("synopsis") if isinstance(data.get("synopsis"), dict) else None
        forecast = data.get("forecast") if isinstance(data.get("forecast"), dict) else None
        section = synopsis or forecast or {}
        agency_details = (
            section.get("agencyDetails")
            if isinstance(section.get("agencyDetails"), dict)
            else data.get("agencyDetails")
            if isinstance(data.get("agencyDetails"), dict)
            else {}
        )
        agency_name = first_string(
            section.get("agencyName"),
            agency_details.get("agencyName"),
            fallback_hit.get("agency"),
        )
        agency_code = first_string(
            section.get("agencyCode"),
            agency_details.get("agencyCode"),
            fallback_hit.get("agencyCode"),
        )
        synopsis_text = strip_html_text(
            first_string(section.get("synopsisDesc"), section.get("forecastDesc"))
        )
        eligibility_text = strip_html_text(
            first_string(
                section.get("applicantEligibilityDesc"),
                section.get("eligibilityDesc"),
                section.get("additionalInformationOnEligibility"),
            )
        )
        applicant_types = applicant_type_descriptions(section.get("applicantTypes"))
        mechanism = first_string(data.get("opportunityNumber"), fallback_hit.get("number"))
        posted_date = parse_grants_gov_date(
            first_string(
                section.get("postingDate"),
                section.get("postingDateStr"),
                fallback_hit.get("openDate"),
            )
        )
        close_date = parse_grants_gov_date(
            first_string(
                section.get("responseDate"),
                section.get("responseDateStr"),
                section.get("closeDate"),
                section.get("estApplicationResponseDate"),
                section.get("estApplicationResponseDateStr"),
                fallback_hit.get("closeDate"),
            )
        )
        status = first_string(fallback_hit.get("oppStatus"), data.get("docType"), "unknown")
        parse_status = "parsed" if synopsis_text or eligibility_text or applicant_types else "partial"
        parse_notes = None if parse_status == "parsed" else "detail response lacks full synopsis and eligibility text"
        parsed_payload = {
            "source_record_id": source_record_id,
            "number": mechanism,
            "title": title,
            "agency": agency_name,
            "agencyCode": agency_code,
            "posted_date": posted_date,
            "close_date": close_date,
            "status": status,
            "synopsis": synopsis_text,
            "eligibility_text": eligibility_text,
            "applicant_types": applicant_types,
        }
        digest = hashlib.sha256(stable_json(parsed_payload).encode("utf-8")).hexdigest()
        return LiveOpportunity(
            raw_record_id=raw_record_id,
            source_system="grants_gov",
            source_record_id=source_record_id,
            official_url=grants_gov_detail_url(source_record_id),
            title=title,
            synopsis=synopsis_text,
            agency=normalize_grants_gov_agency(agency_name, agency_code),
            mechanism=mechanism,
            applicant_types_json=applicant_types,
            eligibility_text=eligibility_text,
            posted_date=posted_date,
            close_date=close_date,
            status=status,
            parsed_fields_hash=digest,
            parser_version=GRANTS_GOV_PARSER_VERSION,
            parse_status=parse_status,
            parse_notes=parse_notes,
        )


def hits_from_response(response: dict[str, Any]) -> list[dict[str, Any]]:
    data = response.get("data") if isinstance(response.get("data"), dict) else {}
    hits = data.get("oppHits") or response.get("oppHits") or []
    return [hit for hit in hits if isinstance(hit, dict)]


def is_successful_response(response: dict[str, Any]) -> bool:
    if "errorcode" not in response:
        return True
    code = response.get("errorcode")
    if isinstance(code, bool):
        return False
    if isinstance(code, int):
        return code == 0
    if isinstance(code, str) and code.isdigit():
        return int(code) == 0
    return False


def hit_count_from_response(response: dict[str, Any]) -> int | None:
    data = response.get("data") if isinstance(response.get("data"), dict) else {}
    raw = data.get("hitCount") if "hitCount" in data else response.get("hitCount")
    if isinstance(raw, bool):
        return None
    if isinstance(raw, int):
        return raw
    if isinstance(raw, str) and raw.isdigit():
        return int(raw)
    return None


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
    observed_source_record_ids: set[str] = set()
    retrieval_scopes_by_key: dict[str, dict[str, Any]] = {}
    exhausted_scope_keys: set[str] = set()

    for planned_query in planned_queries:
        retrieval_scope = grants_gov_retrieval_scope(planned_query.payload)
        retrieval_scope_key = stable_json(retrieval_scope)
        retrieval_scopes_by_key.setdefault(retrieval_scope_key, retrieval_scope)
        pagination_complete = False
        hit_count = None
        observed_for_query = 0
        for page_index in range(max_pages):
            paged_query = builder.page_for(planned_query, page_index * page_size)
            response = active_client.search(paged_query.payload)
            if not is_successful_response(response):
                break
            if hit_count is None:
                hit_count = hit_count_from_response(response)
            hits = hits_from_response(response)
            if not hits:
                if hit_count is None or observed_for_query >= hit_count:
                    pagination_complete = True
                break
            observed_for_query += len(hits)

            for hit in hits:
                items_seen += 1
                source_record_id = str(hit.get("id") or "").strip()
                if not source_record_id:
                    source_record_id = (
                        "unknown:" + hashlib.sha256(stable_json(hit).encode("utf-8")).hexdigest()[:16]
                    )
                raw_payload_value = hit
                detail_error = None
                try:
                    if not source_record_id.isdigit():
                        raise ValueError("Grants.gov hit id is not numeric")
                    raw_payload_value = active_client.fetch_opportunity(source_record_id)
                    parsed = parser.parse_detail(
                        raw_payload_value,
                        raw_record_id=0,
                        fallback_hit=hit,
                    )
                except Exception as error:
                    detail_error = error
                    raw_payload_value = hit
                    parsed = None

                item_bytes = stable_json(raw_payload_value).encode("utf-8")
                raw_payload = write_raw_payload(
                    paths,
                    "grants_gov",
                    fetched_at,
                    item_bytes,
                    "application/json",
                )
                try:
                    if parsed is None:
                        parsed = parser.parse_hit(hit, raw_record_id=0)
                        if detail_error is not None:
                            parsed = dataclasses.replace(
                                parsed,
                                parse_notes=(
                                    f"{parsed.parse_notes}; detail fetch failed: {detail_error}"
                                ),
                            )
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
                    observed_source_record_ids.add(opportunity.source_record_id)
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
                    observed_source_record_ids.add(source_record_id)
                    errors.append(f"{planned_query.query_family_name}: {error}")

            if hit_count is not None:
                if observed_for_query >= hit_count:
                    pagination_complete = True
                    break
            elif len(hits) < page_size:
                pagination_complete = True
                break

        if pagination_complete:
            exhausted_scope_keys.add(retrieval_scope_key)

    for retrieval_scope_key, retrieval_scope in retrieval_scopes_by_key.items():
        if retrieval_scope_key not in exhausted_scope_keys:
            continue
        opportunity_repository.mark_unobserved_current_stale_by_retrieval_scope(
            "grants_gov",
            retrieval_scope,
            observed_source_record_ids,
        )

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
