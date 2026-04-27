# Live Opportunity Connectors Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build live opportunity ingestion for Grants.gov, NIH Guide RSS, NSF Funding RSS, and NSF Upcoming Due Dates RSS, with raw audit storage, source-level versioning, and canonical cross-source grouping.

**Architecture:** Keep source truth in `live_opportunities` and use `opportunity_groups` plus `opportunity_aliases` only for dashboard-level deduplication. Reuse existing `RawRecord`, raw payload storage, profile guard, test/prod runtime isolation, and CLI patterns. Keep each connector isolated, with a shared runner that requires an imported profile before any network call.

**Tech Stack:** Python 3.11+, standard-library `sqlite3`, `dataclasses`, `json`, `hashlib`, `urllib.request`, `xml.etree.ElementTree`, `unittest`; no external runtime dependencies.

---

## File Structure

- Modify `src/grant_radar/schema.sql` to add `opportunity_groups` and `opportunity_aliases`; keep existing `live_opportunities` table.
- Modify `src/grant_radar/models.py` to add `LiveOpportunity`, `OpportunityGroup`, and `OpportunityAlias` dataclasses.
- Modify `src/grant_radar/repositories.py` to add `LiveOpportunityRepository`, `OpportunityGroupRepository`, and row conversion helpers.
- Create `src/grant_radar/opportunity_identity.py` for opportunity-number extraction, URL canonicalization, and canonical group key selection.
- Create `src/grant_radar/live_opportunities.py` for shared live-fetch orchestration, source registry, summary objects, raw item persistence, and group assignment.
- Create `src/grant_radar/grants_gov.py` for Grants.gov query building, HTTP client, parser, and source runner.
- Create `src/grant_radar/rss_live_sources.py` for RSS HTTP client, shared RSS parser utilities, NIH Guide parser, NSF Funding parser, and NSF Due Dates parser.
- Modify `src/grant_radar/cli.py` to add `live-opportunities fetch` with test/prod guard.
- Create `tests/test_live_opportunities.py` for model, repository, grouping, runner, and dry-run behavior.
- Create `tests/test_opportunity_identity.py` for canonical identity helpers.
- Create `tests/test_grants_gov.py` for Grants.gov query, parser, and source runner behavior.
- Create `tests/test_rss_live_sources.py` for NIH/NSF RSS parser behavior.
- Modify `tests/test_cli.py` for live fetch CLI dry-run, missing-profile, unknown-source, and prod-guard behavior.

## Data Contract

`LiveOpportunity.source_system` values:

- `grants_gov`
- `nih_guide`
- `nsf_funding`
- `nsf_due_dates`

`LiveOpportunity.status` stores source-native status when available and normalized feed labels when not available:

- Grants.gov: API `oppStatus`, such as `posted` or `forecasted`.
- NIH Guide RSS: `posted`.
- NSF Funding RSS: `posted`.
- NSF Due Dates RSS: `upcoming_due_date`.

`OpportunityAlias.match_basis` values:

- `opportunity_number`
- `source_number`
- `canonical_url`
- `title_close_date`

`OpportunityAlias.confidence` values:

- `1.0` for exact stable opportunity/program/notice number.
- `0.95` for source opportunity number from Grants.gov when canonical number is unavailable.
- `0.9` for canonical URL.
- `0.7` for conservative agency + normalized title + close date fallback.

---

### Task 1: Live Opportunity Storage Models and Repositories

**Files:**
- Modify: `src/grant_radar/schema.sql`
- Modify: `src/grant_radar/models.py`
- Modify: `src/grant_radar/repositories.py`
- Test: `tests/test_live_opportunities.py`

- [ ] **Step 1: Write failing storage tests**

Create `tests/test_live_opportunities.py` with these tests:

```python
import dataclasses
import sqlite3
import tempfile
import unittest
from pathlib import Path

from grant_radar.config import AppPaths
from grant_radar.db import initialize_database
from grant_radar.models import LiveOpportunity, OpportunityAlias, OpportunityGroup, RawRecord
from grant_radar.repositories import (
    LiveOpportunityRepository,
    OpportunityGroupRepository,
    RawRecordRepository,
)


def sample_raw_record() -> RawRecord:
    return RawRecord(
        source_system="grants_gov",
        source_record_id="123456",
        official_url="https://www.grants.gov/search-results-detail/123456",
        fetched_at="2026-04-27T12:00:00Z",
        retrieval_query='{"keyword":"nanomedicine"}',
        raw_payload_path="raw/grants_gov/aa/item.json",
        parsed_fields_hash="a" * 64,
        parser_version="grants-gov:v1",
        source_status="parsed",
        content_sha256="b" * 64,
    )


def sample_opportunity(raw_record_id: int) -> LiveOpportunity:
    return LiveOpportunity(
        raw_record_id=raw_record_id,
        source_system="grants_gov",
        source_record_id="123456",
        official_url="https://www.grants.gov/search-results-detail/123456",
        title="Toward Translation of Nanotechnology Cancer Interventions",
        synopsis="Supports translational nanotechnology cancer interventions.",
        agency="NIH",
        mechanism="R01",
        applicant_types_json=("Higher Education",),
        eligibility_text="Public and private institutions of higher education are eligible.",
        posted_date="2026-04-20",
        close_date="2026-06-30",
        status="posted",
        parsed_fields_hash="a" * 64,
        parser_version="grants-gov:v1",
        parse_status="parsed",
        parse_notes=None,
    )


class LiveOpportunityStorageTests(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.paths = AppPaths.from_repo_root(Path(self.tmpdir.name))
        initialize_database(self.paths)
        self.raw_id = RawRecordRepository(self.paths).upsert(sample_raw_record())

    def tearDown(self):
        self.tmpdir.cleanup()

    def test_schema_has_grouping_tables(self):
        with sqlite3.connect(self.paths.database_path) as connection:
            rows = connection.execute(
                "select name from sqlite_master where type = 'table'"
            ).fetchall()
        table_names = {row[0] for row in rows}
        self.assertIn("opportunity_groups", table_names)
        self.assertIn("opportunity_aliases", table_names)

    def test_live_opportunity_repository_inserts_current_row(self):
        repository = LiveOpportunityRepository(self.paths)
        opportunity_id = repository.upsert(sample_opportunity(self.raw_id))

        loaded = repository.list_current()

        self.assertGreater(opportunity_id, 0)
        self.assertEqual(len(loaded), 1)
        self.assertEqual(loaded[0].source_record_id, "123456")
        self.assertEqual(loaded[0].applicant_types_json, ("Higher Education",))

    def test_live_opportunity_repository_is_idempotent_for_same_hash(self):
        repository = LiveOpportunityRepository(self.paths)
        first_id = repository.upsert(sample_opportunity(self.raw_id))
        second_id = repository.upsert(sample_opportunity(self.raw_id))

        self.assertEqual(first_id, second_id)
        self.assertEqual(repository.count_current("grants_gov", "123456"), 1)
        self.assertEqual(repository.count_all("grants_gov", "123456"), 1)

    def test_live_opportunity_repository_supersedes_changed_hash(self):
        repository = LiveOpportunityRepository(self.paths)
        repository.upsert(sample_opportunity(self.raw_id))
        changed = dataclasses.replace(
            sample_opportunity(self.raw_id),
            title="Changed title",
            parsed_fields_hash="c" * 64,
        )

        changed_id = repository.upsert(changed)
        loaded = repository.list_current()

        self.assertGreater(changed_id, 0)
        self.assertEqual(repository.count_current("grants_gov", "123456"), 1)
        self.assertEqual(repository.count_all("grants_gov", "123456"), 2)
        self.assertEqual(loaded[0].title, "Changed title")

    def test_group_repository_creates_group_and_alias(self):
        opportunity_repository = LiveOpportunityRepository(self.paths)
        opportunity_id = opportunity_repository.upsert(sample_opportunity(self.raw_id))
        group_repository = OpportunityGroupRepository(self.paths)
        group = OpportunityGroup(
            group_id="grp_rfa_ca_26_001",
            canonical_key="number:RFA-CA-26-001",
            canonical_opportunity_number="RFA-CA-26-001",
            agency="NIH",
            title="Toward Translation of Nanotechnology Cancer Interventions",
            status="posted",
        )
        alias = OpportunityAlias(
            group_id=group.group_id,
            live_opportunity_id=opportunity_id,
            source_system="grants_gov",
            source_record_id="123456",
            match_basis="opportunity_number",
            confidence=1.0,
        )

        group_repository.upsert_group(group)
        group_repository.upsert_alias(alias)

        aliases = group_repository.list_aliases(group.group_id)
        self.assertEqual(len(aliases), 1)
        self.assertEqual(aliases[0].source_system, "grants_gov")
        self.assertEqual(aliases[0].confidence, 1.0)
```

- [ ] **Step 2: Run storage tests to verify RED**

Run:

```bash
PYTHONPATH=src python3 -m unittest tests.test_live_opportunities.LiveOpportunityStorageTests -v
```

Expected: fail because `LiveOpportunity`, grouping models, repositories, and schema tables do not exist.

