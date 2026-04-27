# Grant Radar Storage and Data Model Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build the local storage foundation for Grant Radar: durable raw payload audit records, normalized parsed records, eligibility rules, scores, dossiers, and user labels.

**Architecture:** Use `grant-radar/` as the project root and keep `deer-wiki/` wiki-only. Store application code under `src/grant_radar/`, tests under `tests/`, SQLite state under `.grant-radar/grant-radar.sqlite3`, and raw fetched payloads under `.grant-radar/raw/`. The first implementation is local-only, deterministic, and designed so parsed records and scores can be regenerated from immutable raw payloads.

**Tech Stack:** Python 3.11+, standard-library `sqlite3`, `dataclasses`, `json`, `hashlib`, `pathlib`, `unittest`; no external runtime dependency for this storage plan.

---

## File Structure

- Create `pyproject.toml` for project metadata and pytest-compatible test discovery.
- Create `src/grant_radar/__init__.py` with package version.
- Create `src/grant_radar/config.py` for repository-root and `.grant-radar/` path resolution.
- Create `src/grant_radar/db.py` for SQLite connection and schema initialization.
- Create `src/grant_radar/schema.sql` for canonical database tables.
- Create `src/grant_radar/models.py` for dataclass records used by repositories.
- Create `src/grant_radar/time_utils.py` for strict UTC timestamp validation.
- Create `src/grant_radar/raw_store.py` for immutable raw payload file writes and hashing.
- Create `src/grant_radar/repositories.py` for upsert/read operations.
- Create `src/grant_radar/score_weights_seed.py` for initial active score-weight version seeding.
- Create `tests/test_db_schema.py` for schema integrity tests.
- Create `tests/test_raw_store.py` for raw payload hashing and immutability tests.
- Create `tests/test_repositories.py` for repository insert/read behavior.
- Modify `.gitignore` to ignore `.grant-radar/` local runtime state.

## Data Model Scope

This plan implements storage primitives required before connectors, scoring, and dashboard work:

- `raw_records`
- `research_profiles`
- `historical_awards`
- `funding_paths`
- `score_weight_versions`
- `live_opportunities`
- `eligibility_rules`
- `eligibility_rule_agencies`
- `eligibility_rule_mechanisms`
- `match_dossiers`
- `user_labels`
- `feed_status`
- `user_preferences`

Design constraints enforced in this storage plan:

- Raw payloads are immutable byte-level audit records with content type and file bytes matching the stored SHA-256.
- Parsed award and opportunity rows are versioned by `parsed_fields_hash` and `parser_version` so source drift does not overwrite history.
- Eligibility rules are versioned by `(rule_id, rule_version)` so historical scores remain explainable.
- Score weights are versioned and passed into score calculations instead of hardcoded.
- The active score-weight version is seeded during storage initialization.
- Real-world NIH/NSF optional fields are nullable; parse completeness is explicit via `parse_status` and `parse_notes`.

The schema deliberately does not implement connectors, embeddings, scoring algorithms, or the web dashboard. `feed_status` and `user_preferences` are minimal persistence tables for later workflow/dashboard plans; this plan does not implement their business logic.

### Task 1: Project Python Skeleton

**Files:**
- Create: `pyproject.toml`
- Create: `src/grant_radar/__init__.py`
- Create: `src/grant_radar/config.py`
- Modify: `.gitignore`

- [ ] **Step 1: Write the failing import/config tests**

Create `tests/test_project_skeleton.py`:

```python
import unittest
from pathlib import Path

from grant_radar import __version__
from grant_radar.config import AppPaths


class ProjectSkeletonTests(unittest.TestCase):
    def test_package_has_version(self):
        self.assertEqual(__version__, "0.1.0")

    def test_app_paths_resolve_under_repo_root(self):
        paths = AppPaths.from_repo_root(Path("/tmp/grant-radar"))

        self.assertEqual(paths.repo_root, Path("/tmp/grant-radar"))
        self.assertEqual(paths.state_dir, Path("/tmp/grant-radar/.grant-radar"))
        self.assertEqual(paths.database_path, Path("/tmp/grant-radar/.grant-radar/grant-radar.sqlite3"))
        self.assertEqual(paths.raw_dir, Path("/tmp/grant-radar/.grant-radar/raw"))
```

- [ ] **Step 2: Run test to verify it fails**

Run:

```bash
PYTHONPATH=src python3 -m unittest tests/test_project_skeleton.py -v
```

Expected: FAIL or ERROR because `grant_radar` package and `AppPaths` do not exist.

- [ ] **Step 3: Add project skeleton**

Create `pyproject.toml`:

```toml
[project]
name = "grant-radar"
version = "0.1.0"
description = "Local Grant Radar storage, matching, and dashboard system."
requires-python = ">=3.11"

[tool.pytest.ini_options]
pythonpath = ["src"]
testpaths = ["tests"]
```

Create `src/grant_radar/__init__.py`:

```python
__version__ = "0.1.0"
```

Create `src/grant_radar/config.py`:

```python
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class AppPaths:
    repo_root: Path
    state_dir: Path
    database_path: Path
    raw_dir: Path

    @classmethod
    def from_repo_root(cls, repo_root: Path) -> "AppPaths":
        resolved_root = repo_root.expanduser()
        state_dir = resolved_root / ".grant-radar"
        return cls(
            repo_root=resolved_root,
            state_dir=state_dir,
            database_path=state_dir / "grant-radar.sqlite3",
            raw_dir=state_dir / "raw",
        )
```

Append to `.gitignore`:

```gitignore
.grant-radar/
```

- [ ] **Step 4: Run test to verify it passes**

Run:

```bash
PYTHONPATH=src python3 -m unittest tests/test_project_skeleton.py -v
```

Expected: PASS, 2 tests.

- [ ] **Step 5: Commit**

Run:

```bash
git add .gitignore pyproject.toml src/grant_radar/__init__.py src/grant_radar/config.py tests/test_project_skeleton.py
git commit -m "feat: scaffold grant radar package"
```

### Task 2: SQLite Schema Initialization

**Files:**
- Create: `src/grant_radar/schema.sql`
- Create: `src/grant_radar/db.py`
- Create: `tests/test_db_schema.py`

- [ ] **Step 1: Write failing schema tests**

Create `tests/test_db_schema.py`:

```python
import sqlite3
import tempfile
import unittest
from pathlib import Path

from grant_radar.config import AppPaths
from grant_radar.db import connect, initialize_database


EXPECTED_TABLES = {
    "raw_records",
    "research_profiles",
    "historical_awards",
    "funding_paths",
    "score_weight_versions",
    "live_opportunities",
    "eligibility_rules",
    "eligibility_rule_agencies",
    "eligibility_rule_mechanisms",
    "match_dossiers",
    "user_labels",
    "feed_status",
    "user_preferences",
}


class DatabaseSchemaTests(unittest.TestCase):
    def test_initialize_database_creates_expected_tables(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = AppPaths.from_repo_root(Path(tmpdir))
            initialize_database(paths)

            with sqlite3.connect(paths.database_path) as connection:
                rows = connection.execute(
                    "select name from sqlite_master where type = 'table'"
                ).fetchall()

        table_names = {row[0] for row in rows}
        self.assertTrue(EXPECTED_TABLES.issubset(table_names))

    def test_connect_enables_foreign_keys(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = AppPaths.from_repo_root(Path(tmpdir))
            initialize_database(paths)

            with connect(paths) as connection:
                foreign_keys = connection.execute("pragma foreign_keys").fetchone()[0]

        self.assertEqual(foreign_keys, 1)

    def test_eligibility_rules_preserve_versions(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = AppPaths.from_repo_root(Path(tmpdir))
            initialize_database(paths)

            with connect(paths) as connection:
                connection.execute(
                    """
                    insert into eligibility_rules (
                        rule_id,
                        rule_version,
                        track,
                        condition,
                        outcome,
                        severity,
                        official_policy_url,
                        manual_confirmation_required
                    ) values (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    ("nih_esi_confirm_status", "2026-04-26", "academic", "c1", "o1", "caveat", "https://example.org/1", 1),
                )
                connection.execute(
                    """
                    insert into eligibility_rules (
                        rule_id,
                        rule_version,
                        track,
                        condition,
                        outcome,
                        severity,
                        official_policy_url,
                        manual_confirmation_required
                    ) values (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    ("nih_esi_confirm_status", "2026-05-01", "academic", "c2", "o2", "caveat", "https://example.org/2", 1),
                )
                count = connection.execute(
                    "select count(*) from eligibility_rules where rule_id = ?",
                    ("nih_esi_confirm_status",),
                ).fetchone()[0]

        self.assertEqual(count, 2)

    def test_live_opportunities_preserve_source_drift_snapshots(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = AppPaths.from_repo_root(Path(tmpdir))
            initialize_database(paths)

            with connect(paths) as connection:
                first_raw_id = connection.execute(
                    """
                    insert into raw_records (
                        source_system,
                        source_record_id,
                        official_url,
                        fetched_at,
                        retrieval_query,
                        raw_payload_path,
                        source_status,
                        content_sha256
                    ) values (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        "grants_gov",
                        "opp-1",
                        "https://www.grants.gov/search-results-detail/opp-1",
                        "2026-04-26T12:00:00Z",
                        "agency:NIH",
                        ".grant-radar/raw/grants_gov/aa/hash1.json",
                        "fetched",
                        "a" * 64,
                    ),
                ).lastrowid
                second_raw_id = connection.execute(
                    """
                    insert into raw_records (
                        source_system,
                        source_record_id,
                        official_url,
                        fetched_at,
                        retrieval_query,
                        raw_payload_path,
                        source_status,
                        content_sha256
                    ) values (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        "grants_gov",
                        "opp-1",
                        "https://www.grants.gov/search-results-detail/opp-1",
                        "2026-04-27T12:00:00Z",
                        "agency:NIH",
                        ".grant-radar/raw/grants_gov/bb/hash2.json",
                        "fetched",
                        "b" * 64,
                    ),
                ).lastrowid

                for raw_id, parsed_hash in [(first_raw_id, "hash-v1"), (second_raw_id, "hash-v2")]:
                    connection.execute(
                        """
                        insert into live_opportunities (
                            raw_record_id,
                            source_system,
                            source_record_id,
                            official_url,
                            title,
                            agency,
                            status,
                            parsed_fields_hash,
                            parser_version,
                            parse_status
                        ) values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            raw_id,
                            "grants_gov",
                            "opp-1",
                            "https://www.grants.gov/search-results-detail/opp-1",
                            "Nanomedicine opportunity",
                            "NIH",
                            "open",
                            parsed_hash,
                            "grants_gov:v1",
                            "parsed",
                        ),
                    )

                count = connection.execute(
                    "select count(*) from live_opportunities where source_system = ? and source_record_id = ?",
                    ("grants_gov", "opp-1"),
                ).fetchone()[0]

        self.assertEqual(count, 2)
```

- [ ] **Step 2: Run test to verify it fails**

Run:

```bash
PYTHONPATH=src python3 -m unittest tests/test_db_schema.py -v
```

Expected: FAIL or ERROR because `grant_radar.db` does not exist.

- [ ] **Step 3: Add schema SQL**

Create `src/grant_radar/schema.sql`:

```sql
create table if not exists raw_records (
    id integer primary key autoincrement,
    source_system text not null,
    source_record_id text not null,
    official_url text not null,
    fetched_at text not null,
    retrieval_query text not null,
    raw_payload_path text not null,
    parsed_fields_hash text,
    parser_version text,
    source_status text not null check(source_status in ('fetched', 'parsed', 'partial', 'parse_error')),
    content_sha256 text not null,
    created_at text not null default current_timestamp,
    unique(source_system, source_record_id, fetched_at)
);

create table if not exists research_profiles (
    profile_id text primary key,
    generated_at text not null,
    wiki_commit text not null,
    generator_version text not null,
    topic_terms_json text not null,
    query_families_json text not null,
    source_refs_json text not null,
    embedding_refs_json text not null,
    academic_track_json text not null,
    startup_track_json text not null,
    eligibility_refs_json text not null,
    negative_filters_json text not null,
    unique(wiki_commit, generator_version)
);

create table if not exists historical_awards (
    id integer primary key autoincrement,
    raw_record_id integer not null references raw_records(id) on delete restrict,
    source_system text not null,
    source_record_id text not null,
    official_url text not null,
    title text not null,
    abstract text,
    agency text,
    institute_or_division text,
    program text,
    mechanism_or_award_type text,
    opportunity_number text,
    study_section text,
    program_officers_json text,
    pi_names_json text,
    awardee text,
    start_date text,
    end_date text,
    fiscal_year integer,
    amount real,
    parsed_fields_hash text not null,
    parser_version text not null,
    parse_status text not null check(parse_status in ('parsed', 'partial', 'parse_error')),
    parse_notes text,
    is_current integer not null default 1 check(is_current in (0, 1)),
    superseded_at text,
    unique(source_system, source_record_id, parsed_fields_hash, parser_version)
);

create table if not exists funding_paths (
    path_id text primary key,
    query_family text not null,
    agency text,
    institute_or_division text,
    program text,
    mechanism text,
    opportunity_numbers_json text not null,
    study_sections_json text not null,
    program_officers_json text not null,
    keywords_json text not null,
    supporting_award_ids_json text not null,
    precedent_strength_score real not null,
    path_miner_version text not null,
    generated_at text not null
);

create table if not exists score_weight_versions (
    version_id text primary key,
    scientific_fit_weight real not null,
    historical_precedent_weight real not null,
    eligibility_mechanism_weight real not null,
    strategic_value_weight real not null,
    deadline_effort_weight real not null,
    created_at text not null default current_timestamp,
    is_active integer not null default 0 check(is_active in (0, 1))
);

create table if not exists live_opportunities (
    id integer primary key autoincrement,
    raw_record_id integer not null references raw_records(id) on delete restrict,
    source_system text not null,
    source_record_id text not null,
    official_url text not null,
    title text not null,
    synopsis text,
    agency text,
    mechanism text,
    applicant_types_json text,
    eligibility_text text,
    posted_date text,
    close_date text,
    status text not null,
    parsed_fields_hash text not null,
    parser_version text not null,
    parse_status text not null check(parse_status in ('parsed', 'partial', 'parse_error')),
    parse_notes text,
    is_current integer not null default 1 check(is_current in (0, 1)),
    superseded_at text,
    unique(source_system, source_record_id, parsed_fields_hash, parser_version)
);

create table if not exists eligibility_rules (
    rule_id text not null,
    rule_version text not null,
    track text not null,
    condition text not null,
    outcome text not null,
    severity text not null,
    official_policy_url text not null,
    manual_confirmation_required integer not null check(manual_confirmation_required in (0, 1)),
    primary key(rule_id, rule_version)
);

create table if not exists eligibility_rule_agencies (
    rule_id text not null,
    rule_version text not null,
    agency text not null,
    primary key(rule_id, rule_version, agency),
    foreign key(rule_id, rule_version) references eligibility_rules(rule_id, rule_version) on delete cascade
);

create table if not exists eligibility_rule_mechanisms (
    rule_id text not null,
    rule_version text not null,
    mechanism text not null,
    primary key(rule_id, rule_version, mechanism),
    foreign key(rule_id, rule_version) references eligibility_rules(rule_id, rule_version) on delete cascade
);

create table if not exists match_dossiers (
    id integer primary key autoincrement,
    opportunity_id integer not null references live_opportunities(id) on delete cascade,
    profile_id text not null references research_profiles(profile_id) on delete restrict,
    score_weight_version_id text not null references score_weight_versions(version_id) on delete restrict,
    track text not null,
    bucket text not null,
    total_score real not null,
    scientific_fit_score real not null,
    historical_precedent_score real not null,
    eligibility_mechanism_score real not null,
    strategic_value_score real not null,
    deadline_effort_score real not null,
    risk_penalty real not null,
    confidence_score real not null,
    matched_funding_paths_json text not null,
    matched_deer_sources_json text not null,
    precedent_award_links_json text not null,
    official_opportunity_link text not null,
    raw_payload_link text not null,
    applied_rule_versions_json text not null,
    scoring_engine_version text not null,
    eligibility_caveats_json text not null,
    why_fit_summary text not null,
    why_not_summary text not null,
    recommended_next_action text not null,
    generated_at text not null,
    unique(opportunity_id, track, generated_at, scoring_engine_version)
);

create table if not exists user_labels (
    id integer primary key autoincrement,
    opportunity_id integer not null references live_opportunities(id) on delete cascade,
    label text not null,
    reason text not null,
    created_at text not null default current_timestamp
);

create table if not exists feed_status (
    source_system text primary key,
    last_successful_fetch_at text,
    last_attempted_fetch_at text,
    status text not null check(status in ('ok', 'stale', 'failed')),
    warning text,
    last_error text
);

create table if not exists user_preferences (
    preference_id text primary key,
    preference_type text not null,
    preference_json text not null,
    created_at text not null default current_timestamp,
    updated_at text not null default current_timestamp
);
```

- [ ] **Step 4: Add database module**

Create `src/grant_radar/db.py`:

```python
import sqlite3
from importlib.resources import files

from grant_radar.config import AppPaths


def connect(paths: AppPaths) -> sqlite3.Connection:
    paths.state_dir.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(paths.database_path)
    connection.execute("pragma foreign_keys = on")
    return connection


def initialize_database(paths: AppPaths) -> None:
    schema = files("grant_radar").joinpath("schema.sql").read_text(encoding="utf-8")
    with connect(paths) as connection:
        connection.executescript(schema)
```

- [ ] **Step 5: Run test to verify it passes**

Run:

```bash
PYTHONPATH=src python3 -m unittest tests/test_db_schema.py -v
```

Expected: PASS, 4 tests.

- [ ] **Step 6: Commit**

Run:

```bash
git add src/grant_radar/schema.sql src/grant_radar/db.py tests/test_db_schema.py
git commit -m "feat: add grant radar sqlite schema"
```

### Task 3: Raw Payload Store

**Files:**
- Create: `src/grant_radar/raw_store.py`
- Create: `tests/test_raw_store.py`

- [ ] **Step 1: Write failing raw-store tests**

Create `tests/test_raw_store.py`:

```python
import json
import tempfile
import unittest
from pathlib import Path

from grant_radar.config import AppPaths
from grant_radar.raw_store import RawPayload, write_raw_payload


class RawStoreTests(unittest.TestCase):
    def test_write_raw_payload_uses_content_hash_path(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = AppPaths.from_repo_root(Path(tmpdir))
            payload = {"id": "123", "title": "Nanomedicine Award"}

            result = write_raw_payload(
                paths=paths,
                source_system="nih_reporter",
                fetched_at="2026-04-26T12:00:00Z",
                payload=payload,
            )

            self.assertIsInstance(result, RawPayload)
            self.assertTrue(result.path.exists())
            self.assertIn("nih_reporter", result.path.as_posix())
            self.assertEqual(json.loads(result.path.read_text(encoding="utf-8")), payload)
            self.assertEqual(len(result.content_sha256), 64)

    def test_write_same_payload_returns_same_path(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = AppPaths.from_repo_root(Path(tmpdir))
            payload = {"id": "123", "title": "Nanomedicine Award"}

            first = write_raw_payload(paths, "nih_reporter", "2026-04-26T12:00:00Z", payload)
            second = write_raw_payload(paths, "nih_reporter", "2026-04-27T12:00:00Z", payload)

            self.assertEqual(first.path, second.path)
            self.assertEqual(first.content_sha256, second.content_sha256)

    def test_write_raw_payload_rejects_non_utc_fetch_time(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = AppPaths.from_repo_root(Path(tmpdir))

            with self.assertRaises(ValueError):
                write_raw_payload(paths, "nih_reporter", "2026-04-26 12:00:00", {"id": "123"})
```

- [ ] **Step 2: Run test to verify it fails**

Run:

```bash
PYTHONPATH=src python3 -m unittest tests/test_raw_store.py -v
```

Expected: FAIL or ERROR because `grant_radar.raw_store` does not exist.

- [ ] **Step 3: Implement raw payload store**

Create `src/grant_radar/raw_store.py`:

```python
import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from grant_radar.config import AppPaths


@dataclass(frozen=True)
class RawPayload:
    path: Path
    content_sha256: str


def canonical_json(payload: Any) -> str:
    return json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def write_raw_payload(
    paths: AppPaths,
    source_system: str,
    fetched_at: str,
    payload: Any,
) -> RawPayload:
    if "T" not in fetched_at or not fetched_at.endswith("Z"):
        raise ValueError(f"fetched_at must be an ISO-8601 UTC timestamp ending with Z: {fetched_at}")

    content = canonical_json(payload)
    content_sha256 = hashlib.sha256(content.encode("utf-8")).hexdigest()
    directory = paths.raw_dir / source_system / content_sha256[:2]
    directory.mkdir(parents=True, exist_ok=True)
    raw_path = directory / f"{content_sha256}.json"
    if not raw_path.exists():
        raw_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8")
    return RawPayload(path=raw_path, content_sha256=content_sha256)
```

- [ ] **Step 4: Run test to verify it passes**

Run:

```bash
PYTHONPATH=src python3 -m unittest tests/test_raw_store.py -v
```

Expected: PASS, 3 tests.

- [ ] **Step 5: Commit**

Run:

```bash
git add src/grant_radar/raw_store.py tests/test_raw_store.py
git commit -m "feat: add immutable raw payload store"
```

### Task 4: Dataclass Models

**Files:**
- Create: `src/grant_radar/models.py`
- Create: `tests/test_models.py`

- [ ] **Step 1: Write failing model tests**

Create `tests/test_models.py`:

```python
import unittest

from grant_radar.models import RawRecord, ScoreBreakdown, ScoreWeights


class ModelTests(unittest.TestCase):
    def test_score_breakdown_total_uses_supplied_weight_version(self):
        weights = ScoreWeights(
            version_id="initial-2026-04-26",
            scientific_fit_weight=0.30,
            historical_precedent_weight=0.25,
            eligibility_mechanism_weight=0.20,
            strategic_value_weight=0.15,
            deadline_effort_weight=0.10,
        )
        score = ScoreBreakdown(
            scientific_fit_score=90.0,
            historical_precedent_score=80.0,
            eligibility_mechanism_score=70.0,
            strategic_value_score=60.0,
            deadline_effort_score=50.0,
            risk_penalty=5.0,
            confidence_score=75.0,
        )

        self.assertEqual(score.total_score(weights), 70.0)

    def test_raw_record_requires_official_url(self):
        record = RawRecord(
            source_system="nih_reporter",
            source_record_id="123",
            official_url="https://reporter.nih.gov/project-details/123",
            fetched_at="2026-04-26T12:00:00Z",
            retrieval_query="nanocapsule",
            raw_payload_path=".grant-radar/raw/nih_reporter/dd/file.json",
            parsed_fields_hash="abc",
            parser_version="nih_reporter:v1",
            source_status="fetched",
            content_sha256="d" * 64,
        )

        self.assertEqual(record.source_system, "nih_reporter")
        self.assertTrue(record.official_url.startswith("https://"))
```

