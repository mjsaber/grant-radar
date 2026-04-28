# Funding Path Miner Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build deterministic funding path mining from current historical NIH/NSF awards into persisted `funding_paths` rows.

**Architecture:** Add a focused `grant_radar.funding_paths` module for grouping, keyword extraction, scoring, and the mining runner. Add `FundingPath` model plus repository methods for persistence. Add a CLI command that mines paths in test env only and reports deterministic counts.

**Tech Stack:** Python stdlib, `unittest`, SQLite via existing `grant_radar.db.connect`, existing `HistoricalAward`, `RawRecord`, and `funding_paths` table.

---

## File Structure

- Create: `src/grant_radar/funding_paths.py`
  - Owns path grouping, deterministic IDs, keyword extraction, precedent scoring, retrieval-query parsing, and mining runner.
- Modify: `src/grant_radar/models.py`
  - Add `FundingPath` dataclass matching `funding_paths` schema.
- Modify: `src/grant_radar/repositories.py`
  - Add `FundingPathRepository.upsert`, `list_all`, and `count_all`.
  - Add row conversion helper for `FundingPath`.
- Modify: `src/grant_radar/cli.py`
  - Add `funding-paths mine` command with prod guard and summary output.
- Create: `tests/test_funding_paths.py`
  - Covers grouping, keyword extraction, scoring, repository persistence, and runner behavior.
- Modify: `tests/test_cli.py`
  - Covers CLI prod guard, empty DB, and persisted mining summary.

## Task 1: FundingPath Model and Repository

**Files:**
- Modify: `src/grant_radar/models.py`
- Modify: `src/grant_radar/repositories.py`
- Create: `tests/test_funding_paths.py`

- [ ] **Step 1: Write failing repository/model tests**

Create `tests/test_funding_paths.py` with:

```python
import tempfile
import unittest
from pathlib import Path

from grant_radar.config import AppPaths
from grant_radar.db import initialize_database
from grant_radar.models import FundingPath
from grant_radar.repositories import FundingPathRepository


class FundingPathRepositoryTests(unittest.TestCase):
    def test_repository_upserts_and_lists_funding_path(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = AppPaths.from_repo_root(Path(tmpdir))
            initialize_database(paths)
            repository = FundingPathRepository(paths)
            path = FundingPath(
                path_id="path_abc123",
                query_family="cns_delivery",
                agency="NIH",
                institute_or_division="NINDS",
                program=None,
                mechanism="R01",
                opportunity_numbers_json=("PA-24-001",),
                study_sections_json=("BTSS",),
                program_officers_json=("Program Officer <po@nih.gov>",),
                keywords_json=("delivery", "nanocapsules", "protein"),
                supporting_award_ids_json=("12345",),
                precedent_strength_score=85.0,
                path_miner_version="funding_paths:v1",
                generated_at="2026-04-27T12:00:00Z",
            )

            first_id = repository.upsert(path)
            second_id = repository.upsert(path)
            loaded = repository.list_all()

        self.assertEqual(first_id, "path_abc123")
        self.assertEqual(second_id, "path_abc123")
        self.assertEqual(len(loaded), 1)
        self.assertEqual(loaded[0], path)

    def test_repository_updates_existing_path_for_same_id(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = AppPaths.from_repo_root(Path(tmpdir))
            initialize_database(paths)
            repository = FundingPathRepository(paths)
            original = FundingPath(
                path_id="path_abc123",
                query_family="cns_delivery",
                agency="NIH",
                institute_or_division="NINDS",
                program=None,
                mechanism="R01",
                opportunity_numbers_json=("PA-24-001",),
                study_sections_json=("BTSS",),
                program_officers_json=("Program Officer <po@nih.gov>",),
                keywords_json=("delivery",),
                supporting_award_ids_json=("12345",),
                precedent_strength_score=70.0,
                path_miner_version="funding_paths:v1",
                generated_at="2026-04-27T12:00:00Z",
            )
            updated = FundingPath(
                path_id="path_abc123",
                query_family="cns_delivery",
                agency="NIH",
                institute_or_division="NINDS",
                program=None,
                mechanism="R01",
                opportunity_numbers_json=("PA-24-001", "RFA-NS-25-001"),
                study_sections_json=("BTSS",),
                program_officers_json=("Program Officer <po@nih.gov>",),
                keywords_json=("delivery", "protein"),
                supporting_award_ids_json=("12345", "67890"),
                precedent_strength_score=92.0,
                path_miner_version="funding_paths:v1",
                generated_at="2026-04-27T13:00:00Z",
            )

            repository.upsert(original)
            repository.upsert(updated)
            loaded = repository.list_all()

        self.assertEqual(len(loaded), 1)
        self.assertEqual(loaded[0], updated)

    def test_funding_path_rejects_invalid_score_and_empty_identity(self):
        with self.assertRaises(ValueError):
            FundingPath(
                path_id="",
                query_family="cns_delivery",
                agency="NIH",
                institute_or_division=None,
                program=None,
                mechanism="R01",
                opportunity_numbers_json=(),
                study_sections_json=(),
                program_officers_json=(),
                keywords_json=(),
                supporting_award_ids_json=("12345",),
                precedent_strength_score=50.0,
                path_miner_version="funding_paths:v1",
                generated_at="2026-04-27T12:00:00Z",
            )
        with self.assertRaises(ValueError):
            FundingPath(
                path_id="path_abc123",
                query_family="cns_delivery",
                agency="NIH",
                institute_or_division=None,
                program=None,
                mechanism="R01",
                opportunity_numbers_json=(),
                study_sections_json=(),
                program_officers_json=(),
                keywords_json=(),
                supporting_award_ids_json=("12345",),
                precedent_strength_score=101.0,
                path_miner_version="funding_paths:v1",
                generated_at="2026-04-27T12:00:00Z",
            )
```