- [ ] **Step 3: Add schema tables**

Append to `src/grant_radar/schema.sql` after `live_opportunities` indexes:

```sql
create table if not exists opportunity_groups (
    group_id text primary key,
    canonical_key text not null unique,
    canonical_opportunity_number text,
    agency text,
    title text not null,
    status text not null,
    created_at text not null default current_timestamp,
    updated_at text not null default current_timestamp
);

create table if not exists opportunity_aliases (
    group_id text not null references opportunity_groups(group_id) on delete cascade,
    live_opportunity_id integer not null references live_opportunities(id) on delete cascade,
    source_system text not null,
    source_record_id text not null,
    match_basis text not null check(match_basis in (
        'opportunity_number',
        'source_number',
        'canonical_url',
        'title_close_date'
    )),
    confidence real not null check(confidence >= 0 and confidence <= 1),
    created_at text not null default current_timestamp,
    primary key(group_id, live_opportunity_id),
    unique(source_system, source_record_id)
);
```

- [ ] **Step 4: Add model dataclasses**

Append to `src/grant_radar/models.py`:

```python
@dataclass(frozen=True)
class LiveOpportunity:
    raw_record_id: int
    source_system: str
    source_record_id: str
    official_url: str
    title: str
    synopsis: str | None
    agency: str | None
    mechanism: str | None
    applicant_types_json: tuple[str, ...]
    eligibility_text: str | None
    posted_date: str | None
    close_date: str | None
    status: str
    parsed_fields_hash: str
    parser_version: str
    parse_status: ParseStatus
    parse_notes: str | None

    def __post_init__(self) -> None:
        if self.raw_record_id < 0:
            raise ValueError("raw_record_id must be non-negative")
        if not self.source_system:
            raise ValueError("source_system is required")
        if not self.source_record_id:
            raise ValueError("source_record_id is required")
        if not self.official_url.startswith(("http://", "https://")):
            raise ValueError(f"official_url must be an HTTP URL: {self.official_url}")
        if not self.title:
            raise ValueError("title is required")
        if not self.status:
            raise ValueError("status is required")
        if len(self.parsed_fields_hash) != 64:
            raise ValueError("parsed_fields_hash must be a SHA-256 hex digest")
        if not self.parser_version:
            raise ValueError("parser_version is required")
        if self.parse_status not in ("parsed", "partial", "parse_error"):
            raise ValueError(f"invalid parse_status: {self.parse_status}")


@dataclass(frozen=True)
class OpportunityGroup:
    group_id: str
    canonical_key: str
    canonical_opportunity_number: str | None
    agency: str | None
    title: str
    status: str

    def __post_init__(self) -> None:
        if not self.group_id:
            raise ValueError("group_id is required")
        if not self.canonical_key:
            raise ValueError("canonical_key is required")
        if not self.title:
            raise ValueError("title is required")
        if not self.status:
            raise ValueError("status is required")


@dataclass(frozen=True)
class OpportunityAlias:
    group_id: str
    live_opportunity_id: int
    source_system: str
    source_record_id: str
    match_basis: str
    confidence: float

    def __post_init__(self) -> None:
        if not self.group_id:
            raise ValueError("group_id is required")
        if self.live_opportunity_id < 1:
            raise ValueError("live_opportunity_id must be positive")
        if not self.source_system:
            raise ValueError("source_system is required")
        if not self.source_record_id:
            raise ValueError("source_record_id is required")
        if self.match_basis not in (
            "opportunity_number",
            "source_number",
            "canonical_url",
            "title_close_date",
        ):
            raise ValueError(f"invalid match_basis: {self.match_basis}")
        if self.confidence < 0 or self.confidence > 1:
            raise ValueError("confidence must be between 0 and 1")
```

- [ ] **Step 5: Add repositories**

Modify `src/grant_radar/repositories.py` to import the new models and add helpers:

```python
from grant_radar.models import (
    EligibilityRule,
    HistoricalAward,
    LiveOpportunity,
    OpportunityAlias,
    OpportunityGroup,
    RawRecord,
    ResearchProfile,
)
```

Add row conversion and repositories after `HistoricalAwardRepository`:

```python
def live_opportunity_from_row(row) -> LiveOpportunity:
    return LiveOpportunity(
        raw_record_id=row[0],
        source_system=row[1],
        source_record_id=row[2],
        official_url=row[3],
        title=row[4],
        synopsis=row[5],
        agency=row[6],
        mechanism=row[7],
        applicant_types_json=tuple(json.loads(row[8])),
        eligibility_text=row[9],
        posted_date=row[10],
        close_date=row[11],
        status=row[12],
        parsed_fields_hash=row[13],
        parser_version=row[14],
        parse_status=row[15],
        parse_notes=row[16],
    )


class LiveOpportunityRepository:
    def __init__(self, paths: AppPaths):
        self.paths = paths

    def upsert(self, opportunity: LiveOpportunity) -> int:
        with connect(self.paths) as connection:
            exact = connection.execute(
                """
                select id, is_current
                from live_opportunities
                where source_system = ?
                  and source_record_id = ?
                  and parsed_fields_hash = ?
                  and parser_version = ?
                """,
                (
                    opportunity.source_system,
                    opportunity.source_record_id,
                    opportunity.parsed_fields_hash,
                    opportunity.parser_version,
                ),
            ).fetchone()
            if exact is not None and exact[1] == 1:
                return int(exact[0])

            connection.execute(
                """
                update live_opportunities
                set is_current = 0,
                    superseded_at = current_timestamp
                where source_system = ?
                  and source_record_id = ?
                  and is_current = 1
                """,
                (opportunity.source_system, opportunity.source_record_id),
            )

            if exact is not None:
                connection.execute(
                    """
                    update live_opportunities
                    set is_current = 1,
                        superseded_at = null
                    where id = ?
                    """,
                    (exact[0],),
                )
                return int(exact[0])

            connection.execute(
                """
                insert into live_opportunities (
                    raw_record_id,
                    source_system,
                    source_record_id,
                    official_url,
                    title,
                    synopsis,
                    agency,
                    mechanism,
                    applicant_types_json,
                    eligibility_text,
                    posted_date,
                    close_date,
                    status,
                    parsed_fields_hash,
                    parser_version,
                    parse_status,
                    parse_notes,
                    is_current
                ) values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    opportunity.raw_record_id,
                    opportunity.source_system,
                    opportunity.source_record_id,
                    opportunity.official_url,
                    opportunity.title,
                    opportunity.synopsis,
                    opportunity.agency,
                    opportunity.mechanism,
                    json.dumps(list(opportunity.applicant_types_json), sort_keys=True),
                    opportunity.eligibility_text,
                    opportunity.posted_date,
                    opportunity.close_date,
                    opportunity.status,
                    opportunity.parsed_fields_hash,
                    opportunity.parser_version,
                    opportunity.parse_status,
                    opportunity.parse_notes,
                    1,
                ),
            )
            row = connection.execute(
                """
                select id
                from live_opportunities
                where source_system = ?
                  and source_record_id = ?
                  and parsed_fields_hash = ?
                  and parser_version = ?
                """,
                (
                    opportunity.source_system,
                    opportunity.source_record_id,
                    opportunity.parsed_fields_hash,
                    opportunity.parser_version,
                ),
            ).fetchone()
        return int(row[0])

    def list_current(self) -> list[LiveOpportunity]:
        with connect(self.paths) as connection:
            rows = connection.execute(
                """
                select
                    raw_record_id,
                    source_system,
                    source_record_id,
                    official_url,
                    title,
                    synopsis,
                    agency,
                    mechanism,
                    applicant_types_json,
                    eligibility_text,
                    posted_date,
                    close_date,
                    status,
                    parsed_fields_hash,
                    parser_version,
                    parse_status,
                    parse_notes
                from live_opportunities
                where is_current = 1
                order by source_system, source_record_id
                """
            ).fetchall()
        return [live_opportunity_from_row(row) for row in rows]

    def count_current(self, source_system: str, source_record_id: str) -> int:
        with connect(self.paths) as connection:
            row = connection.execute(
                """
                select count(*)
                from live_opportunities
                where source_system = ?
                  and source_record_id = ?
                  and is_current = 1
                """,
                (source_system, source_record_id),
            ).fetchone()
        return int(row[0])

    def count_all(self, source_system: str, source_record_id: str) -> int:
        with connect(self.paths) as connection:
            row = connection.execute(
                """
                select count(*)
                from live_opportunities
                where source_system = ?
                  and source_record_id = ?
                """,
                (source_system, source_record_id),
            ).fetchone()
        return int(row[0])


class OpportunityGroupRepository:
    def __init__(self, paths: AppPaths):
        self.paths = paths

    def upsert_group(self, group: OpportunityGroup) -> str:
        with connect(self.paths) as connection:
            connection.execute(
                """
                insert into opportunity_groups (
                    group_id,
                    canonical_key,
                    canonical_opportunity_number,
                    agency,
                    title,
                    status
                ) values (?, ?, ?, ?, ?, ?)
                on conflict(canonical_key) do update set
                    canonical_opportunity_number = excluded.canonical_opportunity_number,
                    agency = excluded.agency,
                    title = excluded.title,
                    status = excluded.status,
                    updated_at = current_timestamp
                """,
                (
                    group.group_id,
                    group.canonical_key,
                    group.canonical_opportunity_number,
                    group.agency,
                    group.title,
                    group.status,
                ),
            )
            row = connection.execute(
                "select group_id from opportunity_groups where canonical_key = ?",
                (group.canonical_key,),
            ).fetchone()
        return str(row[0])

    def upsert_alias(self, alias: OpportunityAlias) -> None:
        with connect(self.paths) as connection:
            connection.execute(
                """
                insert into opportunity_aliases (
                    group_id,
                    live_opportunity_id,
                    source_system,
                    source_record_id,
                    match_basis,
                    confidence
                ) values (?, ?, ?, ?, ?, ?)
                on conflict(source_system, source_record_id) do update set
                    group_id = excluded.group_id,
                    live_opportunity_id = excluded.live_opportunity_id,
                    match_basis = excluded.match_basis,
                    confidence = excluded.confidence
                """,
                (
                    alias.group_id,
                    alias.live_opportunity_id,
                    alias.source_system,
                    alias.source_record_id,
                    alias.match_basis,
                    alias.confidence,
                ),
            )

    def list_aliases(self, group_id: str) -> list[OpportunityAlias]:
        with connect(self.paths) as connection:
            rows = connection.execute(
                """
                select
                    group_id,
                    live_opportunity_id,
                    source_system,
                    source_record_id,
                    match_basis,
                    confidence
                from opportunity_aliases
                where group_id = ?
                order by source_system, source_record_id
                """,
                (group_id,),
            ).fetchall()
        return [OpportunityAlias(*row) for row in rows]
```

