import dataclasses
import hashlib
import json
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from grant_radar.config import AppPaths
from grant_radar.models import HistoricalAward, RawRecord, ResearchProfile
from grant_radar.profiles import require_research_profile, stable_json
from grant_radar.raw_store import write_raw_payload
from grant_radar.repositories import HistoricalAwardRepository, RawRecordRepository


NIH_REPORTER_ENDPOINT = "https://api.reporter.nih.gov/v2/projects/search"
SOURCE_SYSTEM = "nih_reporter"
PARSER_VERSION = "nih_reporter:v1"
DEFAULT_FISCAL_YEARS = (2022, 2023, 2024, 2025, 2026)
DEFAULT_INCLUDE_FIELDS = (
    "ApplId",
    "ProjectNum",
    "CoreProjectNum",
    "ProjectTitle",
    "AbstractText",
    "FiscalYear",
    "AgencyIcAdmin",
    "AgencyIcFundings",
    "ActivityCode",
    "FundingMechanism",
    "OpportunityNumber",
    "ProjectDetailUrl",
    "PrincipalInvestigators",
    "ProgramOfficers",
    "StudySectionName",
)


class NihReporterError(RuntimeError):
    pass


class NihReporterInvalidJsonError(NihReporterError):
    def __init__(self, message: str, response_bytes: bytes):
        super().__init__(message)
        self.response_bytes = response_bytes


@dataclass(frozen=True)
class NihReporterPlannedQuery:
    query_family_name: str
    query_family: dict[str, Any]
    payload: dict[str, Any]


@dataclass(frozen=True)
class NihReporterPage:
    payload: dict[str, Any]
    response_bytes: bytes


@dataclass(frozen=True)
class ParsedNihAward:
    award: HistoricalAward


@dataclass(frozen=True)
class NihReporterFetchSummary:
    profile_id: str
    queries_planned: int
    query_family_names: tuple[str, ...]
    query_families_skipped: tuple[str, ...]
    pages_fetched: int = 0
    projects_seen: int = 0
    raw_records_written: int = 0
    awards_parsed: int = 0
    awards_partial: int = 0
    awards_parse_errors: int = 0
    errors: tuple[str, ...] = ()


def utc_now_timestamp() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def stable_json_bytes(value: Any) -> bytes:
    return stable_json(value).encode("utf-8")


def source_record_id_for_project(project: dict[str, Any]) -> str | None:
    for key in ("appl_id", "project_num"):
        value = project.get(key)
        if value is not None and str(value).strip():
            return str(value).strip()
    return None


def official_url_for_project(project: dict[str, Any]) -> str:
    detail_url = project.get("project_detail_url")
    if isinstance(detail_url, str) and detail_url.startswith(("http://", "https://")):
        return detail_url
    project_num = project.get("project_num")
    if project_num is not None and str(project_num).strip():
        encoded = urllib.parse.quote(str(project_num).strip(), safe="")
        return f"https://reporter.nih.gov/search/{encoded}"
    source_id = source_record_id_for_project(project)
    if source_id is not None:
        encoded = urllib.parse.quote(source_id, safe="")
        return f"https://reporter.nih.gov/search/{encoded}"
    return "https://reporter.nih.gov/"


def relative_raw_path(paths: AppPaths, raw_path: Path) -> str:
    try:
        return raw_path.relative_to(paths.repo_root).as_posix()
    except ValueError:
        return raw_path.as_posix()


def list_of_strings(value: Any) -> list[str]:
    if isinstance(value, str):
        return [value]
    if not isinstance(value, list):
        return []
    return [item.strip() for item in value if isinstance(item, str) and item.strip()]


def deduplicate(values: list[str]) -> list[str]:
    seen = set()
    result = []
    for value in values:
        if value not in seen:
            result.append(value)
            seen.add(value)
    return result


def query_family_name(query_family: dict[str, Any], index: int) -> str:
    for key in ("name", "id"):
        value = query_family.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return f"query_family_{index + 1}"