- [ ] **Step 2: Run tests to verify RED**

Run:

```bash
PYTHONPATH=src python3 -m unittest tests.test_funding_paths.FundingPathRepositoryTests -v
```

Expected: import error for `FundingPath` or `FundingPathRepository`.

- [ ] **Step 3: Add `FundingPath` dataclass**

Modify `src/grant_radar/models.py` after `HistoricalAward`:

```python
@dataclass(frozen=True)
class FundingPath:
    path_id: str
    query_family: str
    agency: str | None
    institute_or_division: str | None
    program: str | None
    mechanism: str | None
    opportunity_numbers_json: tuple[str, ...]
    study_sections_json: tuple[str, ...]
    program_officers_json: tuple[str, ...]
    keywords_json: tuple[str, ...]
    supporting_award_ids_json: tuple[str, ...]
    precedent_strength_score: float
    path_miner_version: str
    generated_at: str

    def __post_init__(self) -> None:
        validate_utc_timestamp(self.generated_at)
        if not self.path_id:
            raise ValueError("path_id is required")
        if not self.query_family:
            raise ValueError("query_family is required")
        if not self.supporting_award_ids_json:
            raise ValueError("supporting_award_ids_json is required")
        if self.precedent_strength_score < 0 or self.precedent_strength_score > 100:
            raise ValueError("precedent_strength_score must be between 0 and 100")
        if not self.path_miner_version:
            raise ValueError("path_miner_version is required")
```

- [ ] **Step 4: Add repository helper and class**

Modify imports in `src/grant_radar/repositories.py`:

```python
    FundingPath,
```

Add after `HistoricalAwardRepository`:

```python
def funding_path_from_row(row) -> FundingPath:
    return FundingPath(
        path_id=row[0],
        query_family=row[1],
        agency=row[2],
        institute_or_division=row[3],
        program=row[4],
        mechanism=row[5],
        opportunity_numbers_json=tuple(json.loads(row[6])),
        study_sections_json=tuple(json.loads(row[7])),
        program_officers_json=tuple(json.loads(row[8])),
        keywords_json=tuple(json.loads(row[9])),
        supporting_award_ids_json=tuple(json.loads(row[10])),
        precedent_strength_score=row[11],
        path_miner_version=row[12],
        generated_at=row[13],
    )


class FundingPathRepository:
    def __init__(self, paths: AppPaths):
        self.paths = paths

    def upsert(self, path: FundingPath) -> str:
        with connect(self.paths) as connection:
            connection.execute(
                """
                insert into funding_paths (
                    path_id,
                    query_family,
                    agency,
                    institute_or_division,
                    program,
                    mechanism,
                    opportunity_numbers_json,
                    study_sections_json,
                    program_officers_json,
                    keywords_json,
                    supporting_award_ids_json,
                    precedent_strength_score,
                    path_miner_version,
                    generated_at
                ) values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                on conflict(path_id) do update set
                    query_family = excluded.query_family,
                    agency = excluded.agency,
                    institute_or_division = excluded.institute_or_division,
                    program = excluded.program,
                    mechanism = excluded.mechanism,
                    opportunity_numbers_json = excluded.opportunity_numbers_json,
                    study_sections_json = excluded.study_sections_json,
                    program_officers_json = excluded.program_officers_json,
                    keywords_json = excluded.keywords_json,
                    supporting_award_ids_json = excluded.supporting_award_ids_json,
                    precedent_strength_score = excluded.precedent_strength_score,
                    path_miner_version = excluded.path_miner_version,
                    generated_at = excluded.generated_at
                """,
                (
                    path.path_id,
                    path.query_family,
                    path.agency,
                    path.institute_or_division,
                    path.program,
                    path.mechanism,
                    json.dumps(list(path.opportunity_numbers_json), sort_keys=True),
                    json.dumps(list(path.study_sections_json), sort_keys=True),
                    json.dumps(list(path.program_officers_json), sort_keys=True),
                    json.dumps(list(path.keywords_json), sort_keys=True),
                    json.dumps(list(path.supporting_award_ids_json), sort_keys=True),
                    path.precedent_strength_score,
                    path.path_miner_version,
                    path.generated_at,
                ),
            )
        return path.path_id

    def list_all(self) -> list[FundingPath]:
        with connect(self.paths) as connection:
            rows = connection.execute(
                """
                select
                    path_id,
                    query_family,
                    agency,
                    institute_or_division,
                    program,
                    mechanism,
                    opportunity_numbers_json,
                    study_sections_json,
                    program_officers_json,
                    keywords_json,
                    supporting_award_ids_json,
                    precedent_strength_score,
                    path_miner_version,
                    generated_at
                from funding_paths
                order by path_id
                """
            ).fetchall()
        return [funding_path_from_row(row) for row in rows]

    def count_all(self) -> int:
        with connect(self.paths) as connection:
            row = connection.execute("select count(*) from funding_paths").fetchone()
        return int(row[0])
```

- [ ] **Step 5: Run tests to verify GREEN**

Run:

```bash
PYTHONPATH=src python3 -m unittest tests.test_funding_paths.FundingPathRepositoryTests -v
```

Expected: all repository/model tests pass.

- [ ] **Step 6: Commit**

```bash
git add src/grant_radar/models.py src/grant_radar/repositories.py tests/test_funding_paths.py
git commit -m "feat: add funding path repository"
```

## Task 2: Deterministic Path Builder

**Files:**
- Create: `src/grant_radar/funding_paths.py`
- Modify: `tests/test_funding_paths.py`

- [ ] **Step 1: Add failing builder tests**

Append to `tests/test_funding_paths.py`:

```python
import json

from grant_radar.models import HistoricalAward, RawRecord
from grant_radar.funding_paths import (
    PATH_MINER_VERSION,
    FundingPathBuilder,
    extract_keywords,
    path_id_for_key,
    query_family_from_retrieval_query,
)


def raw_record(query_family="cns_delivery"):
    return RawRecord(
        source_system="nih_reporter",
        source_record_id="12345",
        official_url="https://reporter.nih.gov/project-details/12345",
        fetched_at="2026-04-27T12:00:00Z",
        retrieval_query=json.dumps(
            {
                "profile_id": "deer-profile-test",
                "query_family_name": query_family,
                "query_family": {"name": query_family},
            },
            sort_keys=True,
        ),
        raw_payload_path=".grant-radar/test/raw/nih_reporter/aa/file.json",
        parsed_fields_hash="a" * 64,
        parser_version="nih_reporter:v1",
        source_status="parsed",
        content_sha256="b" * 64,
    )


def historical_award(**overrides):
    payload = {
        "raw_record_id": 1,
        "source_system": "nih_reporter",
        "source_record_id": "12345",
        "official_url": "https://reporter.nih.gov/project-details/12345",
        "title": "Nanocapsules for CNS Protein Delivery",
        "abstract": "This project studies blood brain barrier protein delivery using nanocapsules.",
        "agency": "NIH",
        "institute_or_division": "NINDS",
        "program": None,
        "mechanism_or_award_type": "R01",
        "opportunity_number": "PA-24-001",
        "study_section": "BTSS",
        "program_officers_json": ("Program Officer <po@nih.gov>",),
        "pi_names_json": ("Ada Lovelace",),
        "awardee": "UCLA",
        "start_date": "2024-09-01",
        "end_date": "2029-08-31",
        "fiscal_year": 2024,
        "amount": None,
        "parsed_fields_hash": "c" * 64,
        "parser_version": "nih_reporter:v1",
        "parse_status": "parsed",
        "parse_notes": None,
    }
    payload.update(overrides)
    return HistoricalAward(**payload)


class FundingPathBuilderTests(unittest.TestCase):
    def test_query_family_from_retrieval_query(self):
        self.assertEqual(
            query_family_from_retrieval_query(raw_record("cns_delivery")),
            "cns_delivery",
        )
        malformed = RawRecord(
            source_system="nih_reporter",
            source_record_id="bad",
            official_url="https://reporter.nih.gov/project-details/bad",
            fetched_at="2026-04-27T12:00:00Z",
            retrieval_query="not json",
            raw_payload_path=".grant-radar/test/raw/bad.json",
            parsed_fields_hash=None,
            parser_version=None,
            source_status="parse_error",
            content_sha256="d" * 64,
        )
        self.assertIsNone(query_family_from_retrieval_query(malformed))

    def test_path_id_for_key_is_deterministic(self):
        first = path_id_for_key(
            "cns_delivery", "NIH", "NINDS", None, "R01", PATH_MINER_VERSION
        )
        second = path_id_for_key(
            "cns_delivery", "nih", " ninds ", None, "r01", PATH_MINER_VERSION
        )
        self.assertEqual(first, second)
        self.assertTrue(first.startswith("fp_"))

    def test_extract_keywords_is_stable_and_removes_stopwords(self):
        keywords = extract_keywords(
            [
                historical_award(),
                historical_award(
                    source_record_id="67890",
                    title="Protein Delivery Across the Blood Brain Barrier",
                ),
            ]
        )

        self.assertIn("delivery", keywords)
        self.assertIn("protein", keywords)
        self.assertIn("nanocapsules", keywords)
        self.assertNotIn("this", keywords)
        self.assertEqual(tuple(sorted(keywords)), keywords)

    def test_builder_groups_awards_and_computes_path_evidence(self):
        awards = [
            (historical_award(), raw_record("cns_delivery")),
            (
                historical_award(
                    source_record_id="67890",
                    opportunity_number="RFA-NS-25-001",
                    title="Nanocapsule CNS Protein Delivery",
                    fiscal_year=2025,
                ),
                raw_record("cns_delivery"),
            ),
            (
                historical_award(
                    source_record_id="99999",
                    mechanism_or_award_type="R21",
                    opportunity_number="PA-24-002",
                ),
                raw_record("cns_delivery"),
            ),
        ]
        builder = FundingPathBuilder(generated_at="2026-04-27T12:00:00Z")

        paths, skipped = builder.build(awards)

        self.assertEqual(skipped, 0)
        self.assertEqual(len(paths), 2)
        r01_path = next(path for path in paths if path.mechanism == "R01")
        self.assertEqual(r01_path.query_family, "cns_delivery")
        self.assertEqual(r01_path.agency, "NIH")
        self.assertEqual(r01_path.institute_or_division, "NINDS")
        self.assertEqual(r01_path.opportunity_numbers_json, ("PA-24-001", "RFA-NS-25-001"))
        self.assertEqual(r01_path.study_sections_json, ("BTSS",))
        self.assertEqual(r01_path.supporting_award_ids_json, ("12345", "67890"))
        self.assertGreater(r01_path.precedent_strength_score, 70.0)

    def test_builder_skips_awards_without_query_family(self):
        bad_raw = RawRecord(
            source_system="nih_reporter",
            source_record_id="bad",
            official_url="https://reporter.nih.gov/project-details/bad",
            fetched_at="2026-04-27T12:00:00Z",
            retrieval_query="not json",
            raw_payload_path=".grant-radar/test/raw/bad.json",
            parsed_fields_hash=None,
            parser_version=None,
            source_status="parse_error",
            content_sha256="d" * 64,
        )
        builder = FundingPathBuilder(generated_at="2026-04-27T12:00:00Z")

        paths, skipped = builder.build([(historical_award(), bad_raw)])

        self.assertEqual(paths, [])
        self.assertEqual(skipped, 1)
```