- [ ] **Step 2: Run test to verify it fails**

Run:

```bash
PYTHONPATH=src python3 -m unittest tests/test_models.py -v
```

Expected: FAIL or ERROR because `grant_radar.models` does not exist.

- [ ] **Step 3: Implement models**

Create `src/grant_radar/models.py`:

```python
from dataclasses import dataclass


@dataclass(frozen=True)
class RawRecord:
    source_system: str
    source_record_id: str
    official_url: str
    fetched_at: str
    retrieval_query: str
    raw_payload_path: str
    parsed_fields_hash: str | None
    parser_version: str | None
    source_status: str
    content_sha256: str


@dataclass(frozen=True)
class ScoreWeights:
    version_id: str
    scientific_fit_weight: float
    historical_precedent_weight: float
    eligibility_mechanism_weight: float
    strategic_value_weight: float
    deadline_effort_weight: float


@dataclass(frozen=True)
class ScoreBreakdown:
    scientific_fit_score: float
    historical_precedent_score: float
    eligibility_mechanism_score: float
    strategic_value_score: float
    deadline_effort_score: float
    risk_penalty: float
    confidence_score: float

    def total_score(self, weights: ScoreWeights) -> float:
        weighted = (
            self.scientific_fit_score * weights.scientific_fit_weight
            + self.historical_precedent_score * weights.historical_precedent_weight
            + self.eligibility_mechanism_score * weights.eligibility_mechanism_weight
            + self.strategic_value_score * weights.strategic_value_weight
            + self.deadline_effort_score * weights.deadline_effort_weight
        )
        return round(max(0.0, weighted - self.risk_penalty), 2)
```

- [ ] **Step 4: Run test to verify it passes**

Run:

```bash
PYTHONPATH=src python3 -m unittest tests/test_models.py -v
```

Expected: PASS, 2 tests.

- [ ] **Step 5: Commit**

Run:

```bash
git add src/grant_radar/models.py tests/test_models.py
git commit -m "feat: add storage dataclass models"
```

### Task 5: Raw Record Repository

**Files:**
- Create: `src/grant_radar/repositories.py`
- Create: `tests/test_repositories.py`

- [ ] **Step 1: Write failing repository tests**

Create `tests/test_repositories.py`:

```python
import tempfile
import unittest
from pathlib import Path

from grant_radar.config import AppPaths
from grant_radar.db import initialize_database
from grant_radar.models import RawRecord
from grant_radar.repositories import RawRecordRepository


class RepositoryTests(unittest.TestCase):
    def test_raw_record_repository_inserts_and_reads_record(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = AppPaths.from_repo_root(Path(tmpdir))
            initialize_database(paths)
            repository = RawRecordRepository(paths)
            record = RawRecord(
                source_system="nih_reporter",
                source_record_id="123",
                official_url="https://reporter.nih.gov/project-details/123",
                fetched_at="2026-04-26T12:00:00Z",
                retrieval_query="nanocapsule",
                raw_payload_path=".grant-radar/raw/nih_reporter/dd/file.json",
                parsed_fields_hash="abc",
                parser_version="nih_reporter:v1",
                source_status="fetched",
                content_sha256="d" * 64,
            )

            record_id = repository.upsert(record)
            loaded = repository.get_by_id(record_id)

        self.assertEqual(loaded.source_system, "nih_reporter")
        self.assertEqual(loaded.source_record_id, "123")
        self.assertEqual(loaded.official_url, "https://reporter.nih.gov/project-details/123")

    def test_raw_record_repository_deduplicates_same_fetch(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = AppPaths.from_repo_root(Path(tmpdir))
            initialize_database(paths)
            repository = RawRecordRepository(paths)
            record = RawRecord(
                source_system="nih_reporter",
                source_record_id="123",
                official_url="https://reporter.nih.gov/project-details/123",
                fetched_at="2026-04-26T12:00:00Z",
                retrieval_query="nanocapsule",
                raw_payload_path=".grant-radar/raw/nih_reporter/dd/file.json",
                parsed_fields_hash="abc",
                parser_version="nih_reporter:v1",
                source_status="fetched",
                content_sha256="d" * 64,
            )

            first_id = repository.upsert(record)
            second_id = repository.upsert(record)

        self.assertEqual(first_id, second_id)
```

- [ ] **Step 2: Run test to verify it fails**

Run:

```bash
PYTHONPATH=src python3 -m unittest tests/test_repositories.py -v
```

Expected: FAIL or ERROR because `grant_radar.repositories` does not exist.

- [ ] **Step 3: Implement repository**

Create `src/grant_radar/repositories.py`:

```python
from grant_radar.config import AppPaths
from grant_radar.db import connect
from grant_radar.models import RawRecord


class RawRecordRepository:
    def __init__(self, paths: AppPaths):
        self.paths = paths

    def upsert(self, record: RawRecord) -> int:
        with connect(self.paths) as connection:
            connection.execute(
                """
                insert or ignore into raw_records (
                    source_system,
                    source_record_id,
                    official_url,
                    fetched_at,
                    retrieval_query,
                    raw_payload_path,
                    parsed_fields_hash,
                    parser_version,
                    source_status,
                    content_sha256
                ) values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    record.source_system,
                    record.source_record_id,
                    record.official_url,
                    record.fetched_at,
                    record.retrieval_query,
                    record.raw_payload_path,
                    record.parsed_fields_hash,
                    record.parser_version,
                    record.source_status,
                    record.content_sha256,
                ),
            )
            row = connection.execute(
                """
                select id from raw_records
                where source_system = ?
                  and source_record_id = ?
                  and fetched_at = ?
                """,
                (record.source_system, record.source_record_id, record.fetched_at),
            ).fetchone()
        return int(row[0])

    def get_by_id(self, record_id: int) -> RawRecord:
        with connect(self.paths) as connection:
            row = connection.execute(
                """
                select
                    source_system,
                    source_record_id,
                    official_url,
                    fetched_at,
                    retrieval_query,
                    raw_payload_path,
                    parsed_fields_hash,
                    parser_version,
                    source_status,
                    content_sha256
                from raw_records
                where id = ?
                """,
                (record_id,),
            ).fetchone()
        if row is None:
            raise KeyError(f"raw record not found: {record_id}")
        return RawRecord(*row)
```

- [ ] **Step 4: Run test to verify it passes**

Run:

```bash
PYTHONPATH=src python3 -m unittest tests/test_repositories.py -v
```

Expected: PASS, 2 tests.

- [ ] **Step 5: Commit**

Run:

```bash
git add src/grant_radar/repositories.py tests/test_repositories.py
git commit -m "feat: add raw record repository"
```

### Task 6: Seed Versioned Eligibility Rules

**Files:**
- Modify: `src/grant_radar/models.py`
- Modify: `src/grant_radar/repositories.py`
- Create: `src/grant_radar/eligibility_seed.py`
- Create: `tests/test_eligibility_seed.py`

- [ ] **Step 1: Write failing eligibility seed test**

Create `tests/test_eligibility_seed.py`:

```python
import tempfile
import unittest
from pathlib import Path

from grant_radar.config import AppPaths
from grant_radar.db import initialize_database
from grant_radar.eligibility_seed import seed_default_eligibility_rules
from grant_radar.models import EligibilityRule
from grant_radar.repositories import EligibilityRuleRepository


class EligibilitySeedTests(unittest.TestCase):
    def test_seed_default_rules_adds_core_caveats(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = AppPaths.from_repo_root(Path(tmpdir))
            initialize_database(paths)

            seed_default_eligibility_rules(paths)
            rules = EligibilityRuleRepository(paths).list_all()

        rule_ids = {rule.rule_id for rule in rules}
        self.assertIn("nih_esi_confirm_status", rule_ids)
        self.assertIn("nsf_career_adjunct_caveat", rule_ids)
        self.assertIn("sbir_sttr_small_business_check", rule_ids)

        nih_rule = next(rule for rule in rules if rule.rule_id == "nih_esi_confirm_status")
        self.assertEqual(nih_rule.rule_version, "2026-04-26")
        self.assertEqual(nih_rule.agencies, ("NIH",))
        self.assertIn("R01", nih_rule.mechanisms)

    def test_repository_preserves_multiple_versions_for_same_rule(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = AppPaths.from_repo_root(Path(tmpdir))
            initialize_database(paths)
            repository = EligibilityRuleRepository(paths)

            repository.upsert(
                EligibilityRule(
                    rule_id="nih_esi_confirm_status",
                    rule_version="2026-04-26",
                    track="academic",
                    agencies=("NIH",),
                    mechanisms=("R01",),
                    condition="first condition",
                    outcome="first outcome",
                    severity="caveat",
                    official_policy_url="https://example.org/first",
                    manual_confirmation_required=True,
                )
            )
            repository.upsert(
                EligibilityRule(
                    rule_id="nih_esi_confirm_status",
                    rule_version="2026-05-01",
                    track="academic",
                    agencies=("NIH",),
                    mechanisms=("R01", "R21"),
                    condition="revised condition",
                    outcome="revised outcome",
                    severity="caveat",
                    official_policy_url="https://example.org/revised",
                    manual_confirmation_required=True,
                )
            )

            versions = {
                rule.rule_version
                for rule in repository.list_all()
                if rule.rule_id == "nih_esi_confirm_status"
            }

        self.assertEqual(versions, {"2026-04-26", "2026-05-01"})
```

- [ ] **Step 2: Run test to verify it fails**

Run:

```bash
PYTHONPATH=src python3 -m unittest tests/test_eligibility_seed.py -v
```

Expected: FAIL or ERROR because `grant_radar.eligibility_seed` and `EligibilityRuleRepository` do not exist.

- [ ] **Step 3: Add eligibility model**

Append to `src/grant_radar/models.py`:

```python

@dataclass(frozen=True)
class EligibilityRule:
    rule_id: str
    rule_version: str
    track: str
    agencies: tuple[str, ...]
    mechanisms: tuple[str, ...]
    condition: str
    outcome: str
    severity: str
    official_policy_url: str
    manual_confirmation_required: bool
```

- [ ] **Step 4: Add eligibility repository**

Modify the import at the top of `src/grant_radar/repositories.py`:

```python
from grant_radar.models import EligibilityRule, RawRecord
```

Append this repository to `src/grant_radar/repositories.py`:

```python

class EligibilityRuleRepository:
    def __init__(self, paths: AppPaths):
        self.paths = paths

    def upsert(self, rule: EligibilityRule) -> None:
        with connect(self.paths) as connection:
            connection.execute(
                """
                insert into eligibility_rules (
                    rule_id,
                    rule_version,
                    track,
                    condition,
                    outcome,
                    severity,
                    official_policy_url,
                    manual_confirmation_required
                ) values (?, ?, ?, ?, ?, ?, ?, ?)
                on conflict(rule_id, rule_version) do update set
                    rule_version = excluded.rule_version,
                    track = excluded.track,
                    condition = excluded.condition,
                    outcome = excluded.outcome,
                    severity = excluded.severity,
                    official_policy_url = excluded.official_policy_url,
                    manual_confirmation_required = excluded.manual_confirmation_required
                """,
                (
                    rule.rule_id,
                    rule.rule_version,
                    rule.track,
                    rule.condition,
                    rule.outcome,
                    rule.severity,
                    rule.official_policy_url,
                    int(rule.manual_confirmation_required),
                ),
            )
            connection.execute(
                """
                delete from eligibility_rule_agencies
                where rule_id = ? and rule_version = ?
                """,
                (rule.rule_id, rule.rule_version),
            )
            connection.execute(
                """
                delete from eligibility_rule_mechanisms
                where rule_id = ? and rule_version = ?
                """,
                (rule.rule_id, rule.rule_version),
            )
            connection.executemany(
                """
                insert into eligibility_rule_agencies (
                    rule_id,
                    rule_version,
                    agency
                ) values (?, ?, ?)
                """,
                [(rule.rule_id, rule.rule_version, agency) for agency in rule.agencies],
            )
            connection.executemany(
                """
                insert into eligibility_rule_mechanisms (
                    rule_id,
                    rule_version,
                    mechanism
                ) values (?, ?, ?)
                """,
                [(rule.rule_id, rule.rule_version, mechanism) for mechanism in rule.mechanisms],
            )

    def list_all(self) -> list[EligibilityRule]:
        with connect(self.paths) as connection:
            rows = connection.execute(
                """
                select
                    rule_id,
                    rule_version,
                    track,
                    condition,
                    outcome,
                    severity,
                    official_policy_url,
                    manual_confirmation_required
                from eligibility_rules
                order by rule_id, rule_version
                """
            ).fetchall()
            agencies_by_rule = {
                (row[0], row[1]): tuple(
                    agency_row[0]
                    for agency_row in connection.execute(
                        """
                        select agency
                        from eligibility_rule_agencies
                        where rule_id = ? and rule_version = ?
                        order by agency
                        """,
                        (row[0], row[1]),
                    ).fetchall()
                )
                for row in rows
            }
            mechanisms_by_rule = {
                (row[0], row[1]): tuple(
                    mechanism_row[0]
                    for mechanism_row in connection.execute(
                        """
                        select mechanism
                        from eligibility_rule_mechanisms
                        where rule_id = ? and rule_version = ?
                        order by mechanism
                        """,
                        (row[0], row[1]),
                    ).fetchall()
                )
                for row in rows
            }
        return [
            EligibilityRule(
                rule_id=row[0],
                rule_version=row[1],
                track=row[2],
                agencies=agencies_by_rule[(row[0], row[1])],
                mechanisms=mechanisms_by_rule[(row[0], row[1])],
                condition=row[3],
                outcome=row[4],
                severity=row[5],
                official_policy_url=row[6],
                manual_confirmation_required=bool(row[7]),
            )
            for row in rows
        ]
```

- [ ] **Step 5: Add default eligibility seed**

Create `src/grant_radar/eligibility_seed.py`:

```python
from grant_radar.config import AppPaths
from grant_radar.models import EligibilityRule
from grant_radar.repositories import EligibilityRuleRepository


DEFAULT_ELIGIBILITY_RULES = [
    EligibilityRule(
        rule_id="nih_esi_confirm_status",
        rule_version="2026-04-26",
        track="academic",
        agencies=("NIH",),
        mechanisms=("R01", "R21", "R03", "parent", "NOFO"),
        condition="Investigator likely falls within ESI window from April 2018 graduation, but status depends on eRA Commons and prior substantial NIH independent award history.",
        outcome="Show ESI caveat and require manual confirmation before using ESI as a strategic advantage.",
        severity="caveat",
        official_policy_url="https://grants.nih.gov/policy-and-compliance/policy-topics/early-stage-investigators",
        manual_confirmation_required=True,
    ),
    EligibilityRule(
        rule_id="nsf_career_adjunct_caveat",
        rule_version="2026-04-26",
        track="academic",
        agencies=("NSF",),
        mechanisms=("CAREER",),
        condition="Current appointment is UCLA adjunct assistant professor.",
        outcome="Downgrade NSF CAREER-like opportunities unless tenure-track-equivalent documentation exists.",
        severity="block_apply_now",
        official_policy_url="https://www.nsf.gov/funding/early-career-researchers",
        manual_confirmation_required=True,
    ),
    EligibilityRule(
        rule_id="sbir_sttr_small_business_check",
        rule_version="2026-04-26",
        track="startup",
        agencies=("NIH", "NSF"),
        mechanisms=("SBIR", "STTR", "Seed Fund"),
        condition="Startup/SBIR-STTR route requires small-business applicant eligibility and PI role/employment checks.",
        outcome="Keep opportunities in Watch until company eligibility and PI role checks are complete.",
        severity="caveat",
        official_policy_url="https://seed.nih.gov/small-business-funding/small-business-program-basics/understanding-sbir-sttr",
        manual_confirmation_required=True,
    ),
]


def seed_default_eligibility_rules(paths: AppPaths) -> None:
    repository = EligibilityRuleRepository(paths)
    for rule in DEFAULT_ELIGIBILITY_RULES:
        repository.upsert(rule)
```

- [ ] **Step 6: Run test to verify it passes**

Run:

```bash
PYTHONPATH=src python3 -m unittest tests/test_eligibility_seed.py -v
```

Expected: PASS, 2 tests.

- [ ] **Step 7: Run full storage test suite**

Run:

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v
```

Expected: PASS for all tests added in this plan.

- [ ] **Step 8: Commit**

Run:

```bash
git add src/grant_radar/models.py src/grant_radar/repositories.py src/grant_radar/eligibility_seed.py tests/test_eligibility_seed.py
git commit -m "feat: seed grant eligibility rules"
```

### Task 7: Storage Verification CLI

**Files:**
- Create: `src/grant_radar/cli.py`
- Create: `tests/test_cli.py`

- [ ] **Step 1: Write failing CLI smoke test**

Create `tests/test_cli.py`:

```python
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


