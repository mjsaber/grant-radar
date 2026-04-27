# Profile Persistence Interface Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add the storage-facing interface that lets a separate LLM profile builder import a structured `ResearchProfile` into SQLite and lets Grant Radar workflows require an existing profile.

**Architecture:** Keep profile generation outside Grant Radar workflow. Implement a `ResearchProfile` dataclass, JSON loader, repository, workflow guard, and CLI import/check commands. Store only generated profile records in `research_profiles`; do not crawl `deer-wiki`, call an LLM, or read raw source files in this layer.

**Tech Stack:** Python 3.11+, standard-library `json`, `dataclasses`, `pathlib`, `unittest`, `sqlite3`; existing `grant_radar` storage modules.

---

## File Structure

- Modify `src/grant_radar/models.py` to add `ResearchProfile`.
- Create `src/grant_radar/profiles.py` for JSON conversion, validation, `ProfileNotFoundError`, and `require_research_profile`.
- Modify `src/grant_radar/repositories.py` to add `ResearchProfileRepository`.
- Modify `src/grant_radar/cli.py` to add `profile import` and `profile check` subcommands.
- Create `tests/test_profile_persistence.py` for model/repository/guard behavior.
- Create `tests/test_profile_cli.py` for CLI import/check behavior.

## Data Contract

The profile JSON accepted by this implementation is:

```json
{
  "profile_id": "deer-profile-2026-04-26",
  "generated_at": "2026-04-26T12:00:00Z",
  "wiki_commit": "abc123",
  "generator_version": "profile-builder:v1",
  "topic_terms": ["nanocapsule", "CNS delivery"],
  "query_families": [
    {
      "name": "cns_delivery",
      "terms": ["blood brain barrier", "protein delivery"],
      "source_refs": ["deer-wiki/topics/cns-delivery.md"]
    }
  ],
  "source_refs": ["deer-wiki/index.md", "deer-wiki/topics/cns-delivery.md"],
  "embedding_refs": [],
  "academic_track": {"agencies": ["NIH", "NSF"], "pi_eligible": true},
  "startup_track": {"mechanisms": ["SBIR", "STTR"]},
  "eligibility_refs": ["deer-wiki/sources/S15-eligibility-profile.md"],
  "negative_filters": ["NSF CAREER without tenure-track-equivalent documentation"]
}
```

### Task 1: ResearchProfile Model and JSON Loader

**Files:**
- Modify: `src/grant_radar/models.py`
- Create: `src/grant_radar/profiles.py`
- Test: `tests/test_profile_persistence.py`

- [ ] **Step 1: Write failing profile model/loader tests**

Create `tests/test_profile_persistence.py`:

```python
import tempfile
import unittest
from pathlib import Path

from grant_radar.profiles import load_research_profile_json, profile_from_dict


VALID_PROFILE = {
    "profile_id": "deer-profile-2026-04-26",
    "generated_at": "2026-04-26T12:00:00Z",
    "wiki_commit": "abc123",
    "generator_version": "profile-builder:v1",
    "topic_terms": ["nanocapsule", "CNS delivery"],
    "query_families": [
        {
            "name": "cns_delivery",
            "terms": ["blood brain barrier", "protein delivery"],
            "source_refs": ["deer-wiki/topics/cns-delivery.md"],
        }
    ],
    "source_refs": ["deer-wiki/index.md", "deer-wiki/topics/cns-delivery.md"],
    "embedding_refs": [],
    "academic_track": {"agencies": ["NIH", "NSF"], "pi_eligible": True},
    "startup_track": {"mechanisms": ["SBIR", "STTR"]},
    "eligibility_refs": ["deer-wiki/sources/S15-eligibility-profile.md"],
    "negative_filters": ["NSF CAREER without tenure-track-equivalent documentation"],
}


class ResearchProfileModelTests(unittest.TestCase):
    def test_profile_from_dict_validates_and_normalizes_profile(self):
        profile = profile_from_dict(VALID_PROFILE)

        self.assertEqual(profile.profile_id, "deer-profile-2026-04-26")
        self.assertEqual(profile.topic_terms, ("nanocapsule", "CNS delivery"))
        self.assertEqual(profile.source_refs[0], "deer-wiki/index.md")
        self.assertEqual(profile.academic_track["pi_eligible"], True)

    def test_profile_from_dict_requires_required_fields(self):
        payload = dict(VALID_PROFILE)
        del payload["wiki_commit"]

        with self.assertRaises(ValueError) as error:
            profile_from_dict(payload)

        self.assertIn("missing required profile field: wiki_commit", str(error.exception))

    def test_profile_from_dict_rejects_invalid_generated_at(self):
        payload = dict(VALID_PROFILE)
        payload["generated_at"] = "not-a-timestamp"

        with self.assertRaises(ValueError):
            profile_from_dict(payload)

    def test_load_research_profile_json_reads_profile_file(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            profile_path = Path(tmpdir) / "profile.json"
            profile_path.write_text(
                '{"profile_id":"deer-profile-2026-04-26",'
                '"generated_at":"2026-04-26T12:00:00Z",'
                '"wiki_commit":"abc123",'
                '"generator_version":"profile-builder:v1",'
                '"topic_terms":["nanocapsule"],'
                '"query_families":[],'
                '"source_refs":["deer-wiki/index.md"],'
                '"embedding_refs":[],'
                '"academic_track":{},'
                '"startup_track":{},'
                '"eligibility_refs":[],'
                '"negative_filters":[]}',
                encoding="utf-8",
            )

            profile = load_research_profile_json(profile_path)

        self.assertEqual(profile.profile_id, "deer-profile-2026-04-26")
```

