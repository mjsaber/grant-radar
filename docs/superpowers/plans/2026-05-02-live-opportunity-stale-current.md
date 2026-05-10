# Live Opportunity Stale Current Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Mark previously current live opportunities stale when a later fetch of the same discovery query no longer observes them.

**Architecture:** Add a repository-level stale marker keyed by source and retrieval scope, then call it from the Grants.gov source runner after all query pages have been processed. Keep stale handling independent from scoring and dashboard code.

**Tech Stack:** Python, SQLite, existing repository pattern, `unittest`.

---

### Task 1: Repository Stale Marker

**Files:**
- Modify: `tests/test_live_opportunities.py`
- Modify: `src/grant_radar/repositories.py`

- [ ] **Step 1: Write failing repository test**

Add a test that creates two current Grants.gov opportunities:

- one with raw `retrieval_query` containing `{"keyword":"nanomedicine","oppStatuses":"forecasted|posted"}`,
- one with raw `retrieval_query` containing `{"keyword":"muscle regeneration","oppStatuses":"forecasted|posted"}`.

Call:

```python
repository.mark_unobserved_current_stale_by_retrieval_scope(
    "grants_gov",
    {"keyword": "nanomedicine", "oppStatuses": "forecasted|posted"},
    {"same-scope-new"},
)
```

Expected:

- same-scope old record is no longer current,
- other-scope old record remains current,
- returned stale count is `1`.

- [ ] **Step 2: Verify RED**

Run:

```bash
PYTHONPATH=src python3 -m unittest tests.test_live_opportunities.LiveOpportunityStorageTests.test_live_opportunity_repository_marks_unobserved_query_scope_stale -v
```

Expected: fails because the repository method does not exist.

- [ ] **Step 3: Implement repository method**

Add `LiveOpportunityRepository.mark_unobserved_current_stale_by_retrieval_scope`.

The method:

- returns `0` for an empty retrieval scope,
- selects current rows for the source,
- parses each linked raw record's `retrieval_query`,
- skips rows with invalid JSON,
- skips rows whose source record ID was observed,
- marks matching unobserved rows `is_current=0` and sets `superseded_at=current_timestamp`.

- [ ] **Step 4: Verify GREEN**

Run the same command as Step 2.

Expected: test passes.

### Task 2: Grants.gov Runner Integration

**Files:**
- Modify: `tests/test_grants_gov.py`
- Modify: `src/grant_radar/grants_gov.py`

- [ ] **Step 1: Write failing runner test**

Add a test that:

1. Runs Grants.gov source once with a fake response returning old ID `111111`.
2. Runs Grants.gov source again with the same profile/query but fake response returning ID `354058`.
3. Asserts old ID `111111` is no longer current and `354058` is current.

- [ ] **Step 2: Verify RED**

Run:

```bash
PYTHONPATH=src python3 -m unittest tests.test_grants_gov.GrantsGovTests.test_source_runner_marks_unobserved_same_query_records_stale -v
```

Expected: fails because the runner does not mark same-query unobserved records stale.

- [ ] **Step 3: Implement Grants.gov retrieval scope**

Add `grants_gov_retrieval_scope(payload)` returning only:

- `keyword`
- `oppStatuses`

Do not include `rows` or `startRecordNum`.

- [ ] **Step 4: Track observed IDs and mark stale**

In `run_grants_gov_source`:

- collect observed `source_record_id` values across the whole source run,
- collect unique retrieval scopes for planned queries,
- after all query pages complete, call the repository stale marker for each unique scope.

- [ ] **Step 5: Verify GREEN**

Run:

```bash
PYTHONPATH=src python3 -m unittest tests.test_grants_gov tests.test_live_opportunities -v
```

Expected: all related tests pass.

### Task 3: Runtime Verification

**Files:**
- Runtime only: `.grant-radar/test/...`

- [ ] **Step 1: Run full test suite**

Run:

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v
```

Expected: all tests pass.

- [ ] **Step 2: Re-run Grants.gov test fetch**

Run:

```bash
PYTHONPATH=src python3 -m grant_radar.cli live-opportunities fetch --repo-root . --sources grants_gov --max-pages 1 --page-size 1
```

Expected: old same-query current records are stale after the fetch.

- [ ] **Step 3: Re-score and export dashboard**

Run:

```bash
PYTHONPATH=src python3 -m grant_radar.cli match-dossiers score --repo-root . --generated-at 2026-05-02T14:00:00Z
PYTHONPATH=src python3 -m grant_radar.cli dashboard export --repo-root . --sort-by total_score
```

Expected: dashboard reads the latest scoring snapshot and no longer includes stale same-query opportunities.