def query_family_terms(query_family: dict[str, Any]) -> list[str]:
    terms: list[str] = []
    for key in ("terms", "keywords", "search_terms", "include_terms"):
        terms.extend(list_of_strings(query_family.get(key)))
    return deduplicate(terms)


def format_search_term(term: str) -> str:
    if any(character.isspace() for character in term):
        return '"' + term.replace('"', '\\"') + '"'
    return term


class NihReporterQueryBuilder:
    def __init__(
        self,
        fiscal_years: tuple[int, ...] = DEFAULT_FISCAL_YEARS,
        page_size: int = 500,
    ):
        if not fiscal_years:
            raise ValueError("fiscal_years must not be empty")
        if page_size < 1 or page_size > 500:
            raise ValueError("page_size must be between 1 and 500")
        self.fiscal_years = fiscal_years
        self.page_size = page_size

    def build(
        self, profile: ResearchProfile, offset: int = 0
    ) -> list[NihReporterPlannedQuery]:
        planned = []
        for index, query_family in enumerate(profile.query_families):
            terms = query_family_terms(query_family)
            if not terms:
                continue
            name = query_family_name(query_family, index)
            search_text = " ".join(format_search_term(term) for term in terms)
            planned.append(
                NihReporterPlannedQuery(
                    query_family_name=name,
                    query_family=query_family,
                    payload={
                        "criteria": {
                            "advanced_text_search": {
                                "operator": "or",
                                "search_field": "projecttitle,terms,abstracttext",
                                "search_text": search_text,
                            },
                            "fiscal_years": list(self.fiscal_years),
                        },
                        "include_fields": list(DEFAULT_INCLUDE_FIELDS),
                        "offset": offset,
                        "limit": self.page_size,
                        "sort_field": "fiscal_year",
                        "sort_order": "desc",
                    },
                )
            )
        return planned

    def skipped_names(self, profile: ResearchProfile) -> tuple[str, ...]:
        skipped = []
        for index, query_family in enumerate(profile.query_families):
            if not query_family_terms(query_family):
                skipped.append(query_family_name(query_family, index))
        return tuple(skipped)

    def page_for(
        self, planned_query: NihReporterPlannedQuery, offset: int
    ) -> NihReporterPlannedQuery:
        payload = json.loads(stable_json(planned_query.payload))
        payload["offset"] = offset
        return dataclasses.replace(planned_query, payload=payload)


