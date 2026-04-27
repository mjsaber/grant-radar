# NIH RePORTER Historical Connector Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a connector that reads an existing `ResearchProfile`, fetches NIH RePORTER historical projects, stores raw auditable payloads, and writes normalized `historical_awards` rows.

**Architecture:** Keep the connector isolated under `src/grant_radar/nih_reporter.py` with clear query-builder, client, parser, and runner boundaries. Add a `HistoricalAward` dataclass plus repository persistence in the existing storage layer, then expose one CLI command for dry-run and live fetch.

**Tech Stack:** Python stdlib only, SQLite, `unittest`, existing `raw_store`, existing profile persistence and CLI conventions.

---

## Files

- Create: `src/grant_radar/nih_reporter.py` — NIH request payloads, HTTP client, parser, run orchestration, summary objects.
- Modify: `src/grant_radar/models.py` — add `HistoricalAward` dataclass and validation.
- Modify: `src/grant_radar/repositories.py` — add `HistoricalAwardRepository` with current-row superseding.
- Modify: `src/grant_radar/cli.py` — add `historical-awards fetch-nih` command and options.
- Create: `tests/test_nih_reporter.py` — unit tests for query builder, parser, runner, repository, and dry-run.
- Modify: `tests/test_cli.py` — CLI coverage for dry-run and missing-profile behavior.

## Task 1: Query Builder

**Files:**
- Create: `src/grant_radar/nih_reporter.py`
- Test: `tests/test_nih_reporter.py`

- [ ] **Step 1: Write failing test for building a payload from a profile query family**

```python
def test_query_builder_uses_query_family_terms_and_fiscal_years(self):
    profile = profile_from_dict(dict(VALID_PROFILE))
    builder = NihReporterQueryBuilder(fiscal_years=(2022, 2023), page_size=25)

    planned = builder.build(profile)

    self.assertEqual(len(planned), 1)
    self.assertEqual(planned[0].query_family_name, "cns_delivery")
    self.assertEqual(planned[0].payload["criteria"]["fiscal_years"], [2022, 2023])
    self.assertEqual(planned[0].payload["limit"], 25)
    self.assertIn("blood brain barrier", planned[0].payload["criteria"]["advanced_text_search"]["search_text"])
```

- [ ] **Step 2: Run the test to verify RED**

Run: `PYTHONPATH=src python3 -m unittest tests.test_nih_reporter.NihReporterQueryBuilderTests.test_query_builder_uses_query_family_terms_and_fiscal_years -v`

Expected: fail because `grant_radar.nih_reporter` does not exist.

- [ ] **Step 3: Implement minimal query builder**

Create `NihReporterQueryBuilder`, `NihReporterPlannedQuery`, default include fields, term extraction for `terms`, `keywords`, and `search_terms`, and deterministic request payloads.

- [ ] **Step 4: Run the test to verify GREEN**

Run: `PYTHONPATH=src python3 -m unittest tests.test_nih_reporter.NihReporterQueryBuilderTests.test_query_builder_uses_query_family_terms_and_fiscal_years -v`

Expected: pass.

## Task 2: Award Parser

**Files:**
- Modify: `src/grant_radar/models.py`
- Modify: `src/grant_radar/nih_reporter.py`
- Test: `tests/test_nih_reporter.py`

- [ ] **Step 1: Write failing test for parsing NIH project JSON**

```python
def test_parser_maps_nih_project_to_historical_award(self):
    parser = NihReporterAwardParser()
    parsed = parser.parse(sample_project(), raw_record_id=42)

    self.assertEqual(parsed.award.source_system, "nih_reporter")
    self.assertEqual(parsed.award.source_record_id, "12345")
    self.assertEqual(parsed.award.title, "Nanocapsules for CNS Delivery")
    self.assertEqual(parsed.award.agency, "NIH")
    self.assertEqual(parsed.award.institute_or_division, "NINDS")
    self.assertEqual(parsed.award.mechanism_or_award_type, "R01")
    self.assertEqual(parsed.award.parse_status, "parsed")
    self.assertEqual(len(parsed.award.parsed_fields_hash), 64)
```

- [ ] **Step 2: Run the parser test to verify RED**

Run: `PYTHONPATH=src python3 -m unittest tests.test_nih_reporter.NihReporterAwardParserTests.test_parser_maps_nih_project_to_historical_award -v`