- [ ] **Step 2: Run test to verify it fails**

Run:

```bash
PYTHONPATH=src python3 -m unittest tests/test_profile_persistence.py -v
```

Expected: FAIL or ERROR because `grant_radar.profiles` and `ResearchProfile` do not exist.

- [ ] **Step 3: Add ResearchProfile and profile JSON loader**

Append to `src/grant_radar/models.py`:

```python
from typing import Any


@dataclass(frozen=True)
class ResearchProfile:
    profile_id: str
    generated_at: str
    wiki_commit: str
    generator_version: str
    topic_terms: tuple[str, ...]
    query_families: tuple[dict[str, Any], ...]
    source_refs: tuple[str, ...]
    embedding_refs: tuple[str, ...]
    academic_track: dict[str, Any]
    startup_track: dict[str, Any]
    eligibility_refs: tuple[str, ...]
    negative_filters: tuple[str, ...]

    def __post_init__(self) -> None:
        validate_utc_timestamp(self.generated_at)
        if not self.profile_id:
            raise ValueError("profile_id is required")
        if not self.wiki_commit:
            raise ValueError("wiki_commit is required")
        if not self.generator_version:
            raise ValueError("generator_version is required")
        if not self.source_refs:
            raise ValueError("at least one source_ref is required")
```

Create `src/grant_radar/profiles.py`:

```python
import json
from pathlib import Path
from typing import Any

from grant_radar.models import ResearchProfile


REQUIRED_PROFILE_FIELDS = (
    "profile_id",
    "generated_at",
    "wiki_commit",
    "generator_version",
    "topic_terms",
    "query_families",
    "source_refs",
    "embedding_refs",
    "academic_track",
    "startup_track",
    "eligibility_refs",
    "negative_filters",
)


class ProfileNotFoundError(RuntimeError):
    pass


def require_field(payload: dict[str, Any], field_name: str) -> Any:
    if field_name not in payload:
        raise ValueError(f"missing required profile field: {field_name}")
    return payload[field_name]


def tuple_of_strings(value: Any, field_name: str) -> tuple[str, ...]:
    if not isinstance(value, list):
        raise ValueError(f"{field_name} must be a list")
    if not all(isinstance(item, str) for item in value):
        raise ValueError(f"{field_name} must contain only strings")
    return tuple(value)


def tuple_of_dicts(value: Any, field_name: str) -> tuple[dict[str, Any], ...]:
    if not isinstance(value, list):
        raise ValueError(f"{field_name} must be a list")
    if not all(isinstance(item, dict) for item in value):
        raise ValueError(f"{field_name} must contain only objects")
    return tuple(value)


def dict_field(value: Any, field_name: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ValueError(f"{field_name} must be an object")
    return value


def profile_from_dict(payload: dict[str, Any]) -> ResearchProfile:
    for field_name in REQUIRED_PROFILE_FIELDS:
        require_field(payload, field_name)

    return ResearchProfile(
        profile_id=str(payload["profile_id"]),
        generated_at=str(payload["generated_at"]),
        wiki_commit=str(payload["wiki_commit"]),
        generator_version=str(payload["generator_version"]),
        topic_terms=tuple_of_strings(payload["topic_terms"], "topic_terms"),
        query_families=tuple_of_dicts(payload["query_families"], "query_families"),
        source_refs=tuple_of_strings(payload["source_refs"], "source_refs"),
        embedding_refs=tuple_of_strings(payload["embedding_refs"], "embedding_refs"),
        academic_track=dict_field(payload["academic_track"], "academic_track"),
        startup_track=dict_field(payload["startup_track"], "startup_track"),
        eligibility_refs=tuple_of_strings(payload["eligibility_refs"], "eligibility_refs"),
        negative_filters=tuple_of_strings(payload["negative_filters"], "negative_filters"),
    )


def load_research_profile_json(profile_path: Path) -> ResearchProfile:
    try:
        payload = json.loads(profile_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as error:
        raise ValueError(f"invalid profile JSON: {profile_path}") from error
    if not isinstance(payload, dict):
        raise ValueError("profile JSON must be an object")
    return profile_from_dict(payload)
```