- [ ] **Step 2: Run tests to verify RED**

Run:

```bash
PYTHONPATH=src python3 -m unittest tests.test_funding_paths.FundingPathBuilderTests -v
```

Expected: import error for `grant_radar.funding_paths`.

- [ ] **Step 3: Implement deterministic builder**

Create `src/grant_radar/funding_paths.py`:

```python
import hashlib
import json
import re
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Iterable

from grant_radar.models import FundingPath, HistoricalAward, RawRecord
from grant_radar.profiles import stable_json


PATH_MINER_VERSION = "funding_paths:v1"
STOPWORDS = {
    "about", "across", "after", "also", "and", "award", "based", "been",
    "being", "both", "development", "each", "from", "grant", "have", "into",
    "more", "over", "project", "research", "study", "that", "their", "there",
    "these", "this", "through", "using", "with", "within", "will",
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

    def build(
        self,
        awards_with_raw: list[tuple[HistoricalAward, RawRecord]],
        min_awards: int = 1,
    ) -> tuple[list[FundingPath], int]:
        grouped: dict[tuple[str, str, str, str, str], list[HistoricalAward]] = defaultdict(list)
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
        for (query_family, _agency_key, _division_key, _program_key, _mechanism_key), awards in grouped.items():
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
```

- [ ] **Step 4: Run tests to verify GREEN**

Run:

```bash
PYTHONPATH=src python3 -m unittest tests.test_funding_paths.FundingPathBuilderTests tests.test_funding_paths.FundingPathRepositoryTests -v
```

Expected: all tests pass.

- [ ] **Step 5: Commit**

```bash
git add src/grant_radar/funding_paths.py tests/test_funding_paths.py
git commit -m "feat: add deterministic funding path builder"
```

## Task 3: Mining Runner

**Files:**
- Modify: `src/grant_radar/funding_paths.py`
- Modify: `src/grant_radar/repositories.py`
- Modify: `tests/test_funding_paths.py`

- [ ] **Step 1: Add failing runner tests**

Append to `tests/test_funding_paths.py`:

```python
from grant_radar.db import connect
from grant_radar.repositories import HistoricalAwardRepository, RawRecordRepository
from grant_radar.funding_paths import run_funding_path_mine


def initialized_paths(tmpdir):
    paths = AppPaths.from_repo_root(Path(tmpdir))
    initialize_database(paths)
    return paths


def insert_award_with_raw(paths, award=None, raw=None):
    raw = raw or raw_record("cns_delivery")
    raw_id = RawRecordRepository(paths).upsert(raw)
    award = award or historical_award(raw_record_id=raw_id)
    award = dataclasses.replace(award, raw_record_id=raw_id)
    HistoricalAwardRepository(paths).upsert(award)
    return raw_id


class FundingPathRunnerTests(unittest.TestCase):
    def test_runner_returns_zero_when_no_awards_exist(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = initialized_paths(tmpdir)
            summary = run_funding_path_mine(
                paths,
                generated_at="2026-04-27T12:00:00Z",
            )
            count = FundingPathRepository(paths).count_all()

        self.assertEqual(summary.awards_seen, 0)
        self.assertEqual(summary.paths_built, 0)
        self.assertEqual(summary.paths_written, 0)
        self.assertEqual(count, 0)

    def test_runner_reads_current_awards_and_writes_paths(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = initialized_paths(tmpdir)
            insert_award_with_raw(paths)
            insert_award_with_raw(
                paths,
                award=historical_award(source_record_id="67890"),
                raw=raw_record("cns_delivery"),
            )

            summary = run_funding_path_mine(
                paths,
                generated_at="2026-04-27T12:00:00Z",
            )
            loaded = FundingPathRepository(paths).list_all()

        self.assertEqual(summary.awards_seen, 2)
        self.assertEqual(summary.paths_built, 1)
        self.assertEqual(summary.paths_written, 1)
        self.assertEqual(loaded[0].supporting_award_ids_json, ("12345", "67890"))

    def test_runner_min_awards_skips_low_support_paths(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = initialized_paths(tmpdir)
            insert_award_with_raw(paths)

            summary = run_funding_path_mine(
                paths,
                min_awards=2,
                generated_at="2026-04-27T12:00:00Z",
            )
            count = FundingPathRepository(paths).count_all()

        self.assertEqual(summary.awards_seen, 1)
        self.assertEqual(summary.paths_built, 0)
        self.assertEqual(summary.paths_written, 0)
        self.assertEqual(count, 0)
```