Expected: fail because parser/model does not exist.

- [ ] **Step 3: Implement `HistoricalAward` and parser**

Add a frozen dataclass matching `historical_awards` columns, stable JSON hashing, source id extraction from `appl_id` or `project_num`, official URL fallback, IC/name extraction, PI/officer name extraction, and parse notes for missing optional fields.

- [ ] **Step 4: Run parser tests to verify GREEN**

Run: `PYTHONPATH=src python3 -m unittest tests.test_nih_reporter.NihReporterAwardParserTests -v`

Expected: pass.

## Task 3: Historical Award Repository

**Files:**
- Modify: `src/grant_radar/repositories.py`
- Test: `tests/test_nih_reporter.py`

- [ ] **Step 1: Write failing tests for insert, idempotency, and superseding**

```python
def test_repository_inserts_current_award(self):
    repository.upsert(award)
    loaded = repository.list_current()
    self.assertEqual(len(loaded), 1)
    self.assertEqual(loaded[0].source_record_id, "12345")


def test_repository_same_hash_is_idempotent(self):
    first_id = repository.upsert(award)
    second_id = repository.upsert(award)
    self.assertEqual(first_id, second_id)
    self.assertEqual(repository.count_current("nih_reporter", "12345"), 1)


def test_repository_changed_hash_supersedes_current_row(self):
    repository.upsert(award)
    changed = dataclasses.replace(award, title="Changed", parsed_fields_hash="b" * 64)
    repository.upsert(changed)
    self.assertEqual(repository.count_current("nih_reporter", "12345"), 1)
    self.assertEqual(repository.count_all("nih_reporter", "12345"), 2)
```

- [ ] **Step 2: Run repository tests to verify RED**

Run: `PYTHONPATH=src python3 -m unittest tests.test_nih_reporter.HistoricalAwardRepositoryTests -v`

Expected: fail because repository does not exist.

- [ ] **Step 3: Implement repository**

Use one DB transaction per upsert: return existing id for identical `(source_system, source_record_id, parsed_fields_hash, parser_version)`, mark old current rows `is_current = 0` with `superseded_at`, then insert the new current row.

- [ ] **Step 4: Run repository tests to verify GREEN**

Run: `PYTHONPATH=src python3 -m unittest tests.test_nih_reporter.HistoricalAwardRepositoryTests -v`

Expected: pass.

## Task 4: Runner and Raw Storage

**Files:**
- Modify: `src/grant_radar/nih_reporter.py`
- Test: `tests/test_nih_reporter.py`

- [ ] **Step 1: Write failing runner tests**

```python
def test_runner_requires_profile_before_network(self):
    client = FakeClient([])
    with self.assertRaises(ProfileNotFoundError):
        run_nih_reporter_fetch(paths, client=client, fetched_at="2026-04-26T12:00:00Z")
    self.assertEqual(client.requests, [])


def test_runner_stores_raw_payload_and_award(self):
    profile_repository.upsert(profile_from_dict(VALID_PROFILE))
    summary = run_nih_reporter_fetch(paths, client=FakeClient([sample_response()]), fetched_at="2026-04-26T12:00:00Z", max_pages=1)
    self.assertEqual(summary.awards_parsed, 1)
    self.assertEqual(summary.raw_records_written, 1)
    self.assertTrue(next(paths.raw_dir.rglob("*.json")).exists())
```

- [ ] **Step 2: Run runner tests to verify RED**

Run: `PYTHONPATH=src python3 -m unittest tests.test_nih_reporter.NihReporterRunnerTests -v`

Expected: fail because runner does not exist.

- [ ] **Step 3: Implement runner**

Call `require_research_profile`, build planned queries, use injected or real client, write deterministic per-project JSON bytes with `write_raw_payload`, upsert `RawRecord`, parse and upsert `HistoricalAward`, and return a summary with fetched, parsed, skipped, and error counts.

- [ ] **Step 4: Run runner tests to verify GREEN**

Run: `PYTHONPATH=src python3 -m unittest tests.test_nih_reporter.NihReporterRunnerTests -v`

Expected: pass.

## Task 5: CLI Integration

**Files:**
- Modify: `src/grant_radar/cli.py`
- Modify: `tests/test_cli.py`

- [ ] **Step 1: Write failing CLI tests**