- [ ] **Step 6: Run storage tests to verify GREEN**

Run:

```bash
PYTHONPATH=src python3 -m unittest tests.test_live_opportunities.LiveOpportunityStorageTests -v
```

Expected: pass.

- [ ] **Step 7: Run schema regression tests**

Run:

```bash
PYTHONPATH=src python3 -m unittest tests.test_db_schema -v
```

Expected: pass.

- [ ] **Step 8: Commit**

Run:

```bash
git add src/grant_radar/schema.sql src/grant_radar/models.py src/grant_radar/repositories.py tests/test_live_opportunities.py
git commit -m "feat: add live opportunity storage"
```

---

### Task 2: Opportunity Identity and Canonical Grouping

**Files:**
- Create: `src/grant_radar/opportunity_identity.py`
- Modify: `tests/test_live_opportunities.py`
- Test: `tests/test_opportunity_identity.py`

- [ ] **Step 1: Write failing identity helper tests**

Create `tests/test_opportunity_identity.py`:

```python
import unittest

from grant_radar.models import LiveOpportunity
from grant_radar.opportunity_identity import (
    build_group_id,
    canonical_url_key,
    group_key_for_opportunity,
    normalize_opportunity_number,
    normalize_title,
)


def opportunity(**overrides) -> LiveOpportunity:
    payload = dict(
        raw_record_id=1,
        source_system="nih_guide",
        source_record_id="PAR-26-123",
        official_url="https://grants.nih.gov/grants/guide/pa-files/PAR-26-123.html",
        title="PAR-26-123 Nanomedicine Delivery Program",
        synopsis="Nanomedicine delivery opportunity.",
        agency="NIH",
        mechanism="R01",
        applicant_types_json=(),
        eligibility_text=None,
        posted_date="2026-04-20",
        close_date="2026-06-30",
        status="posted",
        parsed_fields_hash="a" * 64,
        parser_version="nih-guide:v1",
        parse_status="parsed",
        parse_notes=None,
    )
    payload.update(overrides)
    return LiveOpportunity(**payload)


class OpportunityIdentityTests(unittest.TestCase):
    def test_normalize_opportunity_number_extracts_nih_numbers(self):
        self.assertEqual(normalize_opportunity_number("RFA-CA-26-001"), "RFA-CA-26-001")
        self.assertEqual(normalize_opportunity_number("pa-files/par-26-123.html"), "PAR-26-123")
        self.assertEqual(normalize_opportunity_number("Notice NOT-AG-26-005"), "NOT-AG-26-005")

    def test_normalize_opportunity_number_extracts_nsf_numbers(self):
        self.assertEqual(normalize_opportunity_number("NSF 24-608 Safe-OSE"), "NSF 24-608")
        self.assertEqual(normalize_opportunity_number("/pd26-366y"), "PD 26-366Y")

    def test_canonical_url_key_removes_query_and_fragment(self):
        self.assertEqual(
            canonical_url_key("https://www.nsf.gov/funding/opportunities/safe-ose?x=1#top"),
            "url:https://www.nsf.gov/funding/opportunities/safe-ose",
        )

    def test_normalize_title_for_fallback_key(self):
        self.assertEqual(
            normalize_title(" Toward Translation: Nanotechnology Cancer Interventions! "),
            "toward translation nanotechnology cancer interventions",
        )

    def test_group_key_prefers_stable_opportunity_number(self):
        result = group_key_for_opportunity(opportunity())
        self.assertEqual(result.canonical_key, "number:PAR-26-123")
        self.assertEqual(result.canonical_opportunity_number, "PAR-26-123")
        self.assertEqual(result.match_basis, "opportunity_number")
        self.assertEqual(result.confidence, 1.0)

    def test_group_key_uses_url_when_no_number_exists(self):
        result = group_key_for_opportunity(
            opportunity(
                source_record_id="abc",
                official_url="https://example.gov/path/opportunity?utm=x",
                title="Nanomedicine Delivery Program",
            )
        )
        self.assertEqual(result.canonical_key, "url:https://example.gov/path/opportunity")
        self.assertEqual(result.match_basis, "canonical_url")
        self.assertEqual(result.confidence, 0.9)

    def test_group_key_uses_title_close_date_when_url_is_unstable(self):
        result = group_key_for_opportunity(
            opportunity(
                source_record_id="abc",
                official_url="https://example.gov/search?id=abc",
                title="Nanomedicine Delivery Program",
                agency="NIH",
                close_date="2026-06-30",
            ),
            allow_title_fallback=True,
        )
        self.assertEqual(result.canonical_key, "title:NIH:nanomedicine delivery program:2026-06-30")
        self.assertEqual(result.match_basis, "title_close_date")
        self.assertEqual(result.confidence, 0.7)

    def test_build_group_id_is_deterministic(self):
        self.assertEqual(build_group_id("number:PAR-26-123"), build_group_id("number:PAR-26-123"))
        self.assertTrue(build_group_id("number:PAR-26-123").startswith("grp_"))
```

- [ ] **Step 2: Run identity tests to verify RED**

Run:

```bash
PYTHONPATH=src python3 -m unittest tests.test_opportunity_identity -v
```

Expected: fail because `grant_radar.opportunity_identity` does not exist.

- [ ] **Step 3: Implement identity helpers**

Create `src/grant_radar/opportunity_identity.py`:

```python
import hashlib
import re
from dataclasses import dataclass
from urllib.parse import urlsplit, urlunsplit

from grant_radar.models import LiveOpportunity


NIH_NUMBER_RE = re.compile(r"\b(RFA-[A-Z]{2}-\d{2}-\d{3}|PAR-\d{2}-\d{3}|PA-\d{2}-\d{3}|NOT-[A-Z]{2}-\d{2}-\d{3})\b", re.IGNORECASE)
NSF_NUMBER_RE = re.compile(r"\bNSF[ -]?(\d{2})[- ](\d{3})\b", re.IGNORECASE)
NSF_PD_RE = re.compile(r"\bPD[ -]?(\d{2})[- ]?([A-Z0-9]+)\b", re.IGNORECASE)


@dataclass(frozen=True)
class OpportunityGroupKey:
    canonical_key: str
    canonical_opportunity_number: str | None
    match_basis: str
    confidence: float


def normalize_opportunity_number(value: str | None) -> str | None:
    if not value:
        return None
    text = value.upper().replace("_", "-")
    nih = NIH_NUMBER_RE.search(text)
    if nih:
        return nih.group(1).upper()
    nsf = NSF_NUMBER_RE.search(text)
    if nsf:
        return f"NSF {nsf.group(1)}-{nsf.group(2)}"
    pd = NSF_PD_RE.search(text)
    if pd:
        return f"PD {pd.group(1)}-{pd.group(2).upper()}"
    return None


def normalize_title(value: str) -> str:
    normalized = re.sub(r"[^a-zA-Z0-9]+", " ", value.lower())
    return " ".join(normalized.split())


def canonical_url_key(url: str) -> str:
    parts = urlsplit(url)
    path = parts.path.rstrip("/") or "/"
    canonical = urlunsplit((parts.scheme.lower(), parts.netloc.lower(), path, "", ""))
    return f"url:{canonical}"


def url_looks_like_stable_opportunity(url: str) -> bool:
    lowered = url.lower()
    stable_fragments = (
        "/grants/guide/",
        "/funding/opportunities/",
        "search-results-detail",
    )
    return any(fragment in lowered for fragment in stable_fragments)


def group_key_for_opportunity(
    opportunity: LiveOpportunity,
    allow_title_fallback: bool = False,
) -> OpportunityGroupKey:
    combined = " ".join(
        part
        for part in (
            opportunity.source_record_id,
            opportunity.official_url,
            opportunity.title,
        )
        if part
    )
    number = normalize_opportunity_number(combined)
    if number:
        return OpportunityGroupKey(
            canonical_key=f"number:{number}",
            canonical_opportunity_number=number,
            match_basis="opportunity_number",
            confidence=1.0,
        )
    if opportunity.source_system == "grants_gov" and opportunity.source_record_id:
        return OpportunityGroupKey(
            canonical_key=f"source_number:grants_gov:{opportunity.source_record_id}",
            canonical_opportunity_number=None,
            match_basis="source_number",
            confidence=0.95,
        )
    if url_looks_like_stable_opportunity(opportunity.official_url):
        return OpportunityGroupKey(
            canonical_key=canonical_url_key(opportunity.official_url),
            canonical_opportunity_number=None,
            match_basis="canonical_url",
            confidence=0.9,
        )
    if allow_title_fallback and opportunity.agency and opportunity.close_date:
        return OpportunityGroupKey(
            canonical_key=(
                f"title:{opportunity.agency}:{normalize_title(opportunity.title)}:"
                f"{opportunity.close_date}"
            ),
            canonical_opportunity_number=None,
            match_basis="title_close_date",
            confidence=0.7,
        )
    return OpportunityGroupKey(
        canonical_key=canonical_url_key(opportunity.official_url),
        canonical_opportunity_number=None,
        match_basis="canonical_url",
        confidence=0.9,
    )


def build_group_id(canonical_key: str) -> str:
    digest = hashlib.sha256(canonical_key.encode("utf-8")).hexdigest()[:16]
    return f"grp_{digest}"
```