Also add `import dataclasses` near the top of `tests/test_funding_paths.py`.

- [ ] **Step 2: Run tests to verify RED**

Run:

```bash
PYTHONPATH=src python3 -m unittest tests.test_funding_paths.FundingPathRunnerTests -v
```

Expected: import error for `run_funding_path_mine` or missing repository method.

- [ ] **Step 3: Add raw-record join method**

Add to `HistoricalAwardRepository` in `src/grant_radar/repositories.py`:

```python
    def list_current_with_raw_records(self) -> list[tuple[HistoricalAward, RawRecord]]:
        with connect(self.paths) as connection:
            rows = connection.execute(
                """
                select
                    ha.raw_record_id,
                    ha.source_system,
                    ha.source_record_id,
                    ha.official_url,
                    ha.title,
                    ha.abstract,
                    ha.agency,
                    ha.institute_or_division,
                    ha.program,
                    ha.mechanism_or_award_type,
                    ha.opportunity_number,
                    ha.study_section,
                    ha.program_officers_json,
                    ha.pi_names_json,
                    ha.awardee,
                    ha.start_date,
                    ha.end_date,
                    ha.fiscal_year,
                    ha.amount,
                    ha.parsed_fields_hash,
                    ha.parser_version,
                    ha.parse_status,
                    ha.parse_notes,
                    rr.source_system,
                    rr.source_record_id,
                    rr.official_url,
                    rr.fetched_at,
                    rr.retrieval_query,
                    rr.raw_payload_path,
                    rr.parsed_fields_hash,
                    rr.parser_version,
                    rr.source_status,
                    rr.content_sha256
                from historical_awards ha
                join raw_records rr on rr.id = ha.raw_record_id
                where ha.is_current = 1
                order by ha.source_system, ha.source_record_id
                """
            ).fetchall()
        return [
            (historical_award_from_row(row[:23]), RawRecord(*row[23:]))
            for row in rows
        ]
```

- [ ] **Step 4: Add runner function**

Append to `src/grant_radar/funding_paths.py`:

```python
from grant_radar.config import AppPaths
from grant_radar.repositories import FundingPathRepository, HistoricalAwardRepository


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
```

- [ ] **Step 5: Run tests to verify GREEN**

Run:

```bash
PYTHONPATH=src python3 -m unittest tests.test_funding_paths -v
```

Expected: all funding path tests pass.

- [ ] **Step 6: Commit**

```bash
git add src/grant_radar/funding_paths.py src/grant_radar/repositories.py tests/test_funding_paths.py
git commit -m "feat: add funding path mining runner"
```

## Task 4: CLI Command

**Files:**
- Modify: `src/grant_radar/cli.py`
- Modify: `tests/test_cli.py`

- [ ] **Step 1: Add failing CLI tests**

Append to `tests/test_cli.py`:

```python
    def test_funding_paths_mine_rejects_prod_environment_before_data_access(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            result = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "grant_radar.cli",
                    "funding-paths",
                    "mine",
                    "--repo-root",
                    tmpdir,
                    "--env",
                    "prod",
                ],
                check=False,
                capture_output=True,
                text=True,
                env={**os.environ, "PYTHONPATH": "src"},
            )

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("production funding path mining is disabled", result.stderr)

    def test_funding_paths_mine_empty_database_reports_zero(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            result = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "grant_radar.cli",
                    "funding-paths",
                    "mine",
                    "--repo-root",
                    tmpdir,
                    "--env",
                    "test",
                    "--generated-at",
                    "2026-04-27T12:00:00Z",
                ],
                check=False,
                capture_output=True,
                text=True,
                env={**os.environ, "PYTHONPATH": "src"},
            )

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Funding paths mine", result.stdout)
        self.assertIn("awards=0", result.stdout)
        self.assertIn("paths=0", result.stdout)
```