- [ ] **Step 4: Run test to verify it passes**

Run:

```bash
PYTHONPATH=src python3 -m unittest tests/test_profile_persistence.py -v
```

Expected: PASS, 4 tests.

- [ ] **Step 5: Commit**

Run:

```bash
git add src/grant_radar/models.py src/grant_radar/profiles.py tests/test_profile_persistence.py
git commit -m "feat: add research profile model"
```

### Task 2: ResearchProfile Repository and Workflow Guard

**Files:**
- Modify: `src/grant_radar/repositories.py`
- Modify: `src/grant_radar/profiles.py`
- Modify: `tests/test_profile_persistence.py`

- [ ] **Step 1: Add failing repository and guard tests**

Append to `tests/test_profile_persistence.py`:

```python
from grant_radar.config import AppPaths
from grant_radar.db import initialize_database
from grant_radar.profiles import ProfileNotFoundError, require_research_profile
from grant_radar.repositories import ResearchProfileRepository


class ResearchProfileRepositoryTests(unittest.TestCase):
    def test_repository_upserts_and_reads_profile(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = AppPaths.from_repo_root(Path(tmpdir))
            initialize_database(paths)
            profile = profile_from_dict(VALID_PROFILE)
            repository = ResearchProfileRepository(paths)

            profile_id = repository.upsert(profile)
            loaded = repository.get_by_id(profile_id)

        self.assertEqual(loaded.profile_id, profile.profile_id)
        self.assertEqual(loaded.topic_terms, profile.topic_terms)
        self.assertEqual(loaded.source_refs, profile.source_refs)

    def test_repository_reimport_same_profile_is_idempotent(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = AppPaths.from_repo_root(Path(tmpdir))
            initialize_database(paths)
            profile = profile_from_dict(VALID_PROFILE)
            repository = ResearchProfileRepository(paths)

            first_id = repository.upsert(profile)
            second_id = repository.upsert(profile)

        self.assertEqual(first_id, second_id)

    def test_repository_reimport_same_content_ignores_generated_at_and_profile_id(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = AppPaths.from_repo_root(Path(tmpdir))
            initialize_database(paths)
            repository = ResearchProfileRepository(paths)
            original = profile_from_dict(VALID_PROFILE)
            rerun_payload = dict(VALID_PROFILE)
            rerun_payload["profile_id"] = "rerun-profile-id"
            rerun_payload["generated_at"] = "2026-04-27T12:00:00Z"

            original_id = repository.upsert(original)
            rerun_id = repository.upsert(profile_from_dict(rerun_payload))

        self.assertEqual(original_id, "deer-profile-2026-04-26")
        self.assertEqual(rerun_id, "deer-profile-2026-04-26")

    def test_repository_rejects_changed_profile_for_same_commit_and_generator(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = AppPaths.from_repo_root(Path(tmpdir))
            initialize_database(paths)
            repository = ResearchProfileRepository(paths)
            repository.upsert(profile_from_dict(VALID_PROFILE))
            changed = dict(VALID_PROFILE)
            changed["profile_id"] = "changed-profile"
            changed["topic_terms"] = ["different"]

            with self.assertRaises(ValueError) as error:
                repository.upsert(profile_from_dict(changed))

        self.assertIn("existing research profile differs", str(error.exception))

    def test_get_latest_returns_newest_generated_profile(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = AppPaths.from_repo_root(Path(tmpdir))
            initialize_database(paths)
            repository = ResearchProfileRepository(paths)
            older = dict(VALID_PROFILE)
            older["profile_id"] = "older"
            older["generated_at"] = "2026-04-25T12:00:00Z"
            older["wiki_commit"] = "older-commit"
            newer = dict(VALID_PROFILE)
            newer["profile_id"] = "newer"
            newer["generated_at"] = "2026-04-26T12:00:00Z"
            newer["wiki_commit"] = "newer-commit"

            repository.upsert(profile_from_dict(older))
            repository.upsert(profile_from_dict(newer))
            latest = repository.get_latest()

        self.assertEqual(latest.profile_id, "newer")

    def test_require_research_profile_raises_clear_error_when_missing(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = AppPaths.from_repo_root(Path(tmpdir))
            initialize_database(paths)

            with self.assertRaises(ProfileNotFoundError) as error:
                require_research_profile(paths)

        self.assertIn("Run profile import", str(error.exception))

    def test_require_research_profile_raises_clear_error_when_database_uninitialized(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = AppPaths.from_repo_root(Path(tmpdir))

            with self.assertRaises(ProfileNotFoundError) as error:
                require_research_profile(paths)

        self.assertIn("Run profile import", str(error.exception))

    def test_require_research_profile_returns_latest_profile(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = AppPaths.from_repo_root(Path(tmpdir))
            initialize_database(paths)
            repository = ResearchProfileRepository(paths)
            repository.upsert(profile_from_dict(VALID_PROFILE))

            profile = require_research_profile(paths)

        self.assertEqual(profile.profile_id, "deer-profile-2026-04-26")
```

