import dataclasses
import hashlib
import json
import urllib.parse
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Any

from grant_radar.models import HistoricalAward
from grant_radar.profiles import stable_json


NSF_AWARDS_ENDPOINT = "https://api.nsf.gov/services/v1/awards.json"
SOURCE_SYSTEM = "nsf_awards"
PARSER_VERSION = "nsf_awards:v1"
DEFAULT_DATE_START = "2021-01-01"
DEFAULT_PAGE_SIZE = 25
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


@dataclass(frozen=True)
class NsfAwardsPlannedQuery:
    query_family_name: str
    query_family: dict[str, Any]
    params: dict[str, Any]
    exclude_terms: tuple[str, ...]


@dataclass(frozen=True)
class ParsedNsfAward:
    award: HistoricalAward


def utc_now_timestamp() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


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
            planned.append(
                self._planned_query(
                    query_family_name(query_family, index),
                    query_family,
                    terms,
                    offset,
                )
            )
        if planned:
            return planned
        topic_terms = list(profile.topic_terms)
        if topic_terms:
            return [
                self._planned_query(
                    "topic_terms",
                    {"name": "topic_terms"},
                    topic_terms,
                    offset,
                )
            ]
        return []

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
                "keyword": " OR ".join(terms),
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
        program = program_value(award.get("primaryProgram")) or program_value(
            award.get("program")
        )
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
