import dataclasses
import json
import urllib.parse
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Any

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