class NihReporterClient:
    def __init__(
        self,
        endpoint: str = NIH_REPORTER_ENDPOINT,
        user_agent: str = "grant-radar/0.1",
        timeout_seconds: int = 30,
        request_delay_seconds: float = 1.0,
    ):
        self.endpoint = endpoint
        self.user_agent = user_agent
        self.timeout_seconds = timeout_seconds
        self.request_delay_seconds = request_delay_seconds
        self._last_request_time: float | None = None

    def search(self, payload: dict[str, Any]) -> NihReporterPage:
        self._sleep_if_needed()
        request_bytes = stable_json_bytes(payload)
        request = urllib.request.Request(
            self.endpoint,
            data=request_bytes,
            headers={
                "Content-Type": "application/json",
                "User-Agent": self.user_agent,
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout_seconds) as response:
                response_bytes = response.read()
        except (TimeoutError, OSError, urllib.error.URLError) as error:
            raise NihReporterError(f"NIH RePORTER request failed: {error}") from error
        finally:
            self._last_request_time = time.monotonic()

        try:
            decoded = json.loads(response_bytes.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as error:
            raise NihReporterInvalidJsonError(
                "NIH RePORTER returned invalid JSON", response_bytes
            ) from error
        if not isinstance(decoded, dict):
            raise NihReporterError("NIH RePORTER response must be a JSON object")
        return NihReporterPage(payload=decoded, response_bytes=response_bytes)

    def _sleep_if_needed(self) -> None:
        if self._last_request_time is None or self.request_delay_seconds <= 0:
            return
        elapsed = time.monotonic() - self._last_request_time
        remaining = self.request_delay_seconds - elapsed
        if remaining > 0:
            time.sleep(remaining)


def string_value(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def name_from_person(person: dict[str, Any]) -> str | None:
    full_name = string_value(person.get("full_name"))
    if full_name:
        return full_name
    parts = [
        string_value(person.get("first_name")),
        string_value(person.get("middle_name")),
        string_value(person.get("last_name")),
    ]
    name = " ".join(part for part in parts if part)
    return name or None


def names_from_people(value: Any) -> tuple[str, ...]:
    if not isinstance(value, list):
        return ()
    names = []
    for item in value:
        if isinstance(item, dict):
            name = name_from_person(item)
            if name:
                names.append(name)
        elif isinstance(item, str) and item.strip():
            names.append(item.strip())
    return tuple(deduplicate(names))


def names_and_emails_from_people(value: Any) -> tuple[str, ...]:
    if not isinstance(value, list):
        return ()
    names = []
    for item in value:
        if isinstance(item, dict):
            name = name_from_person(item)
            email = string_value(item.get("email"))
            if name and email:
                names.append(f"{name} <{email}>")
            elif name:
                names.append(name)
            elif email:
                names.append(email)
        elif isinstance(item, str) and item.strip():
            names.append(item.strip())
    return tuple(deduplicate(names))


def institute_from_project(project: dict[str, Any]) -> str | None:
    admin = project.get("agency_ic_admin")
    if isinstance(admin, dict):
        return string_value(admin.get("abbreviation")) or string_value(admin.get("name"))
    return string_value(admin)


class NihReporterAwardParser:
    def parse(self, project: dict[str, Any], raw_record_id: int) -> ParsedNihAward:
        source_id = source_record_id_for_project(project)
        if source_id is None:
            raise ValueError("appl_id or project_num is required")
        title = string_value(project.get("project_title"))
        if title is None:
            raise ValueError("project_title is required")

        missing_optional = []
        official_url = official_url_for_project(project)
        if not string_value(project.get("project_detail_url")):
            missing_optional.append("project_detail_url")

        mechanism = string_value(project.get("activity_code")) or string_value(
            project.get("funding_mechanism")
        )
        if mechanism is None:
            missing_optional.append("activity_code")

        parsed_fields = {
            "source_system": SOURCE_SYSTEM,
            "source_record_id": source_id,
            "official_url": official_url,
            "title": title,
            "abstract": string_value(project.get("abstract_text")),
            "agency": "NIH",
            "institute_or_division": institute_from_project(project),
            "program": None,
            "mechanism_or_award_type": mechanism,
            "opportunity_number": string_value(project.get("opportunity_number")),
            "study_section": string_value(project.get("study_section_name")),
            "program_officers_json": names_and_emails_from_people(
                project.get("program_officers")
            ),
            "pi_names_json": names_from_people(project.get("principal_investigators")),
            "awardee": None,
            "start_date": None,
            "end_date": None,
            "fiscal_year": project.get("fiscal_year"),
            "amount": None,
            "parser_version": PARSER_VERSION,
        }
        parsed_hash = stable_json(parsed_fields)
        parsed_fields_hash = hashlib.sha256(parsed_hash.encode("utf-8")).hexdigest()
        parse_notes = None
        parse_status = "parsed"
        if missing_optional:
            parse_status = "partial"
            parse_notes = "missing optional fields: " + ", ".join(missing_optional)

        return ParsedNihAward(
            award=HistoricalAward(
                raw_record_id=raw_record_id,
                source_system=SOURCE_SYSTEM,
                source_record_id=source_id,
                official_url=official_url,
                title=title,
                abstract=parsed_fields["abstract"],
                agency="NIH",
                institute_or_division=parsed_fields["institute_or_division"],
                program=None,
                mechanism_or_award_type=mechanism,
                opportunity_number=parsed_fields["opportunity_number"],
                study_section=parsed_fields["study_section"],
                program_officers_json=parsed_fields["program_officers_json"],
                pi_names_json=parsed_fields["pi_names_json"],
                awardee=None,
                start_date=None,
                end_date=None,
                fiscal_year=project.get("fiscal_year"),
                amount=None,
                parsed_fields_hash=parsed_fields_hash,
                parser_version=PARSER_VERSION,
                parse_status=parse_status,
                parse_notes=parse_notes,
            )
        )


def retrieval_query_json(
    profile: ResearchProfile,
    planned_query: NihReporterPlannedQuery,
) -> str:
    return stable_json(
        {
            "profile_id": profile.profile_id,
            "wiki_commit": profile.wiki_commit,
            "query_family_name": planned_query.query_family_name,
            "query_family": planned_query.query_family,
            "fiscal_years": planned_query.payload["criteria"]["fiscal_years"],
            "offset": planned_query.payload["offset"],
            "limit": planned_query.payload["limit"],
            "nih_request_payload": planned_query.payload,
        }
    )


def extract_projects(page_payload: dict[str, Any]) -> list[dict[str, Any]]:
    results = page_payload.get("results", [])
    if not isinstance(results, list):
        raise NihReporterError("NIH RePORTER response results must be a list")
    return [project for project in results if isinstance(project, dict)]


def total_results(page_payload: dict[str, Any], fallback: int) -> int:
    meta = page_payload.get("meta", {})
    if isinstance(meta, dict):
        total = meta.get("total")
        if isinstance(total, int):
            return total
    return fallback


def diagnostic_page_record_id(planned_query: NihReporterPlannedQuery) -> str:
    query_hash = hashlib.sha256(stable_json_bytes(planned_query.payload)).hexdigest()[:16]
    return f"page:{query_hash}:{planned_query.payload['offset']}"


def run_nih_reporter_fetch(
    paths: AppPaths,
    *,
    client: Any | None = None,
    fiscal_years: tuple[int, ...] = DEFAULT_FISCAL_YEARS,
    page_size: int = 500,
    max_pages: int | None = None,
    fetched_at: str | None = None,
    dry_run: bool = False,
    request_delay_seconds: float = 1.0,
) -> NihReporterFetchSummary:
    if max_pages is not None and max_pages < 1:
        raise ValueError("max_pages must be positive when provided")
    profile = require_research_profile(paths)
    fetched_at = fetched_at or utc_now_timestamp()
    builder = NihReporterQueryBuilder(fiscal_years=fiscal_years, page_size=page_size)
    planned_queries = builder.build(profile)
    skipped = builder.skipped_names(profile)
    if dry_run:
        return NihReporterFetchSummary(
            profile_id=profile.profile_id,
            queries_planned=len(planned_queries),
            query_family_names=tuple(query.query_family_name for query in planned_queries),
            query_families_skipped=skipped,
        )

    client = client or NihReporterClient(request_delay_seconds=request_delay_seconds)
    parser = NihReporterAwardParser()
    raw_repository = RawRecordRepository(paths)
    award_repository = HistoricalAwardRepository(paths)

    pages_fetched = 0
    projects_seen = 0
    raw_records_written = 0
    raw_record_ids_written: set[int] = set()
    awards_parsed = 0
    awards_partial = 0
    awards_parse_errors = 0
    errors: list[str] = []

    for planned_query in planned_queries:
        offset = 0
        pages_for_query = 0
        while max_pages is None or pages_for_query < max_pages:
            paged_query = builder.page_for(planned_query, offset)
            try:
                page = client.search(paged_query.payload)
            except NihReporterInvalidJsonError as error:
                raw_payload = write_raw_payload(
                    paths,
                    SOURCE_SYSTEM,
                    fetched_at,
                    error.response_bytes,
                    "application/json",
                )
                raw_record_id = raw_repository.upsert(
                    RawRecord(
                        source_system=SOURCE_SYSTEM,
                        source_record_id=diagnostic_page_record_id(paged_query),
                        official_url=NIH_REPORTER_ENDPOINT,
                        fetched_at=fetched_at,
                        retrieval_query=retrieval_query_json(profile, paged_query),
                        raw_payload_path=relative_raw_path(paths, raw_payload.path),
                        parsed_fields_hash=None,
                        parser_version=PARSER_VERSION,
                        source_status="parse_error",
                        content_sha256=raw_payload.content_sha256,
                    )
                )
                raw_record_ids_written.add(raw_record_id)
                raw_records_written = len(raw_record_ids_written)
                errors.append(f"{planned_query.query_family_name}: {error}")
                break
            except NihReporterError as error:
                errors.append(f"{planned_query.query_family_name}: {error}")
                break

            pages_fetched += 1
            pages_for_query += 1
            projects = extract_projects(page.payload)
            projects_seen += len(projects)

            for project in projects:
                project_bytes = stable_json_bytes(project)
                project_source_id = source_record_id_for_project(project)
                if project_source_id is None:
                    project_source_id = (
                        "unknown:"
                        + hashlib.sha256(project_bytes).hexdigest()[:16]
                    )
                raw_payload = write_raw_payload(
                    paths,
                    SOURCE_SYSTEM,
                    fetched_at,
                    project_bytes,
                    "application/json",
                )
                try:
                    parsed = parser.parse(project, raw_record_id=0)
                    raw_record = RawRecord(
                        source_system=SOURCE_SYSTEM,
                        source_record_id=parsed.award.source_record_id,
                        official_url=parsed.award.official_url,
                        fetched_at=fetched_at,
                        retrieval_query=retrieval_query_json(profile, paged_query),
                        raw_payload_path=relative_raw_path(paths, raw_payload.path),
                        parsed_fields_hash=parsed.award.parsed_fields_hash,
                        parser_version=parsed.award.parser_version,
                        source_status=parsed.award.parse_status,
                        content_sha256=raw_payload.content_sha256,
                    )
                    raw_record_id = raw_repository.upsert(raw_record)
                    raw_record_ids_written.add(raw_record_id)
                    raw_records_written = len(raw_record_ids_written)
                    award = dataclasses.replace(
                        parsed.award, raw_record_id=raw_record_id
                    )
                    award_repository.upsert(award)
                    if award.parse_status == "partial":
                        awards_partial += 1
                    else:
                        awards_parsed += 1
                except ValueError as error:
                    raw_record = RawRecord(
                        source_system=SOURCE_SYSTEM,
                        source_record_id=project_source_id,
                        official_url=official_url_for_project(project),
                        fetched_at=fetched_at,
                        retrieval_query=retrieval_query_json(profile, paged_query),
                        raw_payload_path=relative_raw_path(paths, raw_payload.path),
                        parsed_fields_hash=None,
                        parser_version=PARSER_VERSION,
                        source_status="parse_error",
                        content_sha256=raw_payload.content_sha256,
                    )
                    raw_record_id = raw_repository.upsert(raw_record)
                    raw_record_ids_written.add(raw_record_id)
                    raw_records_written = len(raw_record_ids_written)
                    awards_parse_errors += 1

            total = total_results(page.payload, offset + len(projects))
            offset += len(projects)
            if not projects or offset >= total:
                break

    return NihReporterFetchSummary(
        profile_id=profile.profile_id,
        queries_planned=len(planned_queries),
        query_family_names=tuple(query.query_family_name for query in planned_queries),
        query_families_skipped=skipped,
        pages_fetched=pages_fetched,
        projects_seen=projects_seen,
        raw_records_written=raw_records_written,
        awards_parsed=awards_parsed,
        awards_partial=awards_partial,
        awards_parse_errors=awards_parse_errors,
        errors=tuple(errors),
    )