- [ ] **Step 4: Add grouping integration test**

Append to `tests/test_live_opportunities.py`:

```python
from grant_radar.live_opportunities import assign_group_for_opportunity


class OpportunityGroupingIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.paths = AppPaths.from_repo_root(Path(self.tmpdir.name))
        initialize_database(self.paths)
        self.raw_id = RawRecordRepository(self.paths).upsert(sample_raw_record())

    def tearDown(self):
        self.tmpdir.cleanup()

    def test_assign_group_for_opportunity_aliases_duplicate_sources(self):
        opportunity_repository = LiveOpportunityRepository(self.paths)
        first = dataclasses.replace(
            sample_opportunity(self.raw_id),
            source_system="grants_gov",
            source_record_id="123456",
            title="RFA-CA-26-001 Nanotechnology Cancer Interventions",
        )
        second = dataclasses.replace(
            sample_opportunity(self.raw_id),
            source_system="nih_guide",
            source_record_id="RFA-CA-26-001",
            official_url="https://grants.nih.gov/grants/guide/rfa-files/RFA-CA-26-001.html",
            title="RFA-CA-26-001 Nanotechnology Cancer Interventions",
        )
        first_id = opportunity_repository.upsert(first)
        second_id = opportunity_repository.upsert(second)

        first_group = assign_group_for_opportunity(self.paths, first_id, first)
        second_group = assign_group_for_opportunity(self.paths, second_id, second)

        aliases = OpportunityGroupRepository(self.paths).list_aliases(first_group)
        self.assertEqual(first_group, second_group)
        self.assertEqual({alias.live_opportunity_id for alias in aliases}, {first_id, second_id})
```

- [ ] **Step 5: Run grouping integration test to verify RED**

Run:

```bash
PYTHONPATH=src python3 -m unittest tests.test_live_opportunities.OpportunityGroupingIntegrationTests -v
```

Expected: fail because `assign_group_for_opportunity` does not exist.

- [ ] **Step 6: Implement grouping assignment**

Create `src/grant_radar/live_opportunities.py` with grouping primitives:

```python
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
```

- [ ] **Step 7: Run identity and grouping tests to verify GREEN**

Run:

```bash
PYTHONPATH=src python3 -m unittest tests.test_opportunity_identity tests.test_live_opportunities.OpportunityGroupingIntegrationTests -v
```

Expected: pass.

- [ ] **Step 8: Commit**

Run:

```bash
git add src/grant_radar/opportunity_identity.py src/grant_radar/live_opportunities.py tests/test_opportunity_identity.py tests/test_live_opportunities.py
git commit -m "feat: add opportunity grouping identity"
```

---

### Task 3: Grants.gov Connector

**Files:**
- Create: `src/grant_radar/grants_gov.py`
- Modify: `src/grant_radar/live_opportunities.py`
- Test: `tests/test_grants_gov.py`

- [ ] **Step 1: Write failing Grants.gov tests**

Create `tests/test_grants_gov.py`:

```python
import json
import tempfile
import unittest
from pathlib import Path

from grant_radar.config import AppPaths
from grant_radar.db import initialize_database
from grant_radar.grants_gov import (
    GrantsGovClient,
    GrantsGovParser,
    GrantsGovQueryBuilder,
    run_grants_gov_source,
)
from grant_radar.profiles import profile_from_dict
from grant_radar.repositories import ResearchProfileRepository


VALID_PROFILE = {
    "profile_id": "deer-profile-test",
    "generated_at": "2026-04-27T12:00:00Z",
    "wiki_commit": "abc123",
    "generator_version": "profile-builder:test",
    "topic_terms": ["nanomedicine", "drug delivery"],
    "query_families": [
        {
            "name": "nanomedicine_translation",
            "terms": ["nanomedicine", "nanotechnology cancer", "drug delivery"],
            "source_refs": ["deer-wiki/topics/nanocapsule-platform.md"],
        }
    ],
    "source_refs": ["deer-wiki/index.md"],
    "embedding_refs": [],
    "academic_track": {"agencies": ["NIH", "NSF"], "pi_eligible": True},
    "startup_track": {"mechanisms": ["SBIR", "STTR"]},
    "eligibility_refs": ["deer-wiki/sources/S15-eligibility-profile.md"],
    "negative_filters": [],
}


def sample_search_hit():
    return {
        "id": "354058",
        "number": "PAR-26-123",
        "title": "Toward Translation of Nanotechnology Cancer Interventions",
        "agency": "National Institutes of Health",
        "agencyCode": "HHS-NIH11",
        "openDate": "04/20/2026",
        "closeDate": "06/30/2026",
        "oppStatus": "posted",
        "docType": "synopsis",
        "cfdaList": ["93.859"],
    }


def sample_response():
    return {
        "errorcode": 0,
        "msg": "success",
        "data": {
            "oppHits": [sample_search_hit()],
            "hitCount": 1,
        },
    }


class FakeGrantsGovClient:
    def __init__(self, responses):
        self.responses = list(responses)
        self.requests = []

    def search(self, payload):
        self.requests.append(payload)
        return self.responses.pop(0)


class GrantsGovTests(unittest.TestCase):
    def test_query_builder_uses_profile_query_families(self):
        profile = profile_from_dict(VALID_PROFILE)
        builder = GrantsGovQueryBuilder(page_size=25)

        planned = builder.build(profile)

        self.assertEqual(len(planned), 1)
        self.assertEqual(planned[0].query_family_name, "nanomedicine_translation")
        self.assertIn("nanomedicine", planned[0].payload["keyword"])
        self.assertEqual(planned[0].payload["rows"], 25)
        self.assertEqual(planned[0].payload["oppStatuses"], "forecasted|posted")

    def test_parser_maps_search_hit_to_live_opportunity(self):
        parser = GrantsGovParser()

        parsed = parser.parse_hit(sample_search_hit(), raw_record_id=42)

        self.assertEqual(parsed.source_system, "grants_gov")
        self.assertEqual(parsed.source_record_id, "354058")
        self.assertEqual(parsed.title, "Toward Translation of Nanotechnology Cancer Interventions")
        self.assertEqual(parsed.agency, "NIH")
        self.assertEqual(parsed.status, "posted")
        self.assertEqual(parsed.posted_date, "2026-04-20")
        self.assertEqual(parsed.close_date, "2026-06-30")
        self.assertEqual(parsed.parse_status, "partial")
        self.assertEqual(len(parsed.parsed_fields_hash), 64)

    def test_source_runner_stores_raw_opportunity_and_group(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = AppPaths.from_repo_root(Path(tmpdir))
            initialize_database(paths)
            ResearchProfileRepository(paths).upsert(profile_from_dict(VALID_PROFILE))
            summary = run_grants_gov_source(
                paths,
                client=FakeGrantsGovClient([sample_response()]),
                fetched_at="2026-04-27T12:00:00Z",
                max_pages=1,
                page_size=1,
                dry_run=False,
            )

            self.assertEqual(summary.sources_fetched, 1)
            self.assertEqual(summary.items_seen, 1)
            self.assertEqual(summary.raw_records_written, 1)
            self.assertEqual(summary.opportunities_partial, 1)
            self.assertEqual(summary.groups_assigned, 1)
            self.assertTrue(next(paths.raw_dir.rglob("*.json")).exists())

    def test_source_runner_dry_run_makes_no_writes_or_client_requests(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = AppPaths.from_repo_root(Path(tmpdir))
            initialize_database(paths)
            ResearchProfileRepository(paths).upsert(profile_from_dict(VALID_PROFILE))
            client = FakeGrantsGovClient([sample_response()])

            summary = run_grants_gov_source(
                paths,
                client=client,
                fetched_at="2026-04-27T12:00:00Z",
                max_pages=1,
                page_size=1,
                dry_run=True,
            )

            self.assertEqual(client.requests, [])
            self.assertEqual(summary.sources_fetched, 0)
            self.assertEqual(summary.items_seen, 0)
            self.assertFalse(paths.raw_dir.exists())
```