- [ ] **Step 2: Run CLI tests to verify RED**

Run:

```bash
PYTHONPATH=src python3 -m unittest tests.test_cli.CliTests.test_funding_paths_mine_rejects_prod_environment_before_data_access tests.test_cli.CliTests.test_funding_paths_mine_empty_database_reports_zero -v
```

Expected: argparse invalid choice for `funding-paths`.

- [ ] **Step 3: Add CLI parser and branch**

Modify imports in `src/grant_radar/cli.py`:

```python
from grant_radar.funding_paths import run_funding_path_mine
```

Add parser setup in `build_parser()` before `live_opportunities`:

```python
    funding_paths = subparsers.add_parser("funding-paths")
    funding_subparsers = funding_paths.add_subparsers(
        dest="funding_paths_command", required=True
    )

    funding_mine = funding_subparsers.add_parser("mine")
    funding_mine.add_argument("--repo-root", required=True)
    funding_mine.add_argument("--env", choices=("test", "prod"), default="test")
    funding_mine.add_argument("--min-awards", type=int, default=1)
    funding_mine.add_argument("--generated-at", default=None)
```

Add command branch in `main()` before `live-opportunities` branch:

```python
    if args.command == "funding-paths":
        if args.env == "prod":
            print(
                "production funding path mining is disabled during test phase",
                file=sys.stderr,
            )
            return 1
        paths = AppPaths.from_repo_root(Path(args.repo_root), env=args.env)
        initialize_storage(paths)

        if args.funding_paths_command == "mine":
            try:
                summary = run_funding_path_mine(
                    paths,
                    min_awards=args.min_awards,
                    generated_at=args.generated_at,
                )
            except ValueError as error:
                print(str(error), file=sys.stderr)
                return 1
            print(
                f"Funding paths mine: awards={summary.awards_seen} "
                f"paths={summary.paths_built} "
                f"written={summary.paths_written} "
                f"skipped={summary.awards_skipped}"
            )
            return 0
```

- [ ] **Step 4: Run CLI tests to verify GREEN**

Run:

```bash
PYTHONPATH=src python3 -m unittest tests.test_cli.CliTests.test_funding_paths_mine_rejects_prod_environment_before_data_access tests.test_cli.CliTests.test_funding_paths_mine_empty_database_reports_zero -v
```

Expected: both tests pass.

- [ ] **Step 5: Commit**

```bash
git add src/grant_radar/cli.py tests/test_cli.py
git commit -m "feat: add funding path mining cli"
```

## Task 5: Verification and Real Test DB Mining

**Files:**
- No code changes unless verification exposes a defect.

- [ ] **Step 1: Run full unit tests**

Run:

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v
```

Expected: all tests pass.

- [ ] **Step 2: Run CLI against current test DB**

Run:

```bash
PYTHONPATH=src python3 -m grant_radar.cli funding-paths mine \
  --repo-root . \
  --env test \
  --generated-at 2026-04-27T12:00:00Z
```

Expected: nonzero `awards=<n>` if historical connectors have populated test DB; command exits 0.

- [ ] **Step 3: Inspect persisted paths**

Run:

```bash
python3 - <<'PY'
import sqlite3
from pathlib import Path
path = Path('.grant-radar/test/grant-radar.sqlite3')
with sqlite3.connect(path) as connection:
    count = connection.execute('select count(*) from funding_paths').fetchone()[0]
    print('funding_paths=', count)
    rows = connection.execute('''
        select query_family, agency, institute_or_division, program, mechanism,
               precedent_strength_score, supporting_award_ids_json
        from funding_paths
        order by precedent_strength_score desc, query_family
        limit 5
    ''').fetchall()
    for row in rows:
        print(row)
PY
```

Expected: output shows count and top paths with evidence arrays.

- [ ] **Step 4: Verify prod guard**

Run:

```bash
PYTHONPATH=src python3 -m grant_radar.cli funding-paths mine --repo-root . --env prod
```

Expected: exit 1 and `production funding path mining is disabled during test phase`.

- [ ] **Step 5: Check git status**

Run:

```bash
git status --short
```

Expected: clean working tree.
