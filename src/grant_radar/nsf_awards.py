import dataclasses
import hashlib
import json
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from grant_radar.config import AppPaths
from grant_radar.models import HistoricalAward, RawRecord, ResearchProfile
from grant_radar.profiles import require_research_profile, stable_json
from grant_radar.raw_store import write_raw_payload
from grant_radar.repositories import HistoricalAwardRepository, RawRecordRepository


NSF_AWARDS_ENDPOINT = "https://api.nsf.gov/services/v1/awards.json"
SOURCE_SYSTEM = "nsf_awards"
PARSER_VERSION = "nsf_awards:v1"
DEFAULT_DATE_START = "2021-01-01"
DEFAULT_PAGE_SIZE = 25
MAX_KEYWORD_LENGTH = 253
DEFAULT_PRINT_FIELDS = (
    "id",
    "title",
    "abstractText",
    "agency",
    "awardeeName",
    "awardee",
    "piFirstName",
    "piLastName",
    "pi",
    "poName",
    "poEmail",
    "primaryProgram",
    "program",
    "fundProgramName",
    "dirAbbr",
    "divAbbr",
    "orgLongName",
    "orgLongName2",
    "startDate",
    "expDate",
    "date",
    "fundsObligatedAmt",
    "estimatedTotalAmt",
    "transType",
)


class NsfAwardsError(RuntimeError):
    pass


class NsfAwardsInvalidJsonError(NsfAwardsError):
    def __init__(self, message: str, response_bytes: bytes):
        super().__init__(message)
        self.response_bytes = response_bytes


@dataclass(frozen=True)
class NsfAwardsPlannedQuery:
    query_family_name: str
    query_family: dict[str, Any]
    params: dict[str, Any]
    exclude_terms: tuple[str, ...]


@dataclass(frozen=True)
class ParsedNsfAward:
    award: HistoricalAward


@dataclass(frozen=True)
class NsfAwardsPage:
    payload: dict[str, Any]
    response_bytes: bytes


@dataclass(frozen=True)
class NsfAwardsFetchSummary:
    profile_id: str
    queries_planned: int
    query_family_names: tuple[str, ...]
    query_families_skipped: tuple[str, ...]
    pages_fetched: int = 0
    awards_seen: int = 0
    awards_excluded: int = 0
    raw_records_written: int = 0
    awards_parsed: int = 0
    awards_partial: int = 0
    awards_parse_errors: int = 0
    errors: tuple[str, ...] = ()


def utc_now_timestamp() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def stable_json_bytes(value: Any) -> bytes:
    return stable_json(value).encode("utf-8")


def parse_iso_date(value: str) -> date:
    try:
        return date.fromisoformat(value)
    except ValueError as error:
        raise ValueError(f"date must use YYYY-MM-DD: {value}") from error


def date_to_nsf(value: str) -> str:
    parsed = parse_iso_date(value)
    return parsed.strftime("%m/%d/%Y")


def today_iso() -> str:
    return datetime.now(UTC).date().isoformat()


def official_url_for_award_id(award_id: str) -> str:
    encoded = urllib.parse.quote(str(award_id).strip(), safe="")
    return f"https://www.nsf.gov/awardsearch/showAward?AWD_ID={encoded}"


def official_url_for_award(award: dict[str, Any]) -> str:
    source_id = source_record_id_for_award(award)
    if source_id is None:
        return NSF_AWARDS_ENDPOINT
    return official_url_for_award_id(source_id)


def relative_raw_path(paths: AppPaths, raw_path: Path) -> str:
    try:
        return raw_path.relative_to(paths.repo_root).as_posix()
    except ValueError:
        return raw_path.as_posix()