- [ ] **Step 2: Run Grants.gov tests to verify RED**

Run:

```bash
PYTHONPATH=src python3 -m unittest tests.test_grants_gov -v
```

Expected: fail because `grant_radar.grants_gov` does not exist.

- [ ] **Step 3: Implement Grants.gov connector**

Create `src/grant_radar/grants_gov.py`:

```python
import hashlib
import json
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from urllib.request import Request, urlopen

from grant_radar.config import AppPaths
from grant_radar.live_opportunities import LiveFetchSummary, assign_group_for_opportunity
from grant_radar.models import LiveOpportunity, RawRecord
from grant_radar.profiles import require_research_profile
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
        for family in profile.query_families:
            terms = tuple(family.get("terms", ())) or profile.topic_terms
            keyword = " OR ".join(str(term) for term in terms if str(term).strip())
            if not keyword:
                continue
            planned.append(
                GrantsGovPlannedQuery(
                    query_family_name=str(family.get("name", "unnamed_query_family")),
                    payload={
                        "keyword": keyword,
                        "oppStatuses": "forecasted|posted",
                        "rows": self.page_size,
                        "startRecordNum": 0,
                    },
                )
            )
        return planned


class GrantsGovClient:
    def search(self, payload: dict[str, Any]) -> dict[str, Any]:
        request = Request(
            GRANTS_GOV_SEARCH_URL,
            data=json.dumps(payload, sort_keys=True).encode("utf-8"),
            headers={"Content-Type": "application/json", "User-Agent": "grant-radar/0.1"},
            method="POST",
        )
        with urlopen(request, timeout=30) as response:
            body = response.read()
        return json.loads(body.decode("utf-8"))


def grants_gov_detail_url(record_id: str) -> str:
    return f"https://www.grants.gov/search-results-detail/{record_id}"


def parse_mmddyyyy(value: str | None) -> str | None:
    if not value:
        return None
    return datetime.strptime(value, "%m/%d/%Y").date().isoformat()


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
        digest = hashlib.sha256(json.dumps(parsed_payload, sort_keys=True).encode("utf-8")).hexdigest()
        notes = []
        if not hit.get("number"):
            notes.append("missing opportunity number")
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
            parse_notes="; ".join(notes) if notes else "summary search result lacks full synopsis and eligibility text",
        )


def _hits_from_response(response: dict[str, Any]) -> list[dict[str, Any]]:
    data = response.get("data") if isinstance(response.get("data"), dict) else {}
    hits = data.get("oppHits") or response.get("oppHits") or []
    return [hit for hit in hits if isinstance(hit, dict)]


def run_grants_gov_source(
    paths: AppPaths,
    client: GrantsGovClient | None = None,
    fetched_at: str | None = None,
    max_pages: int | None = 1,
    page_size: int = 25,
    dry_run: bool = False,
) -> LiveFetchSummary:
    profile = require_research_profile(paths)
    planned = GrantsGovQueryBuilder(page_size=page_size).build(profile)
    if dry_run:
        return LiveFetchSummary(profile_id=profile.profile_id, sources_planned=("grants_gov",))
    if max_pages is None or max_pages < 1:
        raise ValueError("max_pages must be positive for Grants.gov fetch")
    active_client = client or GrantsGovClient()
    parser = GrantsGovParser()
    raw_repository = RawRecordRepository(paths)
    opportunity_repository = LiveOpportunityRepository(paths)
    fetched = fetched_at or datetime.utcnow().replace(microsecond=0).isoformat() + "Z"
    items_seen = 0
    raw_written = 0
    parsed_count = 0
    partial_count = 0
    groups = 0
    errors = []
    for planned_query in planned:
        for page in range(max_pages):
            payload = dict(planned_query.payload)
            payload["startRecordNum"] = page * page_size
            response = active_client.search(payload)
            hits = _hits_from_response(response)
            if not hits:
                break
            for hit in hits:
                items_seen += 1
                source_record_id = str(hit.get("id") or "").strip() or f"missing-id-{items_seen}"
                item_bytes = json.dumps(hit, sort_keys=True).encode("utf-8")
                raw_result = write_raw_payload(
                    paths,
                    source_system="grants_gov",
                    source_record_id=source_record_id,
                    fetched_at=fetched,
                    content_type="application/json",
                    payload=item_bytes,
                )
                raw_record_id = raw_repository.upsert(
                    RawRecord(
                        source_system="grants_gov",
                        source_record_id=source_record_id,
                        official_url=grants_gov_detail_url(source_record_id),
                        fetched_at=fetched,
                        retrieval_query=json.dumps(payload, sort_keys=True),
                        raw_payload_path=str(raw_result.relative_path),
                        parsed_fields_hash=None,
                        parser_version=GRANTS_GOV_PARSER_VERSION,
                        source_status="fetched",
                        content_sha256=raw_result.sha256,
                    )
                )
                raw_written += 1
                try:
                    opportunity = parser.parse_hit(hit, raw_record_id=raw_record_id)
                    opportunity_id = opportunity_repository.upsert(opportunity)
                    assign_group_for_opportunity(paths, opportunity_id, opportunity)
                    if opportunity.parse_status == "parsed":
                        parsed_count += 1
                    else:
                        partial_count += 1
                    groups += 1
                except ValueError as error:
                    errors.append(str(error))
    return LiveFetchSummary(
        profile_id=profile.profile_id,
        sources_planned=("grants_gov",),
        sources_fetched=1 if planned else 0,
        items_seen=items_seen,
        raw_records_written=raw_written,
        opportunities_parsed=parsed_count,
        opportunities_partial=partial_count,
        groups_assigned=groups,
        errors=tuple(errors),
    )
```

- [ ] **Step 4: Run Grants.gov tests to verify GREEN**

Run:

```bash
PYTHONPATH=src python3 -m unittest tests.test_grants_gov -v
```

Expected: pass.

- [ ] **Step 5: Run storage and identity regression tests**

Run:

```bash
PYTHONPATH=src python3 -m unittest tests.test_live_opportunities tests.test_opportunity_identity -v
```

Expected: pass.

- [ ] **Step 6: Commit**

Run:

```bash
git add src/grant_radar/grants_gov.py src/grant_radar/live_opportunities.py tests/test_grants_gov.py
git commit -m "feat: add grants gov live connector"
```

---

### Task 4: RSS Live Source Connectors

**Files:**
- Create: `src/grant_radar/rss_live_sources.py`
- Test: `tests/test_rss_live_sources.py`

- [ ] **Step 1: Write failing RSS tests**

Create `tests/test_rss_live_sources.py`:

```python
import tempfile
import unittest
from pathlib import Path

from grant_radar.config import AppPaths
from grant_radar.db import initialize_database
from grant_radar.profiles import profile_from_dict
from grant_radar.repositories import ResearchProfileRepository
from grant_radar.rss_live_sources import (
    RssClient,
    parse_nih_guide_item,
    parse_nsf_due_date_item,
    parse_nsf_funding_item,
    parse_rss_items,
    run_rss_live_source,
)
from tests.test_grants_gov import VALID_PROFILE


NIH_RSS = b'''<?xml version="1.0"?>
<rss version="2.0"><channel>
<item>
<title>PAR-26-123 Nanomedicine Delivery Program</title>
<link>https://grants.nih.gov/grants/guide/pa-files/PAR-26-123.html</link>
<description>Supports nanomedicine and drug delivery.</description>
<pubDate>Fri, 24 Apr 2026 17:38:04 GMT</pubDate>
</item>
</channel></rss>'''

NSF_FUNDING_RSS = b'''<?xml version="1.0"?>
<rss version="2.0"><channel>
<item>
<title>Safety, Security, and Privacy of Open-Source Ecosystems (Safe-OSE)</title>
<link>https://www.nsf.gov/funding/opportunities/safe-ose-safety-security-privacy-open-source-ecosystems/nsf24-608</link>
<description>Supports translational open-source ecosystem security.</description>
<pubDate>Fri, 24 Apr 2026 18:24:33 GMT</pubDate>
</item>
</channel></rss>'''

NSF_DUE_RSS = b'''<?xml version="1.0"?>
<rss version="2.0"><channel>
<item>
<title>NSF 24-608 Safe-OSE due date</title>
<link>https://www.nsf.gov/funding/opportunities/safe-ose-safety-security-privacy-open-source-ecosystems/nsf24-608</link>
<description>Full Proposal Deadline Date: June 30, 2026</description>
<pubDate>Fri, 24 Apr 2026 18:24:33 GMT</pubDate>
</item>
</channel></rss>'''


class FakeRssClient:
    def __init__(self, body):
        self.body = body
        self.requests = []

    def fetch(self, url):
        self.requests.append(url)
        return self.body


class RssLiveSourceTests(unittest.TestCase):
    def test_parse_rss_items_extracts_item_fields(self):
        items = parse_rss_items(NIH_RSS)
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["title"], "PAR-26-123 Nanomedicine Delivery Program")
        self.assertEqual(items[0]["link"], "https://grants.nih.gov/grants/guide/pa-files/PAR-26-123.html")

    def test_nih_parser_extracts_notice_id(self):
        item = parse_rss_items(NIH_RSS)[0]
        parsed = parse_nih_guide_item(item, raw_record_id=42)
        self.assertEqual(parsed.source_system, "nih_guide")
        self.assertEqual(parsed.source_record_id, "PAR-26-123")
        self.assertEqual(parsed.agency, "NIH")
        self.assertEqual(parsed.status, "posted")
        self.assertEqual(parsed.posted_date, "2026-04-24")
        self.assertEqual(parsed.parse_status, "parsed")

    def test_nsf_funding_parser_extracts_program_number(self):
        item = parse_rss_items(NSF_FUNDING_RSS)[0]
        parsed = parse_nsf_funding_item(item, raw_record_id=42)
        self.assertEqual(parsed.source_system, "nsf_funding")
        self.assertEqual(parsed.source_record_id, "NSF 24-608")
        self.assertEqual(parsed.agency, "NSF")
        self.assertEqual(parsed.status, "posted")

    def test_nsf_due_date_parser_extracts_close_date(self):
        item = parse_rss_items(NSF_DUE_RSS)[0]
        parsed = parse_nsf_due_date_item(item, raw_record_id=42)
        self.assertEqual(parsed.source_system, "nsf_due_dates")
        self.assertEqual(parsed.source_record_id, "NSF 24-608")
        self.assertEqual(parsed.status, "upcoming_due_date")
        self.assertEqual(parsed.close_date, "2026-06-30")

    def test_rss_runner_filters_by_profile_terms_and_writes_records(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = AppPaths.from_repo_root(Path(tmpdir))
            initialize_database(paths)
            ResearchProfileRepository(paths).upsert(profile_from_dict(VALID_PROFILE))
            summary = run_rss_live_source(
                paths,
                source_name="nih_guide",
                feed_url="https://grants.nih.gov/grants/guide/newsfeed/fundingopps.xml",
                parser=parse_nih_guide_item,
                client=FakeRssClient(NIH_RSS),
                fetched_at="2026-04-27T12:00:00Z",
                dry_run=False,
            )

            self.assertEqual(summary.sources_fetched, 1)
            self.assertEqual(summary.items_seen, 1)
            self.assertEqual(summary.raw_records_written, 1)
            self.assertEqual(summary.opportunities_parsed, 1)
            self.assertEqual(summary.groups_assigned, 1)

    def test_rss_runner_dry_run_makes_no_client_request(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = AppPaths.from_repo_root(Path(tmpdir))
            initialize_database(paths)
            ResearchProfileRepository(paths).upsert(profile_from_dict(VALID_PROFILE))
            client = FakeRssClient(NIH_RSS)
            summary = run_rss_live_source(
                paths,
                source_name="nih_guide",
                feed_url="https://grants.nih.gov/grants/guide/newsfeed/fundingopps.xml",
                parser=parse_nih_guide_item,
                client=client,
                fetched_at="2026-04-27T12:00:00Z",
                dry_run=True,
            )

            self.assertEqual(client.requests, [])
            self.assertEqual(summary.sources_fetched, 0)
            self.assertEqual(summary.items_seen, 0)
```

- [ ] **Step 2: Run RSS tests to verify RED**

Run:

```bash
PYTHONPATH=src python3 -m unittest tests.test_rss_live_sources -v
```

Expected: fail because `grant_radar.rss_live_sources` does not exist.

- [ ] **Step 3: Implement RSS connector module**

Create `src/grant_radar/rss_live_sources.py`:

```python
import hashlib
import json
import re
import xml.etree.ElementTree as ET
from datetime import datetime
from email.utils import parsedate_to_datetime
from typing import Any, Callable
from urllib.request import Request, urlopen

from grant_radar.config import AppPaths
from grant_radar.live_opportunities import LiveFetchSummary, assign_group_for_opportunity
from grant_radar.models import LiveOpportunity, RawRecord
from grant_radar.opportunity_identity import normalize_opportunity_number
from grant_radar.profiles import require_research_profile
from grant_radar.raw_store import write_raw_payload
from grant_radar.repositories import LiveOpportunityRepository, RawRecordRepository


NIH_GUIDE_FEED_URL = "https://grants.nih.gov/grants/guide/newsfeed/fundingopps.xml"
NSF_FUNDING_FEED_URL = "https://www.nsf.gov/rss/rss_www_funding_pgm_annc_inf.xml"
NSF_DUE_DATES_FEED_URL = "https://www.nsf.gov/rss/rss_www_funding_upcoming.xml"


def parse_rss_items(body: bytes) -> list[dict[str, str]]:
    root = ET.fromstring(body)
    items = []
    for item in root.findall("./channel/item"):
        items.append(
            {
                "title": item.findtext("title") or "",
                "link": item.findtext("link") or "",
                "description": item.findtext("description") or "",
                "pubDate": item.findtext("pubDate") or "",
            }
        )
    return items


class RssClient:
    def fetch(self, url: str) -> bytes:
        request = Request(url, headers={"User-Agent": "grant-radar/0.1"})
        with urlopen(request, timeout=30) as response:
            return response.read()


def rss_pubdate_to_date(value: str) -> str | None:
    if not value:
        return None
    return parsedate_to_datetime(value).date().isoformat()


def stable_rss_source_id(item: dict[str, str]) -> str:
    number = normalize_opportunity_number(" ".join((item.get("title", ""), item.get("link", ""))))
    if number:
        return number
    digest = hashlib.sha256((item.get("link") or item.get("title") or "").encode("utf-8")).hexdigest()[:16]
    return f"rss-{digest}"


def parse_close_date_from_description(value: str) -> str | None:
    match = re.search(r"([A-Z][a-z]+\s+\d{1,2},\s+\d{4})", value)
    if not match:
        return None
    return datetime.strptime(match.group(1), "%B %d, %Y").date().isoformat()


def hash_rss_parsed_payload(payload: dict[str, Any]) -> str:
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode("utf-8")).hexdigest()


def parse_nih_guide_item(item: dict[str, str], raw_record_id: int) -> LiveOpportunity:
    title = item.get("title", "").strip()
    link = item.get("link", "").strip()
    if not title:
        raise ValueError("NIH Guide RSS item missing title")
    if not link.startswith(("http://", "https://")):
        raise ValueError("NIH Guide RSS item missing official link")
    source_record_id = stable_rss_source_id(item)
    parsed_payload = {"source_record_id": source_record_id, **item}
    return LiveOpportunity(
        raw_record_id=raw_record_id,
        source_system="nih_guide",
        source_record_id=source_record_id,
        official_url=link,
        title=title,
        synopsis=item.get("description") or None,
        agency="NIH",
        mechanism=normalize_opportunity_number(title + " " + link),
        applicant_types_json=(),
        eligibility_text=None,
        posted_date=rss_pubdate_to_date(item.get("pubDate", "")),
        close_date=None,
        status="posted",
        parsed_fields_hash=hash_rss_parsed_payload(parsed_payload),
        parser_version="nih-guide-rss:v1",
        parse_status="parsed",
        parse_notes=None,
    )


def parse_nsf_funding_item(item: dict[str, str], raw_record_id: int) -> LiveOpportunity:
    title = item.get("title", "").strip()
    link = item.get("link", "").strip()
    if not title:
        raise ValueError("NSF Funding RSS item missing title")
    if not link.startswith(("http://", "https://")):
        raise ValueError("NSF Funding RSS item missing official link")
    source_record_id = stable_rss_source_id(item)
    parsed_payload = {"source_record_id": source_record_id, **item}
    return LiveOpportunity(
        raw_record_id=raw_record_id,
        source_system="nsf_funding",
        source_record_id=source_record_id,
        official_url=link,
        title=title,
        synopsis=item.get("description") or None,
        agency="NSF",
        mechanism=normalize_opportunity_number(title + " " + link),
        applicant_types_json=(),
        eligibility_text=None,
        posted_date=rss_pubdate_to_date(item.get("pubDate", "")),
        close_date=None,
        status="posted",
        parsed_fields_hash=hash_rss_parsed_payload(parsed_payload),
        parser_version="nsf-funding-rss:v1",
        parse_status="parsed",
        parse_notes=None,
    )


def parse_nsf_due_date_item(item: dict[str, str], raw_record_id: int) -> LiveOpportunity:
    parsed = parse_nsf_funding_item(item, raw_record_id)
    return LiveOpportunity(
        raw_record_id=parsed.raw_record_id,
        source_system="nsf_due_dates",
        source_record_id=parsed.source_record_id,
        official_url=parsed.official_url,
        title=parsed.title,
        synopsis=parsed.synopsis,
        agency=parsed.agency,
        mechanism=parsed.mechanism,
        applicant_types_json=parsed.applicant_types_json,
        eligibility_text=parsed.eligibility_text,
        posted_date=parsed.posted_date,
        close_date=parse_close_date_from_description(item.get("description", "")),
        status="upcoming_due_date",
        parsed_fields_hash=hash_rss_parsed_payload({"source_system": "nsf_due_dates", **item}),
        parser_version="nsf-due-dates-rss:v1",
        parse_status="parsed",
        parse_notes=None,
    )


def item_matches_profile(item: dict[str, str], profile) -> bool:
    haystack = " ".join(item.values()).lower()
    terms = [str(term).lower() for term in profile.topic_terms]
    for family in profile.query_families:
        terms.extend(str(term).lower() for term in family.get("terms", ()))
    terms.extend(("sbir", "sttr", "nanomedicine", "drug delivery", "biomaterial"))
    return any(term and term in haystack for term in terms)


def run_rss_live_source(
    paths: AppPaths,
    source_name: str,
    feed_url: str,
    parser: Callable[[dict[str, str], int], LiveOpportunity],
    client: RssClient | None = None,
    fetched_at: str | None = None,
    dry_run: bool = False,
) -> LiveFetchSummary:
    profile = require_research_profile(paths)
    if dry_run:
        return LiveFetchSummary(profile_id=profile.profile_id, sources_planned=(source_name,))
    active_client = client or RssClient()
    fetched = fetched_at or datetime.utcnow().replace(microsecond=0).isoformat() + "Z"
    body = active_client.fetch(feed_url)
    items = parse_rss_items(body)
    raw_repository = RawRecordRepository(paths)
    opportunity_repository = LiveOpportunityRepository(paths)
    raw_written = 0
    parsed_count = 0
    partial_count = 0
    groups = 0
    errors = []
    matched_items = [item for item in items if item_matches_profile(item, profile)]
    for item in matched_items:
        source_record_id = stable_rss_source_id(item)
        item_bytes = json.dumps(item, sort_keys=True).encode("utf-8")
        raw_result = write_raw_payload(
            paths,
            source_system=source_name,
            source_record_id=source_record_id,
            fetched_at=fetched,
            content_type="application/json",
            payload=item_bytes,
        )
        raw_record_id = raw_repository.upsert(
            RawRecord(
                source_system=source_name,
                source_record_id=source_record_id,
                official_url=item.get("link") or feed_url,
                fetched_at=fetched,
                retrieval_query=json.dumps({"feed_url": feed_url, "filter": "profile_terms"}, sort_keys=True),
                raw_payload_path=str(raw_result.relative_path),
                parsed_fields_hash=None,
                parser_version=f"{source_name}:v1",
                source_status="fetched",
                content_sha256=raw_result.sha256,
            )
        )
        raw_written += 1
        try:
            opportunity = parser(item, raw_record_id)
            opportunity_id = opportunity_repository.upsert(opportunity)
            assign_group_for_opportunity(paths, opportunity_id, opportunity)
            if opportunity.parse_status == "parsed":
                parsed_count += 1
            else:
                partial_count += 1
            groups += 1
        except ValueError as error:
            errors.append(str(error))
    return LiveFetchSummary(
        profile_id=profile.profile_id,
        sources_planned=(source_name,),
        sources_fetched=1,
        items_seen=len(matched_items),
        raw_records_written=raw_written,
        opportunities_parsed=parsed_count,
        opportunities_partial=partial_count,
        groups_assigned=groups,
        errors=tuple(errors),
    )
```

