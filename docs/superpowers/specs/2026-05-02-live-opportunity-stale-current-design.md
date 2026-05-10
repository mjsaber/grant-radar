# Live Opportunity Stale Current Design

## Goal

Prevent stale live opportunities from remaining eligible for scoring when a later fetch of the same discovery query no longer observes them.

This fixes the observed test database issue where an old Grants.gov partial result from April 27, 2026 remained `is_current=1` after a later detail-enriched Grants.gov fetch on May 2, 2026 returned a different result for the same query family.

## Problem

`LiveOpportunityRepository.upsert` currently versions records only by `source_system + source_record_id`. This is correct for source drift of the same opportunity, but it does not handle result-set drift:

- Query A previously returned opportunity `360223`.
- A later fetch of Query A returned opportunity `362061` instead.
- Because `360223` and `362061` have different `source_record_id` values, both remained `is_current=1`.
- Scoring and dashboard export read all current opportunities, so the stale partial record stayed in the dashboard.

## Scope

In scope:

- Mark current live opportunities stale when they match the same source and retrieval scope but are not observed in the latest successful source fetch.
- Apply the behavior to Grants.gov Search2 query scopes.
- Preserve records from other query scopes.
- Preserve records observed by any query in the same source run, even if they were not observed by every individual query.

Out of scope:

- Adding a new observation table.
- Changing opportunity grouping.
- Changing scoring thresholds.
- Changing dashboard rendering.
- Applying stale handling to RSS sources, because RSS feed retention has different semantics.

## Design

Add repository support:

- `LiveOpportunityRepository.mark_unobserved_current_stale_by_retrieval_scope(source_system, retrieval_scope, observed_source_record_ids)`.
- The method joins `live_opportunities` to `raw_records`.
- It parses `raw_records.retrieval_query` JSON.
- It marks a current row stale only when:
  - source matches,
  - retrieval query contains all key/value pairs in `retrieval_scope`,
  - `source_record_id` was not observed in the current source run.

For Grants.gov:

- Retrieval scope is `keyword + oppStatuses`.
- Pagination keys such as `rows` and `startRecordNum` are excluded so stale handling still works if page size changes.
- The runner collects all observed source record IDs across the entire source run.
- After all planned queries finish, it marks unobserved current rows stale for each unique retrieval scope.

## Error Handling

- If a source fetch fails before producing a response, stale marking does not run for that failed source call.
- If a detail fetch fails but fallback search-hit parsing succeeds, the record counts as observed.
- Invalid or non-JSON historical `retrieval_query` values are ignored and not marked stale.

## Testing

Add tests for:

- Repository stale marking affects only current rows whose raw retrieval query matches the scope.
- Repository stale marking preserves current rows from different scopes.
- Grants.gov source runner marks old same-scope current rows stale after a later fetch observes different IDs.

## Expected Impact

After rerunning Grants.gov fetch, scoring, and dashboard export in the test environment:

- The old April 27 partial Grants.gov result should no longer be current.
- The current Grants.gov count should drop from 9 to 8 for the current test data.
- Dashboard dossier count should drop from 18 to 16 because academic/startup tracks are generated per current opportunity.