def string_value(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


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


def source_record_id_for_award(award: dict[str, Any]) -> str | None:
    return string_value(award.get("id"))


def nsf_date_to_iso(value: Any) -> str | None:
    text = string_value(value)
    if text is None:
        return None
    try:
        return datetime.strptime(text, "%m/%d/%Y").date().isoformat()
    except ValueError:
        return None


def fiscal_year_from_date(value: str | None) -> int | None:
    if value is None:
        return None
    try:
        return int(value[:4])
    except ValueError:
        return None


def numeric_amount(*values: Any) -> float | None:
    for value in values:
        text = string_value(value)
        if text is None:
            continue
        cleaned = text.replace("$", "").replace(",", "")
        try:
            return float(cleaned)
        except ValueError:
            continue
    return None


def program_value(value: Any) -> str | None:
    if isinstance(value, list):
        values = []
        for item in value:
            if isinstance(item, dict):
                for key in ("name", "program", "programName"):
                    item_value = string_value(item.get(key))
                    if item_value:
                        values.append(item_value)
                        break
            else:
                item_value = string_value(item)
                if item_value:
                    values.append(item_value)
        return "; ".join(deduplicate(values)) or None
    return string_value(value)


def looks_like_nsf_budget_line(value: str) -> bool:
    text = value.strip().upper()
    return text.startswith("0100") and "NSF RESEARCH" in text


def nsf_program_value(award: dict[str, Any]) -> str | None:
    for key in ("program", "fundProgramName", "primaryProgram"):
        value = program_value(award.get(key))
        if value and not looks_like_nsf_budget_line(value):
            return value
    return None


def institute_or_division(award: dict[str, Any]) -> str | None:
    for key in ("divAbbr", "orgLongName2", "dirAbbr", "orgLongName"):
        value = string_value(award.get(key))
        if value:
            return value
    return None


def pi_names(award: dict[str, Any]) -> tuple[str, ...]:
    pi_value = award.get("pi")
    if isinstance(pi_value, list):
        names = [value for value in (string_value(item) for item in pi_value) if value]
        if names:
            return tuple(deduplicate(names))
    pi_text = string_value(pi_value)
    if pi_text:
        return (pi_text,)
    name = " ".join(
        value
        for value in (
            string_value(award.get("piFirstName")),
            string_value(award.get("piLastName")),
        )
        if value
    )
    return (name,) if name else ()


def program_officers(award: dict[str, Any]) -> tuple[str, ...]:
    name = string_value(award.get("poName"))
    email = string_value(award.get("poEmail"))
    if name and email:
        return (f"{name} <{email}>",)
    if name:
        return (name,)
    if email:
        return (email,)
    return ()


def should_exclude_award(award: dict[str, Any], exclude_terms: tuple[str, ...]) -> bool:
    text = " ".join(
        value
        for value in (
            string_value(award.get("title")),
            string_value(award.get("abstractText")),
        )
        if value
    ).lower()
    return any(term.strip().lower() in text for term in exclude_terms if term.strip())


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


def query_family_exclude_terms(query_family: dict[str, Any]) -> tuple[str, ...]:
    return tuple(deduplicate(list_of_strings(query_family.get("exclude_terms"))))


def keyword_from_terms(terms: list[str]) -> str:
    return " OR ".join(terms)


def term_for_keyword(term: str) -> str:
    if len(term) <= MAX_KEYWORD_LENGTH:
        return term
    return term[:MAX_KEYWORD_LENGTH].rstrip()


def keyword_term_chunks(terms: list[str]) -> list[list[str]]:
    chunks: list[list[str]] = []
    current: list[str] = []
    for term in terms:
        normalized_term = term_for_keyword(term)
        candidate = [*current, normalized_term]
        if current and len(keyword_from_terms(candidate)) > MAX_KEYWORD_LENGTH:
            chunks.append(current)
            current = [normalized_term]
        else:
            current = candidate
    if current:
        chunks.append(current)
    return chunks


def chunked_query_name(name: str, chunk_count: int, chunk_index: int) -> str:
    if chunk_count == 1:
        return name
    return f"{name}#{chunk_index + 1}"


class NsfAwardsQueryBuilder:
    def __init__(
        self,
        date_start: str = DEFAULT_DATE_START,
        date_end: str | None = None,
        page_size: int = DEFAULT_PAGE_SIZE,
    ):
        if page_size < 1:
            raise ValueError("page_size must be positive")
        self.date_start = date_start
        self.date_end = date_end or today_iso()
        self.page_size = page_size
        parse_iso_date(self.date_start)
        parse_iso_date(self.date_end)

    def build(self, profile, offset: int = 0) -> list[NsfAwardsPlannedQuery]:
        planned = []
        for index, query_family in enumerate(profile.query_families):
            terms = query_family_terms(query_family)
            if not terms:
                continue
            name = query_family_name(query_family, index)
            chunks = keyword_term_chunks(terms)
            for chunk_index, chunk in enumerate(chunks):
                planned.append(
                    self._planned_query(
                        chunked_query_name(name, len(chunks), chunk_index),
                        query_family,
                        chunk,
                        offset,
                    )
                )
        if planned:
            return planned
        topic_terms = list(profile.topic_terms)
        if topic_terms:
            chunks = keyword_term_chunks(topic_terms)
            return [
                self._planned_query(
                    chunked_query_name("topic_terms", len(chunks), chunk_index),
                    {"name": "topic_terms"},
                    chunk,
                    offset,
                )
                for chunk_index, chunk in enumerate(chunks)
            ]
        return []

    def skipped_names(self, profile: ResearchProfile) -> tuple[str, ...]:
        skipped = []
        for index, query_family in enumerate(profile.query_families):
            if not query_family_terms(query_family):
                skipped.append(query_family_name(query_family, index))
        return tuple(skipped)

    def _planned_query(
        self,
        name: str,
        query_family: dict[str, Any],
        terms: list[str],
        offset: int,
    ) -> NsfAwardsPlannedQuery:
        return NsfAwardsPlannedQuery(
            query_family_name=name,
            query_family=query_family,
            exclude_terms=query_family_exclude_terms(query_family),
            params={
                "keyword": keyword_from_terms(terms),
                "dateStart": date_to_nsf(self.date_start),
                "dateEnd": date_to_nsf(self.date_end),
                "offset": offset,
                "printFields": ",".join(DEFAULT_PRINT_FIELDS),
            },
        )

    def page_for(
        self, planned_query: NsfAwardsPlannedQuery, offset: int
    ) -> NsfAwardsPlannedQuery:
        params = json.loads(stable_json(planned_query.params))
        params["offset"] = offset
        return dataclasses.replace(planned_query, params=params)


class NsfAwardsParser:
    def parse(self, award: dict[str, Any], raw_record_id: int) -> ParsedNsfAward:
        source_id = source_record_id_for_award(award)
        if source_id is None:
            raise ValueError("id is required")
        title = string_value(award.get("title"))
        if title is None:
            raise ValueError("title is required")

        abstract = string_value(award.get("abstractText"))
        program = nsf_program_value(award)
        mechanism = string_value(award.get("transType"))
        officers = program_officers(award)
        pis = pi_names(award)
        awardee = string_value(award.get("awardeeName")) or string_value(
            award.get("awardee")
        )
        start_date = nsf_date_to_iso(award.get("startDate"))
        end_date = nsf_date_to_iso(award.get("expDate"))
        amount = numeric_amount(
            award.get("fundsObligatedAmt"), award.get("estimatedTotalAmt")
        )
        division = institute_or_division(award)

        missing_optional = []
        for field_name, value in (
            ("abstractText", abstract),
            ("institute_or_division", division),
            ("program", program),
            ("transType", mechanism),
            ("program_officers", officers),
            ("pi", pis),
            ("awardeeName", awardee),
            ("startDate", start_date),
            ("expDate", end_date),
            ("amount", amount),
        ):
            if value is None or value == ():
                missing_optional.append(field_name)

        parsed_fields = {
            "source_system": SOURCE_SYSTEM,
            "source_record_id": source_id,
            "official_url": official_url_for_award_id(source_id),
            "title": title,
            "abstract": abstract,
            "agency": string_value(award.get("agency")) or "NSF",
            "institute_or_division": division,
            "program": program,
            "mechanism_or_award_type": mechanism,
            "opportunity_number": None,
            "study_section": None,
            "program_officers_json": officers,
            "pi_names_json": pis,
            "awardee": awardee,
            "start_date": start_date,
            "end_date": end_date,
            "fiscal_year": fiscal_year_from_date(start_date),
            "amount": amount,
            "parser_version": PARSER_VERSION,
        }
        parsed_fields_hash = hashlib.sha256(
            stable_json(parsed_fields).encode("utf-8")
        ).hexdigest()
        parse_status = "partial" if missing_optional else "parsed"
        parse_notes = None
        if missing_optional:
            parse_notes = "missing optional fields: " + ", ".join(missing_optional)

        return ParsedNsfAward(
            award=HistoricalAward(
                raw_record_id=raw_record_id,
                source_system=SOURCE_SYSTEM,
                source_record_id=source_id,
                official_url=parsed_fields["official_url"],
                title=title,
                abstract=abstract,
                agency=parsed_fields["agency"],
                institute_or_division=division,
                program=program,
                mechanism_or_award_type=mechanism,
                opportunity_number=None,
                study_section=None,
                program_officers_json=officers,
                pi_names_json=pis,
                awardee=awardee,
                start_date=start_date,
                end_date=end_date,
                fiscal_year=parsed_fields["fiscal_year"],
                amount=amount,
                parsed_fields_hash=parsed_fields_hash,
                parser_version=PARSER_VERSION,
                parse_status=parse_status,
                parse_notes=parse_notes,
            )
        )


class NsfAwardsClient:
    def __init__(
        self,
        endpoint: str = NSF_AWARDS_ENDPOINT,
        user_agent: str = "grant-radar/0.1",
        timeout_seconds: int = 30,
        request_delay_seconds: float = 1.0,
    ):
        self.endpoint = endpoint
        self.user_agent = user_agent
        self.timeout_seconds = timeout_seconds
        self.request_delay_seconds = request_delay_seconds
        self._last_request_time: float | None = None

    def search(self, params: dict[str, Any]) -> NsfAwardsPage:
        self._sleep_if_needed()
        query_string = urllib.parse.urlencode(params)
        request = urllib.request.Request(
            f"{self.endpoint}?{query_string}",
            headers={"User-Agent": self.user_agent},
            method="GET",
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout_seconds) as response:
                response_bytes = response.read()
        except (TimeoutError, OSError, urllib.error.URLError) as error:
            raise NsfAwardsError(f"NSF Awards request failed: {error}") from error
        finally:
            self._last_request_time = time.monotonic()

        try:
            decoded = json.loads(response_bytes.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as error:
            raise NsfAwardsInvalidJsonError(
                "NSF Awards returned invalid JSON", response_bytes
            ) from error
        if not isinstance(decoded, dict):
            raise NsfAwardsError("NSF Awards response must be a JSON object")
        return NsfAwardsPage(payload=decoded, response_bytes=response_bytes)

    def _sleep_if_needed(self) -> None:
        if self._last_request_time is None or self.request_delay_seconds <= 0:
            return
        elapsed = time.monotonic() - self._last_request_time
        remaining = self.request_delay_seconds - elapsed
        if remaining > 0:
            time.sleep(remaining)


def retrieval_query_json(
    profile: ResearchProfile,
    planned_query: NsfAwardsPlannedQuery,
) -> str:
    return stable_json(
        {
            "profile_id": profile.profile_id,
            "wiki_commit": profile.wiki_commit,
            "query_family_name": planned_query.query_family_name,
            "query_family": planned_query.query_family,
            "date_start": planned_query.params["dateStart"],
            "date_end": planned_query.params["dateEnd"],
            "offset": planned_query.params["offset"],
            "nsf_request_params": planned_query.params,
        }
    )


def extract_awards(page_payload: dict[str, Any]) -> list[dict[str, Any]]:
    response = page_payload.get("response", {})
    if not isinstance(response, dict):
        raise NsfAwardsError("NSF Awards response field must be a JSON object")
    notifications = response.get("serviceNotification", [])
    if isinstance(notifications, list):
        error_messages = [
            string_value(notification.get("notificationMessage"))
            for notification in notifications
            if isinstance(notification, dict)
            and string_value(notification.get("notificationType")) == "ERROR"
        ]
        error_messages = [message for message in error_messages if message]
        if error_messages:
            raise NsfAwardsError(
                "NSF Awards service error: " + "; ".join(error_messages)
            )
    awards = response.get("award", [])
    if not isinstance(awards, list):
        raise NsfAwardsError("NSF Awards response award field must be a list")
    return [award for award in awards if isinstance(award, dict)]


def diagnostic_page_record_id(planned_query: NsfAwardsPlannedQuery) -> str:
    query_hash = hashlib.sha256(stable_json_bytes(planned_query.params)).hexdigest()[:16]
    return f"page:{query_hash}:{planned_query.params['offset']}"


def raw_source_record_id(award: dict[str, Any]) -> str:
    source_id = source_record_id_for_award(award)
    if source_id is not None:
        return source_id
    return "unknown:" + hashlib.sha256(stable_json_bytes(award)).hexdigest()[:16]


def run_nsf_awards_fetch(
    paths: AppPaths,
    *,
    client: Any | None = None,
    date_start: str = DEFAULT_DATE_START,
    date_end: str | None = None,
    page_size: int = DEFAULT_PAGE_SIZE,
    max_pages: int | None = None,
    fetched_at: str | None = None,
    dry_run: bool = False,
    request_delay_seconds: float = 1.0,
) -> NsfAwardsFetchSummary:
    if max_pages is not None and max_pages < 1:
        raise ValueError("max_pages must be positive when provided")
    profile = require_research_profile(paths)
    fetched_at = fetched_at or utc_now_timestamp()
    builder = NsfAwardsQueryBuilder(
        date_start=date_start,
        date_end=date_end,
        page_size=page_size,
    )
    planned_queries = builder.build(profile)
    skipped = builder.skipped_names(profile)
    if dry_run:
        return NsfAwardsFetchSummary(
            profile_id=profile.profile_id,
            queries_planned=len(planned_queries),
            query_family_names=tuple(query.query_family_name for query in planned_queries),
            query_families_skipped=skipped,
        )

    client = client or NsfAwardsClient(request_delay_seconds=request_delay_seconds)
    parser = NsfAwardsParser()
    raw_repository = RawRecordRepository(paths)
    award_repository = HistoricalAwardRepository(paths)

    pages_fetched = 0
    awards_seen = 0
    awards_excluded = 0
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
                page = client.search(paged_query.params)
            except NsfAwardsInvalidJsonError as error:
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
                        official_url=NSF_AWARDS_ENDPOINT,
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
            except NsfAwardsError as error:
                errors.append(f"{planned_query.query_family_name}: {error}")
                break

            pages_fetched += 1
            pages_for_query += 1
            try:
                awards = extract_awards(page.payload)
            except NsfAwardsError as error:
                errors.append(f"{planned_query.query_family_name}: {error}")
                break
            awards_seen += len(awards)

            for award in awards:
                if should_exclude_award(award, paged_query.exclude_terms):
                    awards_excluded += 1
                    continue

                award_bytes = stable_json_bytes(award)
                raw_payload = write_raw_payload(
                    paths,
                    SOURCE_SYSTEM,
                    fetched_at,
                    award_bytes,
                    "application/json",
                )
                try:
                    parsed = parser.parse(award, raw_record_id=0)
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
                    stored_award = dataclasses.replace(
                        parsed.award, raw_record_id=raw_record_id
                    )
                    award_repository.upsert(stored_award)
                    if stored_award.parse_status == "partial":
                        awards_partial += 1
                    else:
                        awards_parsed += 1
                except ValueError:
                    raw_record = RawRecord(
                        source_system=SOURCE_SYSTEM,
                        source_record_id=raw_source_record_id(award),
                        official_url=official_url_for_award(award),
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

            offset += len(awards)
            if not awards or len(awards) < DEFAULT_PAGE_SIZE:
                break

    return NsfAwardsFetchSummary(
        profile_id=profile.profile_id,
        queries_planned=len(planned_queries),
        query_family_names=tuple(query.query_family_name for query in planned_queries),
        query_families_skipped=skipped,
        pages_fetched=pages_fetched,
        awards_seen=awards_seen,
        awards_excluded=awards_excluded,
        raw_records_written=raw_records_written,
        awards_parsed=awards_parsed,
        awards_partial=awards_partial,
        awards_parse_errors=awards_parse_errors,
        errors=tuple(errors),
    )