- [ ] **Step 4: Run RSS tests to verify GREEN**

Run:

```bash
PYTHONPATH=src python3 -m unittest tests.test_rss_live_sources -v
```

Expected: pass.

- [ ] **Step 5: Run connector regression tests**

Run:

```bash
PYTHONPATH=src python3 -m unittest tests.test_grants_gov tests.test_rss_live_sources tests.test_opportunity_identity -v
```

Expected: pass.

- [ ] **Step 6: Commit**

Run:

```bash
git add src/grant_radar/rss_live_sources.py tests/test_rss_live_sources.py
git commit -m "feat: add rss live opportunity connectors"
```

---

### Task 5: Unified Live Fetch Runner

**Files:**
- Modify: `src/grant_radar/live_opportunities.py`
- Test: `tests/test_live_opportunities.py`

- [ ] **Step 1: Write failing unified runner tests**

Append to `tests/test_live_opportunities.py`:

```python
from grant_radar.live_opportunities import run_live_opportunity_fetch
from grant_radar.profiles import profile_from_dict
from grant_radar.repositories import ResearchProfileRepository
from tests.test_grants_gov import VALID_PROFILE


class LiveOpportunityRunnerTests(unittest.TestCase):
    def test_runner_rejects_unknown_source_before_network(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = AppPaths.from_repo_root(Path(tmpdir))
            initialize_database(paths)
            ResearchProfileRepository(paths).upsert(profile_from_dict(VALID_PROFILE))

            with self.assertRaises(ValueError) as error:
                run_live_opportunity_fetch(paths, sources=("unknown",), dry_run=True)

            self.assertIn("unknown live opportunity source: unknown", str(error.exception))

    def test_runner_requires_profile_before_source_calls(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = AppPaths.from_repo_root(Path(tmpdir))
            initialize_database(paths)

            with self.assertRaises(Exception) as error:
                run_live_opportunity_fetch(paths, sources=("grants_gov",), dry_run=True)

            self.assertIn("No research profile found", str(error.exception))

    def test_runner_dry_run_reports_selected_sources_without_writes(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = AppPaths.from_repo_root(Path(tmpdir))
            initialize_database(paths)
            ResearchProfileRepository(paths).upsert(profile_from_dict(VALID_PROFILE))

            summary = run_live_opportunity_fetch(
                paths,
                sources=("grants_gov", "nih_guide"),
                dry_run=True,
            )

            self.assertEqual(summary.sources_planned, ("grants_gov", "nih_guide"))
            self.assertEqual(summary.sources_fetched, 0)
            self.assertEqual(summary.items_seen, 0)
            self.assertFalse(paths.raw_dir.exists())
```

- [ ] **Step 2: Run unified runner tests to verify RED**

Run:

```bash
PYTHONPATH=src python3 -m unittest tests.test_live_opportunities.LiveOpportunityRunnerTests -v
```

Expected: fail because `run_live_opportunity_fetch` does not exist.

- [ ] **Step 3: Implement source registry and unified runner**

Modify `src/grant_radar/live_opportunities.py`:

```python
from grant_radar.profiles import require_research_profile


DEFAULT_LIVE_SOURCES = ("grants_gov", "nih_guide", "nsf_funding", "nsf_due_dates")


def validate_live_sources(sources: tuple[str, ...]) -> tuple[str, ...]:
    unknown = [source for source in sources if source not in DEFAULT_LIVE_SOURCES]
    if unknown:
        raise ValueError(f"unknown live opportunity source: {unknown[0]}")
    return sources


def combine_summaries(profile_id: str, planned: tuple[str, ...], summaries: list[LiveFetchSummary]) -> LiveFetchSummary:
    errors = []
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

    summaries = []
    for source in selected:
        try:
            if source == "grants_gov":
                summaries.append(
                    run_grants_gov_source(
                        paths,
                        fetched_at=fetched_at,
                        max_pages=max_pages,
                        page_size=page_size,
                        dry_run=False,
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
                        dry_run=False,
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
                        dry_run=False,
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
                        dry_run=False,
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
```

- [ ] **Step 4: Run unified runner tests to verify GREEN**

Run:

```bash
PYTHONPATH=src python3 -m unittest tests.test_live_opportunities.LiveOpportunityRunnerTests -v
```

Expected: pass.

- [ ] **Step 5: Run all live tests**

Run:

```bash
PYTHONPATH=src python3 -m unittest tests.test_live_opportunities tests.test_grants_gov tests.test_rss_live_sources tests.test_opportunity_identity -v
```

Expected: pass.

- [ ] **Step 6: Commit**

Run:

```bash
git add src/grant_radar/live_opportunities.py tests/test_live_opportunities.py
git commit -m "feat: add unified live opportunity fetch runner"
```

---

### Task 6: CLI Integration

**Files:**
- Modify: `src/grant_radar/cli.py`
- Modify: `tests/test_cli.py`

- [ ] **Step 1: Write failing CLI tests**

Append to `tests/test_cli.py`:

```python
    def test_live_fetch_dry_run_reports_sources_without_raw_writes(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            profile_path = Path(tmpdir) / "profile.json"
            profile_path.write_text(json.dumps(VALID_PROFILE), encoding="utf-8")
            import_result = cli.main([
                "profile",
                "import",
                "--repo-root",
                tmpdir,
                "--env",
                "test",
                "--profile-json",
                str(profile_path),
            ])
            self.assertEqual(import_result, 0)

            with capture_stdout() as stdout:
                result = cli.main([
                    "live-opportunities",
                    "fetch",
                    "--repo-root",
                    tmpdir,
                    "--env",
                    "test",
                    "--sources",
                    "grants_gov,nih_guide",
                    "--dry-run",
                ])

            self.assertEqual(result, 0)
            self.assertIn("Live opportunities dry run", stdout.getvalue())
            self.assertIn("sources=grants_gov,nih_guide", stdout.getvalue())
            self.assertFalse((Path(tmpdir) / ".grant-radar" / "test" / "raw").exists())

    def test_live_fetch_requires_profile(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            result = cli.main([
                "live-opportunities",
                "fetch",
                "--repo-root",
                tmpdir,
                "--env",
                "test",
                "--dry-run",
            ])

            self.assertEqual(result, 1)

    def test_live_fetch_rejects_unknown_source(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            profile_path = Path(tmpdir) / "profile.json"
            profile_path.write_text(json.dumps(VALID_PROFILE), encoding="utf-8")
            cli.main([
                "profile",
                "import",
                "--repo-root",
                tmpdir,
                "--profile-json",
                str(profile_path),
            ])

            result = cli.main([
                "live-opportunities",
                "fetch",
                "--repo-root",
                tmpdir,
                "--env",
                "test",
                "--sources",
                "unknown",
                "--dry-run",
            ])

            self.assertEqual(result, 1)

    def test_live_fetch_rejects_prod_environment(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            result = cli.main([
                "live-opportunities",
                "fetch",
                "--repo-root",
                tmpdir,
                "--env",
                "prod",
                "--dry-run",
            ])

            self.assertEqual(result, 1)
```

If `capture_stdout`, `json`, `tempfile`, `Path`, or `VALID_PROFILE` are not already imported in `tests/test_cli.py`, add imports consistent with existing test style.

- [ ] **Step 2: Run CLI tests to verify RED**

Run:

```bash
PYTHONPATH=src python3 -m unittest tests.test_cli.CliTests.test_live_fetch_dry_run_reports_sources_without_raw_writes tests.test_cli.CliTests.test_live_fetch_requires_profile tests.test_cli.CliTests.test_live_fetch_rejects_unknown_source tests.test_cli.CliTests.test_live_fetch_rejects_prod_environment -v
```

Expected: fail because `live-opportunities` CLI command does not exist.

- [ ] **Step 3: Implement CLI command**

Modify `src/grant_radar/cli.py` imports:

```python
from grant_radar.live_opportunities import DEFAULT_LIVE_SOURCES, run_live_opportunity_fetch
```

Add parser setup in `build_parser()` before `return parser`:

```python
    live_opportunities = subparsers.add_parser("live-opportunities")
    live_subparsers = live_opportunities.add_subparsers(
        dest="live_opportunities_command", required=True
    )

    live_fetch = live_subparsers.add_parser("fetch")
    live_fetch.add_argument("--repo-root", required=True)
    live_fetch.add_argument("--env", choices=("test", "prod"), default="test")
    live_fetch.add_argument("--sources", default=",".join(DEFAULT_LIVE_SOURCES))
    live_fetch.add_argument("--max-pages", type=int, default=1)
    live_fetch.add_argument("--page-size", type=int, default=25)
    live_fetch.add_argument("--dry-run", action="store_true")
```

Add helper near `parse_fiscal_years`:

```python
def parse_sources(value: str) -> tuple[str, ...]:
    sources = tuple(part.strip() for part in value.split(",") if part.strip())
    if not sources:
        raise ValueError("at least one source is required")
    return sources
```

Add command branch in `main()` before the final parser error:

```python
    if args.command == "live-opportunities":
        paths = AppPaths.from_repo_root(Path(args.repo_root), env=args.env)
        initialize_storage(paths)

        if args.live_opportunities_command == "fetch":
            if args.env == "prod":
                print(
                    "production live opportunity fetches are disabled during test phase",
                    file=sys.stderr,
                )
                return 1
            try:
                sources = parse_sources(args.sources)
                summary = run_live_opportunity_fetch(
                    paths,
                    sources=sources,
                    max_pages=args.max_pages,
                    page_size=args.page_size,
                    dry_run=args.dry_run,
                )
            except (ValueError, ProfileNotFoundError) as error:
                print(str(error), file=sys.stderr)
                return 1

            mode = "dry run" if args.dry_run else "fetch"
            print(
                f"Live opportunities {mode}: profile={summary.profile_id} "
                f"sources={','.join(summary.sources_planned)} "
                f"sources_fetched={summary.sources_fetched} "
                f"items={summary.items_seen} "
                f"raw_records={summary.raw_records_written} "
                f"parsed={summary.opportunities_parsed} "
                f"partial={summary.opportunities_partial} "
                f"parse_errors={summary.parse_errors} "
                f"groups={summary.groups_assigned}"
            )
            if summary.errors:
                for error in summary.errors:
                    print(error, file=sys.stderr)
                return 1
            return 0
```

- [ ] **Step 4: Run live CLI tests to verify GREEN**

Run:

```bash
PYTHONPATH=src python3 -m unittest tests.test_cli.CliTests.test_live_fetch_dry_run_reports_sources_without_raw_writes tests.test_cli.CliTests.test_live_fetch_requires_profile tests.test_cli.CliTests.test_live_fetch_rejects_unknown_source tests.test_cli.CliTests.test_live_fetch_rejects_prod_environment -v
```

Expected: pass.

- [ ] **Step 5: Run all CLI tests**

Run:

```bash
PYTHONPATH=src python3 -m unittest tests.test_cli -v
```

Expected: pass.

- [ ] **Step 6: Commit**

Run:

```bash
git add src/grant_radar/cli.py tests/test_cli.py
git commit -m "feat: add live opportunities fetch cli"
```

---

### Task 7: Verification With Generated Deer Profile

**Files:**
- No production code changes expected.
- Runtime data remains under `.grant-radar/test/`.

- [ ] **Step 1: Run full unit suite**

Run:

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v
```

Expected: all tests pass.

- [ ] **Step 2: Verify generated deer profile exists in test DB**

Run:

```bash
PYTHONPATH=src python3 -m grant_radar.cli profile check --repo-root . --env test
```

Expected output contains:

```text
deer-profile-2026-04-27-70d6e5ea
```

- [ ] **Step 3: Run live opportunity dry-run against generated profile**

Run:

```bash
PYTHONPATH=src python3 -m grant_radar.cli live-opportunities fetch --repo-root . --env test --sources grants_gov,nih_guide,nsf_funding,nsf_due_dates --dry-run
```

Expected output starts with:

```text
Live opportunities dry run: profile=deer-profile-2026-04-27-70d6e5ea sources=grants_gov,nih_guide,nsf_funding,nsf_due_dates sources_fetched=0 items=0 raw_records=0
```

- [ ] **Step 4: Run one limited live test fetch in test environment**

Run:

```bash
PYTHONPATH=src python3 -m grant_radar.cli live-opportunities fetch --repo-root . --env test --sources grants_gov --max-pages 1 --page-size 1
```

Expected:

- Command exits `0` if Grants.gov is reachable.
- Output includes `Live opportunities fetch:`.
- Output includes `raw_records=1` or `raw_records=0` depending on current API results.
- If the live API is unavailable, do not change code based only on live instability; record the source error in the handoff.

- [ ] **Step 5: Verify prod guard**

Run:

```bash
PYTHONPATH=src python3 -m grant_radar.cli live-opportunities fetch --repo-root . --env prod --dry-run
```

Expected: nonzero exit and stderr contains:

```text
production live opportunity fetches are disabled during test phase
```

- [ ] **Step 6: Inspect test DB counts**

Run:

```bash
python3 - <<'PY'
import sqlite3
from pathlib import Path
path = Path('.grant-radar/test/grant-radar.sqlite3')
with sqlite3.connect(path) as connection:
    for table in ('live_opportunities', 'opportunity_groups', 'opportunity_aliases'):
        count = connection.execute(f'select count(*) from {table}').fetchone()[0]
        print(table, count)
PY
```

Expected: counts print successfully. Counts may be zero after dry-run-only verification and positive after the limited live fetch.

- [ ] **Step 7: Commit verification-only changes if any**

If Task 7 creates no source or docs changes, do not commit. If test fixtures or docs are adjusted to record verified source behavior, run:

```bash
git add <changed-files>
git commit -m "test: verify live opportunity ingestion"
```

---

## Plan Self-Review

- Spec coverage: the plan covers live source fetch, raw audit persistence, source-level versioning, cross-source grouping, RSS rolling-feed caveat, test/prod guard, and CLI access.
- Scope control: the plan does not implement scoring, dossiers, dashboard rendering, LLM eligibility interpretation, or historical live-opportunity backfill.
- Placeholder scan: no placeholder markers or unspecified implementation steps remain.
- Type consistency: model, repository, CLI, and runner names are consistent across tasks.
- Test strategy: each implementation task starts with a failing test, verifies red, implements minimal code, verifies green, and commits independently.
