import hashlib
import json
import re
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Iterable

from grant_radar.config import AppPaths
from grant_radar.models import FundingPath, HistoricalAward, RawRecord
from grant_radar.profiles import stable_json
from grant_radar.repositories import FundingPathRepository, HistoricalAwardRepository
from grant_radar.time_utils import validate_utc_timestamp


PATH_MINER_VERSION = "funding_paths:v1"
STOPWORDS = {
    "about",
    "across",
    "after",
    "also",
    "and",
    "award",
    "based",
    "been",
    "being",
    "both",
    "development",
    "each",
    "from",
    "grant",
    "have",
    "into",
    "more",
    "over",
    "project",
    "research",
    "study",
    "studies",
    "that",
    "their",
    "there",
    "these",
    "this",
    "through",
    "using",
    "with",
    "within",
    "will",
}


@dataclass(frozen=True)
class FundingPathBuildSummary:
    awards_seen: int
    paths_built: int
    paths_written: int = 0
    awards_skipped: int = 0


def utc_now_timestamp() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def string_value(value) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def normalize_key_part(value: str | None) -> str:
    text = string_value(value)
    if text is None:
        return "unknown"
    return " ".join(text.upper().split())


def path_id_for_key(
    query_family: str,
    agency: str | None,
    institute_or_division: str | None,
    program: str | None,
    mechanism: str | None,
    path_miner_version: str = PATH_MINER_VERSION,
) -> str:
    payload = stable_json(
        {
            "query_family": normalize_key_part(query_family),
            "agency": normalize_key_part(agency),
            "institute_or_division": normalize_key_part(institute_or_division),
            "program": normalize_key_part(program),
            "mechanism": normalize_key_part(mechanism),
            "path_miner_version": path_miner_version,
        }
    )
    return "fp_" + hashlib.sha256(payload.encode("utf-8")).hexdigest()[:24]


def query_family_from_retrieval_query(raw_record: RawRecord) -> str | None:
    try:
        payload = json.loads(raw_record.retrieval_query)
    except json.JSONDecodeError:
        return None
    if not isinstance(payload, dict):
        return None
    return string_value(payload.get("query_family_name"))


def sorted_unique(values: Iterable[str | None]) -> tuple[str, ...]:
    return tuple(sorted({value.strip() for value in values if value and value.strip()}))


def award_year(award: HistoricalAward) -> int | None:
    if award.fiscal_year is not None:
        return int(award.fiscal_year)
    if award.start_date and len(award.start_date) >= 4:
        try:
            return int(award.start_date[:4])
        except ValueError:
            return None
    return None


def extract_keywords(awards: list[HistoricalAward], limit: int = 20) -> tuple[str, ...]:
    counter: Counter[str] = Counter()
    for award in awards:
        text = " ".join(part for part in (award.title, award.abstract) if part)
        for token in re.findall(r"[A-Za-z][A-Za-z0-9-]{3,}", text.lower()):
            if token in STOPWORDS:
                continue
            counter[token] += 1
    ranked = sorted(counter.items(), key=lambda item: (-item[1], item[0]))
    return tuple(sorted(token for token, _count in ranked[:limit]))


def precedent_strength_score(
    awards: list[HistoricalAward],
    generated_at: str,
) -> float:
    award_count = len(awards)
    if award_count >= 3:
        award_points = 55
    elif award_count == 2:
        award_points = 40
    elif award_count == 1:
        award_points = 25
    else:
        award_points = 0

    sample = awards[0] if awards else None
    evidence_points = 0
    if sample and sample.program:
        evidence_points += 8
    if sample and sample.mechanism_or_award_type:
        evidence_points += 8
    if any(award.program_officers_json for award in awards):
        evidence_points += 7
    if any(award.opportunity_number or award.study_section for award in awards):
        evidence_points += 7

    run_year = int(generated_at[:4])
    years = [year for year in (award_year(award) for award in awards) if year is not None]
    recency_points = 0
    if years:
        age = max(0, run_year - max(years))
        if age <= 1:
            recency_points = 15
        elif age <= 3:
            recency_points = 10
        elif age <= 5:
            recency_points = 5

    return round(min(100.0, award_points + evidence_points + recency_points), 2)


class FundingPathBuilder:
    def __init__(
        self,
        generated_at: str | None = None,
        path_miner_version: str = PATH_MINER_VERSION,
    ):
        self.generated_at = generated_at or utc_now_timestamp()
        self.path_miner_version = path_miner_version
        validate_utc_timestamp(self.generated_at)

    def build(
        self,
        awards_with_raw: list[tuple[HistoricalAward, RawRecord]],
        min_awards: int = 1,
    ) -> tuple[list[FundingPath], int]:
        grouped: dict[tuple[str, str, str, str, str], list[HistoricalAward]] = defaultdict(
            list
        )
        skipped = 0
        for award, raw_record in awards_with_raw:
            query_family = query_family_from_retrieval_query(raw_record)
            if query_family is None:
                skipped += 1
                continue
            key = (
                query_family,
                normalize_key_part(award.agency),
                normalize_key_part(award.institute_or_division),
                normalize_key_part(award.program),
                normalize_key_part(award.mechanism_or_award_type),
            )
            grouped[key].append(award)

        paths = []
        for (
            query_family,
            _agency_key,
            _division_key,
            _program_key,
            _mechanism_key,
        ), awards in grouped.items():
            if len(awards) < min_awards:
                continue
            first = awards[0]
            path_id = path_id_for_key(
                query_family,
                first.agency,
                first.institute_or_division,
                first.program,
                first.mechanism_or_award_type,
                self.path_miner_version,
            )
            paths.append(
                FundingPath(
                    path_id=path_id,
                    query_family=query_family,
                    agency=first.agency,
                    institute_or_division=first.institute_or_division,
                    program=first.program,
                    mechanism=first.mechanism_or_award_type,
                    opportunity_numbers_json=sorted_unique(
                        award.opportunity_number for award in awards
                    ),
                    study_sections_json=sorted_unique(award.study_section for award in awards),
                    program_officers_json=sorted_unique(
                        officer
                        for award in awards
                        for officer in award.program_officers_json
                    ),
                    keywords_json=extract_keywords(awards),
                    supporting_award_ids_json=sorted_unique(
                        award.source_record_id for award in awards
                    ),
                    precedent_strength_score=precedent_strength_score(
                        awards, self.generated_at
                    ),
                    path_miner_version=self.path_miner_version,
                    generated_at=self.generated_at,
                )
            )
        return sorted(paths, key=lambda path: path.path_id), skipped


def run_funding_path_mine(
    paths: AppPaths,
    *,
    min_awards: int = 1,
    generated_at: str | None = None,
) -> FundingPathBuildSummary:
    if min_awards < 1:
        raise ValueError("min_awards must be positive")
    awards_with_raw = HistoricalAwardRepository(paths).list_current_with_raw_records()
    builder = FundingPathBuilder(generated_at=generated_at)
    funding_paths, skipped = builder.build(awards_with_raw, min_awards=min_awards)
    repository = FundingPathRepository(paths)
    repository.delete_by_version(builder.path_miner_version)
    written = 0
    for path in funding_paths:
        repository.upsert(path)
        written += 1
    return FundingPathBuildSummary(
        awards_seen=len(awards_with_raw),
        paths_built=len(funding_paths),
        paths_written=written,
        awards_skipped=skipped,
    )