```python
def test_fetch_nih_dry_run_reports_planned_queries(self):
    # import VALID_PROFILE into temp DB, run CLI with --dry-run, assert no raw_records and output contains cns_delivery


def test_fetch_nih_requires_profile(self):
    # run CLI without importing a profile, assert nonzero exit and stderr says Run profile import
```

- [ ] **Step 2: Run CLI tests to verify RED**

Run: `PYTHONPATH=src python3 -m unittest tests.test_cli.CliTests.test_fetch_nih_requires_profile tests.test_cli.CliTests.test_fetch_nih_dry_run_reports_planned_queries -v`

Expected: fail because CLI command does not exist.

- [ ] **Step 3: Implement CLI command**

Add `historical-awards fetch-nih --repo-root . --fiscal-years 2022,2023,2024,2025,2026 --max-pages 1 --page-size 25 --dry-run`. Dry-run must initialize storage, require profile, build planned queries, print query-family names, and create no raw records.

- [ ] **Step 4: Run CLI tests to verify GREEN**

Run: `PYTHONPATH=src python3 -m unittest tests.test_cli -v`

Expected: pass.

## Task 6: Verification With Generated Profile

**Files:**
- Runtime only: `.grant-radar/profile-builds/deer-profile-2026-04-27-70d6e5ea.json`
- Runtime DB: `.grant-radar/grant-radar.sqlite3`

- [ ] **Step 1: Confirm profile exists**

Run: `PYTHONPATH=src python3 -m grant_radar.cli profile check --repo-root .`

Expected: `deer-profile-2026-04-27-70d6e5ea`.

- [ ] **Step 2: Run dry-run against generated profile**

Run: `PYTHONPATH=src python3 -m grant_radar.cli historical-awards fetch-nih --repo-root . --fiscal-years 2022,2023,2024,2025,2026 --max-pages 1 --page-size 2 --dry-run`

Expected: prints 9 planned query families and performs no network calls.

- [ ] **Step 3: Run live smoke fetch against generated profile**

Run: `PYTHONPATH=src python3 -m grant_radar.cli historical-awards fetch-nih --repo-root . --fiscal-years 2022,2023,2024,2025,2026 --max-pages 1 --page-size 2`

Expected: uses NIH RePORTER successfully, writes raw records and historical awards, and prints a summary. Runtime data remains under ignored `.grant-radar/`.

- [ ] **Step 4: Run full test suite**

Run: `PYTHONPATH=src python3 -m unittest discover -s tests -v`

Expected: all tests pass.

## Task 7: Claude Code Review and Fixes

**Files:**
- All files changed since `60ab808`.

- [ ] **Step 1: Commit implementation before review**

Run: `git add src tests docs/superpowers/plans/2026-04-26-nih-reporter-historical-connector.md && git commit -m "feat: add nih reporter historical connector"`

- [ ] **Step 2: Run Claude Code review**

Run: `claude -p "Review the NIH RePORTER historical connector implementation from BASE_SHA to HEAD_SHA against docs/superpowers/specs/2026-04-26-nih-reporter-historical-connector-design.md and docs/superpowers/plans/2026-04-26-nih-reporter-historical-connector.md. Focus on correctness, data auditability, idempotency, failure behavior, CLI behavior, and test coverage. Return Critical/Important/Minor issues only." --setting-sources project,local --tools ""`

- [ ] **Step 3: Evaluate review feedback**

Apply only technically valid Critical and Important feedback. Push back or document why not changing if a recommendation conflicts with the approved spec, YAGNI, or current codebase constraints.

- [ ] **Step 4: Re-run full verification and commit review fixes**

Run: `PYTHONPATH=src python3 -m unittest discover -s tests -v` and rerun the generated-profile dry-run. Commit fixes with `git commit -m "fix: address nih reporter connector review"` if code changed.

## Self-Review

- Spec coverage: query building, profile guard, NIH client, raw storage, normalized awards, idempotency, CLI, dry-run, generated-profile test, and Claude review are covered.
- Red-flag scan: no deferred implementation steps remain.
- Type consistency: plan uses `ResearchProfile`, `RawRecord`, `HistoricalAward`, `NihReporterQueryBuilder`, `NihReporterAwardParser`, `HistoricalAwardRepository`, and `run_nih_reporter_fetch` consistently.