- [ ] **Step 2: Run test to verify it fails**

Run:

```bash
PYTHONPATH=src python3 -m unittest tests/test_profile_persistence.py -v
```

Expected: FAIL or ERROR because `ResearchProfileRepository` and `require_research_profile` do not exist.

- [ ] **Step 3: Add repository serialization helpers and guard**

Append to `src/grant_radar/profiles.py`:

```python

def stable_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def profile_json_columns(profile: ResearchProfile) -> dict[str, str]:
    return {
        "topic_terms_json": stable_json(list(profile.topic_terms)),
        "query_families_json": stable_json(list(profile.query_families)),
        "source_refs_json": stable_json(list(profile.source_refs)),
        "embedding_refs_json": stable_json(list(profile.embedding_refs)),
        "academic_track_json": stable_json(profile.academic_track),
        "startup_track_json": stable_json(profile.startup_track),
        "eligibility_refs_json": stable_json(list(profile.eligibility_refs)),
        "negative_filters_json": stable_json(list(profile.negative_filters)),
    }


def profile_from_row(row: tuple[Any, ...]) -> ResearchProfile:
    return ResearchProfile(
        profile_id=row[0],
        generated_at=row[1],
        wiki_commit=row[2],
        generator_version=row[3],
        topic_terms=tuple(json.loads(row[4])),
        query_families=tuple(json.loads(row[5])),
        source_refs=tuple(json.loads(row[6])),
        embedding_refs=tuple(json.loads(row[7])),
        academic_track=json.loads(row[8]),
        startup_track=json.loads(row[9]),
        eligibility_refs=tuple(json.loads(row[10])),
        negative_filters=tuple(json.loads(row[11])),
    )


def require_research_profile(paths: "AppPaths") -> ResearchProfile:
    from grant_radar.repositories import ResearchProfileRepository

    try:
        return ResearchProfileRepository(paths).get_latest()
    except ProfileNotFoundError as error:
        raise ProfileNotFoundError(
            "No research profile found. Run profile import with a generated profile JSON before running Grant Radar workflow."
        ) from error
```

Modify imports at the top of `src/grant_radar/profiles.py`:

```python
from grant_radar.config import AppPaths
```

Modify imports at the top of `src/grant_radar/repositories.py`:

```python
from grant_radar.models import EligibilityRule, RawRecord, ResearchProfile
from grant_radar.profiles import ProfileNotFoundError, profile_from_row, profile_json_columns
```

Append to `src/grant_radar/repositories.py`:

```python

class ResearchProfileRepository:
    def __init__(self, paths: AppPaths):
        self.paths = paths

    def upsert(self, profile: ResearchProfile) -> str:
        columns = profile_json_columns(profile)
        with connect(self.paths) as connection:
            existing = connection.execute(
                """
                select
                    profile_id,
                    generated_at,
                    wiki_commit,
                    generator_version,
                    topic_terms_json,
                    query_families_json,
                    source_refs_json,
                    embedding_refs_json,
                    academic_track_json,
                    startup_track_json,
                    eligibility_refs_json,
                    negative_filters_json
                from research_profiles
                where wiki_commit = ? and generator_version = ?
                """,
                (profile.wiki_commit, profile.generator_version),
            ).fetchone()
            if existing is not None:
                existing_profile = profile_from_row(existing)
                if existing_profile != profile:
                    raise ValueError(
                        "existing research profile differs for wiki_commit and generator_version"
                    )
                return existing_profile.profile_id

            connection.execute(
                """
                insert into research_profiles (
                    profile_id,
                    generated_at,
                    wiki_commit,
                    generator_version,
                    topic_terms_json,
                    query_families_json,
                    source_refs_json,
                    embedding_refs_json,
                    academic_track_json,
                    startup_track_json,
                    eligibility_refs_json,
                    negative_filters_json
                ) values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    profile.profile_id,
                    profile.generated_at,
                    profile.wiki_commit,
                    profile.generator_version,
                    columns["topic_terms_json"],
                    columns["query_families_json"],
                    columns["source_refs_json"],
                    columns["embedding_refs_json"],
                    columns["academic_track_json"],
                    columns["startup_track_json"],
                    columns["eligibility_refs_json"],
                    columns["negative_filters_json"],
                ),
            )
        return profile.profile_id

    def exists(self) -> bool:
        with connect(self.paths) as connection:
            row = connection.execute("select 1 from research_profiles limit 1").fetchone()
        return row is not None

    def get_by_id(self, profile_id: str) -> ResearchProfile:
        with connect(self.paths) as connection:
            row = connection.execute(
                """
                select
                    profile_id,
                    generated_at,
                    wiki_commit,
                    generator_version,
                    topic_terms_json,
                    query_families_json,
                    source_refs_json,
                    embedding_refs_json,
                    academic_track_json,
                    startup_track_json,
                    eligibility_refs_json,
                    negative_filters_json
                from research_profiles
                where profile_id = ?
                """,
                (profile_id,),
            ).fetchone()
        if row is None:
            raise KeyError(f"research profile not found: {profile_id}")
        return profile_from_row(row)

    def get_latest(self) -> ResearchProfile:
        with connect(self.paths) as connection:
            row = connection.execute(
                """
                select
                    profile_id,
                    generated_at,
                    wiki_commit,
                    generator_version,
                    topic_terms_json,
                    query_families_json,
                    source_refs_json,
                    embedding_refs_json,
                    academic_track_json,
                    startup_track_json,
                    eligibility_refs_json,
                    negative_filters_json
                from research_profiles
                order by generated_at desc, profile_id desc
                limit 1
                """
            ).fetchone()
        if row is None:
            raise ProfileNotFoundError("no research profile found")
        return profile_from_row(row)
```

- [ ] **Step 4: Run test to verify it passes**

Run:

```bash
PYTHONPATH=src python3 -m unittest tests/test_profile_persistence.py -v
```

Expected: PASS, 10 tests.

- [ ] **Step 5: Commit**

Run:

```bash
git add src/grant_radar/models.py src/grant_radar/profiles.py src/grant_radar/repositories.py tests/test_profile_persistence.py
git commit -m "feat: persist research profiles"
```

### Task 3: Profile CLI Import and Check

**Files:**
- Modify: `src/grant_radar/cli.py`
- Create: `tests/test_profile_cli.py`

- [ ] **Step 1: Write failing CLI tests**

Create `tests/test_profile_cli.py`:

```python
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


VALID_PROFILE = {
    "profile_id": "deer-profile-2026-04-26",
    "generated_at": "2026-04-26T12:00:00Z",
    "wiki_commit": "abc123",
    "generator_version": "profile-builder:v1",
    "topic_terms": ["nanocapsule", "CNS delivery"],
    "query_families": [],
    "source_refs": ["deer-wiki/index.md"],
    "embedding_refs": [],
    "academic_track": {"agencies": ["NIH", "NSF"]},
    "startup_track": {"mechanisms": ["SBIR", "STTR"]},
    "eligibility_refs": ["deer-wiki/sources/S15-eligibility-profile.md"],
    "negative_filters": [],
}


class ProfileCliTests(unittest.TestCase):
    def test_profile_check_fails_before_import(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "grant_radar.cli",
                    "init-storage",
                    "--repo-root",
                    tmpdir,
                ],
                check=True,
                capture_output=True,
                text=True,
                env={**os.environ, "PYTHONPATH": "src"},
            )

            result = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "grant_radar.cli",
                    "profile",
                    "check",
                    "--repo-root",
                    tmpdir,
                ],
                check=False,
                capture_output=True,
                text=True,
                env={**os.environ, "PYTHONPATH": "src"},
            )

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("No research profile found", result.stderr)

    def test_profile_import_then_check_succeeds(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            profile_path = Path(tmpdir) / "profile.json"
            profile_path.write_text(json.dumps(VALID_PROFILE), encoding="utf-8")
            import_result = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "grant_radar.cli",
                    "profile",
                    "import",
                    "--repo-root",
                    tmpdir,
                    "--profile-json",
                    str(profile_path),
                ],
                check=False,
                capture_output=True,
                text=True,
                env={**os.environ, "PYTHONPATH": "src"},
            )
            check_result = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "grant_radar.cli",
                    "profile",
                    "check",
                    "--repo-root",
                    tmpdir,
                ],
                check=False,
                capture_output=True,
                text=True,
                env={**os.environ, "PYTHONPATH": "src"},
            )

        self.assertEqual(import_result.returncode, 0, import_result.stderr)
        self.assertIn("imported deer-profile-2026-04-26", import_result.stdout)
        self.assertEqual(check_result.returncode, 0, check_result.stderr)
        self.assertIn("deer-profile-2026-04-26", check_result.stdout)
```

