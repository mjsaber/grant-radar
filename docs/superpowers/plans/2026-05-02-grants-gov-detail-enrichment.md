# Grants.gov Detail Enrichment Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Enrich Grants.gov live opportunity records with official `fetchOpportunity` detail payloads before scoring.

**Architecture:** Keep Search2 as discovery, add per-hit detail fetch as enrichment, parse detail payloads into `LiveOpportunity`, and fall back to existing partial search-hit parsing on recoverable detail failures. Raw storage remains the audit boundary.

**Tech Stack:** Python standard library HTTP client, SQLite repositories, `unittest`, existing `grant_radar` package patterns.

---

### Task 1: Detail Parser Tests

**Files:**
- Modify: `tests/test_grants_gov.py`
- Modify: `src/grant_radar/grants_gov.py`

- [ ] **Step 1: Write failing synopsis detail parser test**

Add a test that builds a detail response with top-level `opportunityNumber`, `opportunityTitle`, and a `synopsis` object containing `synopsisDesc`, `postingDate`, `responseDate`, and `applicantTypes`.

Expected behavior:

- `parse_detail(...).parse_status == "parsed"`
- `synopsis` contains stripped text from `synopsisDesc`
- `applicant_types_json` contains applicant type descriptions
- `mechanism` is the opportunity number

- [ ] **Step 2: Write failing forecast detail parser test**

Add a test using `forecast.forecastDesc` and `forecast.applicantEligibilityDesc`.

Expected behavior:

- `synopsis` contains stripped forecast text
- `eligibility_text` contains stripped eligibility text
- `posted_date` parses from `postingDate`

- [ ] **Step 3: Run parser tests for RED**

Run:

```bash
PYTHONPATH=src python3 -m unittest tests.test_grants_gov.GrantsGovTests.test_parser_maps_synopsis_detail_to_live_opportunity tests.test_grants_gov.GrantsGovTests.test_parser_maps_forecast_detail_to_live_opportunity -v
```

Expected: both tests fail because `parse_detail` does not exist.

- [ ] **Step 4: Implement minimal parser**

Add helpers in `src/grant_radar/grants_gov.py`:

- `strip_html_text(value)`
- `first_string(*values)`
- `parse_grants_gov_date(value)`
- `applicant_type_descriptions(items)`
- `GrantsGovParser.parse_detail(...)`

- [ ] **Step 5: Run parser tests for GREEN**

Run the same command as Step 3.

Expected: both tests pass.

### Task 2: Client and Runner Tests

**Files:**
- Modify: `tests/test_grants_gov.py`
- Modify: `src/grant_radar/grants_gov.py`

- [ ] **Step 1: Extend fake client**

Update `FakeGrantsGovClient` so it supports:

- `search(payload)`
- `fetch_opportunity(opportunity_id)`

Record both request types for assertions.

- [ ] **Step 2: Write failing runner detail test**

Add a test where Search2 returns one hit and `fetch_opportunity` returns a valid detail payload.

Expected behavior:

- `summary.opportunities_parsed == 1`
- `summary.opportunities_partial == 0`
- fake client recorded one detail request with the Search2 hit ID
- stored raw JSON contains detail fields, not only the search hit

- [ ] **Step 3: Write failing fallback test**

Add a test where Search2 returns one hit and `fetch_opportunity` raises `RuntimeError`.

Expected behavior:

- source run exits successfully
- `summary.opportunities_partial == 1`
- `summary.parse_errors == 0`
- `summary.errors == ()`
- the stored partial opportunity `parse_notes` mentions the detail failure
- stored raw JSON is the original search hit

- [ ] **Step 4: Run runner tests for RED**

Run:

```bash
PYTHONPATH=src python3 -m unittest tests.test_grants_gov -v
```

Expected: new runner tests fail because the runner does not call detail fetch.

- [ ] **Step 5: Implement client method and runner enrichment**

Add:

- `GRANTS_GOV_FETCH_OPPORTUNITY_URL`
- `GrantsGovClient.fetch_opportunity`
- per-hit detail fetch in `run_grants_gov_source`
- fallback to `parse_hit` when detail fetch or detail parse fails

- [ ] **Step 6: Run Grants.gov tests for GREEN**

Run:

```bash
PYTHONPATH=src python3 -m unittest tests.test_grants_gov -v
```

Expected: all Grants.gov tests pass.

### Task 3: Pipeline Verification

**Files:**
- Runtime only: `.grant-radar/test/...`

- [ ] **Step 1: Run full tests**

Run:

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v
```

Expected: all tests pass.

- [ ] **Step 2: Re-fetch Grants.gov test data**

Run:

```bash
PYTHONPATH=src python3 -m grant_radar.cli live-opportunities fetch --repo-root . --sources grants_gov --max-pages 1 --page-size 1
```

Expected: fetched opportunities include parsed detail-backed rows.

- [ ] **Step 3: Re-score and export dashboard**

Run:

```bash
PYTHONPATH=src python3 -m grant_radar.cli match-dossiers score --repo-root . --generated-at 2026-05-02T13:00:00Z
PYTHONPATH=src python3 -m grant_radar.cli dashboard export --repo-root . --sort-by total_score
```

Expected: dashboard regenerates from the latest scoring snapshot.

- [ ] **Step 4: Inspect score distribution**

Run a SQLite query to compare `scientific_fit_score` distribution before and after enrichment.

Expected: opportunities with profile-overlapping detail text have non-zero scientific fit; irrelevant opportunities may remain zero.