class CliTests(unittest.TestCase):
    def test_init_storage_command_creates_database(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            result = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "grant_radar.cli",
                    "init-storage",
                    "--repo-root",
                    tmpdir,
                ],
                check=False,
                capture_output=True,
                text=True,
                env={**os.environ, "PYTHONPATH": "src"},
            )

            database_path = Path(tmpdir) / ".grant-radar" / "grant-radar.sqlite3"

            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("initialized", result.stdout)
            self.assertTrue(database_path.exists())

    def test_init_storage_command_is_idempotent(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            command = [
                sys.executable,
                "-m",
                "grant_radar.cli",
                "init-storage",
                "--repo-root",
                tmpdir,
            ]

            first = subprocess.run(
                command,
                check=False,
                capture_output=True,
                text=True,
                env={**os.environ, "PYTHONPATH": "src"},
            )
            second = subprocess.run(
                command,
                check=False,
                capture_output=True,
                text=True,
                env={**os.environ, "PYTHONPATH": "src"},
            )

            self.assertEqual(first.returncode, 0, first.stderr)
            self.assertEqual(second.returncode, 0, second.stderr)
```

- [ ] **Step 2: Run test to verify it fails**

Run:

```bash
PYTHONPATH=src python3 -m unittest tests/test_cli.py -v
```

Expected: FAIL or ERROR because `grant_radar.cli` does not exist.

- [ ] **Step 3: Implement CLI**

Create `src/grant_radar/cli.py`:

```python
import argparse
from pathlib import Path

from grant_radar.config import AppPaths
from grant_radar.db import initialize_database
from grant_radar.eligibility_seed import seed_default_eligibility_rules


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="grant-radar")
    subparsers = parser.add_subparsers(dest="command", required=True)

    init_storage = subparsers.add_parser("init-storage")
    init_storage.add_argument("--repo-root", required=True)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command == "init-storage":
        paths = AppPaths.from_repo_root(Path(args.repo_root))
        initialize_database(paths)
        seed_default_eligibility_rules(paths)
        print(f"initialized {paths.database_path}")
        return 0

    parser.error(f"unknown command: {args.command}")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
```

- [ ] **Step 4: Run CLI test to verify it passes**

Run:

```bash
PYTHONPATH=src python3 -m unittest tests/test_cli.py -v
```

Expected: PASS, 2 tests.

- [ ] **Step 5: Run full storage test suite**

Run:

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v
```

Expected: PASS for all tests.

- [ ] **Step 6: Commit**

Run:

```bash
git add src/grant_radar/cli.py tests/test_cli.py
git commit -m "feat: add storage initialization cli"
```

## Review Disposition

Accepted changes from external plan review:

- Version eligibility rules by `(rule_id, rule_version)` and store agency/mechanism match dimensions in child tables.
- Version parsed historical award and live opportunity snapshots by `parsed_fields_hash` and `parser_version`.
- Keep optional NIH/NSF parsed fields nullable and store `parse_status` / `parse_notes` explicitly.
- Move score weights into `ScoreWeights` and `score_weight_versions` instead of hardcoding weights inside `ScoreBreakdown`.
- Add dossier provenance fields: `profile_id`, `score_weight_version_id`, `applied_rule_versions_json`, and `scoring_engine_version`.
- Add `path_miner_version` and `generated_at` to `funding_paths`.
- Make raw payload file paths content-addressed by SHA-256 instead of date-addressed.
- Add CLI idempotency coverage.

Accepted changes from Claude Code implementation review:

- Store raw payloads as bytes plus `content_type`, not JSON-only objects, so RSS/XML and HTML source payloads remain byte-for-byte auditable.
- Ensure `content_sha256` is computed from the exact bytes written to disk.
- Seed the initial active score-weight version during `init-storage`.
- Add schema constraints for a single active score-weight version and a single current award/opportunity snapshot.
- Close SQLite connections after each repository/database context.
- Make `RawRecordRepository.upsert` update parse metadata for the same fetched source record.
- Reject same-version eligibility rule content changes, forcing a `rule_version` bump for explainability.
- Validate UTC timestamps, controlled statuses, score-weight sums, and non-empty eligibility match dimensions.

Clarified scope decisions:

- `feed_status` and `user_preferences` are included as minimal tables, but connector health logic and preference-learning behavior are deferred to workflow/dashboard plans.
- `funding_paths.supporting_award_ids_json`, `match_dossiers.matched_funding_paths_json`, and `match_dossiers.matched_deer_sources_json` remain JSON in this storage MVP. Normalized join tables can be added when query patterns require them.
- `match_dossiers.track` remains deliberate. It represents the user's route (`academic` vs `startup`), not the source opportunity identity, so one opportunity can be scored separately under different strategic tracks.
- Score-weight CRUD beyond the default seed and `score_weight_versions` table is deferred to the scoring-engine plan.
- Live-opportunity and historical-award repository methods that manage `is_current` transitions are deferred to connector plans; the storage layer now enforces only one current row.

## Self-Review Checklist

- Spec coverage: this plan implements the storage principles, raw payload auditability, deterministic eligibility rule storage, and score-module data model required by `docs/superpowers/specs/2026-04-26-grant-radar-design.md`.
- Deferred intentionally: NIH/NSF connectors, wiki profile parser, matching/scoring algorithms, dashboard UI, scheduler, embeddings, and authentication. These need separate implementation plans after the storage layer exists.
- Placeholder scan: no task depends on unspecified files or undefined class names.
- Type consistency: `AppPaths`, `RawRecord`, `EligibilityRule`, `ScoreWeights`, `ScoreBreakdown`, `RawRecordRepository`, and `EligibilityRuleRepository` names are consistent across tasks.