- [ ] **Step 2: Run test to verify it fails**

Run:

```bash
PYTHONPATH=src python3 -m unittest tests/test_profile_cli.py -v
```

Expected: FAIL because the CLI does not have `profile import` or `profile check` subcommands.

- [ ] **Step 3: Implement CLI profile subcommands**

Modify `src/grant_radar/cli.py` imports:

```python
import sys

from grant_radar.profiles import ProfileNotFoundError, load_research_profile_json
from grant_radar.repositories import ResearchProfileRepository
```

Modify `build_parser()` after `init-storage` setup:

```python
    profile = subparsers.add_parser("profile")
    profile_subparsers = profile.add_subparsers(dest="profile_command", required=True)

    import_profile = profile_subparsers.add_parser("import")
    import_profile.add_argument("--repo-root", required=True)
    import_profile.add_argument("--profile-json", required=True)

    check_profile = profile_subparsers.add_parser("check")
    check_profile.add_argument("--repo-root", required=True)
```

Modify `main()` before the unknown-command fallback:

```python
    if args.command == "profile":
        paths = AppPaths.from_repo_root(Path(args.repo_root))
        initialize_database(paths)
        repository = ResearchProfileRepository(paths)

        if args.profile_command == "import":
            profile = load_research_profile_json(Path(args.profile_json))
            profile_id = repository.upsert(profile)
            print(f"imported {profile_id}")
            return 0

        if args.profile_command == "check":
            try:
                profile = repository.get_latest()
            except ProfileNotFoundError as error:
                print(
                    "No research profile found. Run profile import with a generated profile JSON before running Grant Radar workflow.",
                    file=sys.stderr,
                )
                return 1
            print(profile.profile_id)
            return 0
```

- [ ] **Step 4: Run CLI tests to verify they pass**

Run:

```bash
PYTHONPATH=src python3 -m unittest tests/test_profile_cli.py -v
```

Expected: PASS, 2 tests.

- [ ] **Step 5: Run full test suite**

Run:

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v
```

Expected: PASS for all tests.

- [ ] **Step 6: Commit**

Run:

```bash
git add src/grant_radar/cli.py tests/test_profile_cli.py
git commit -m "feat: add profile import cli"
```

## Self-Review Checklist

- Spec coverage: this plan implements persistence, profile import, profile existence check, and workflow guard for generated profiles.
- Deferred intentionally: LLM calls, wikilink crawling, prompt design, embeddings, and workflow auto-generation.
- Placeholder scan: no `TBD`, `TODO`, `FIXME`, empty implementation steps, or unspecified test expectations remain.
- Type consistency: `ResearchProfile`, `ResearchProfileRepository`, `ProfileNotFoundError`, `profile_from_dict`, `load_research_profile_json`, and `require_research_profile` names are consistent across tasks.

## Claude Code Review Disposition

Accepted changes from implementation review:

- `require_research_profile` returns `ProfileNotFoundError` with the profile-import instruction even when the database has not been initialized.
- Repository idempotency compares generated business content and ignores `profile_id` / `generated_at` for repeated runs with the same `wiki_commit` and `generator_version`.
- CLI import conflicts are reported on stderr without traceback.
- Profile JSON loading wraps missing files and invalid/non-object JSON into clear `ValueError` messages.
- `ResearchProfileRepository.exists()` and profile input validation sad paths are covered by tests.
