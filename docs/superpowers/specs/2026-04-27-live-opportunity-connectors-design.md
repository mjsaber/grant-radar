---
type: design_spec
title: Live Opportunity Connectors Design
created: 2026-04-27
status: approved_for_review
source_ids: [grant-radar-design, live-source-smoke]
tags: [grant-radar, live-opportunities, grants-gov, nih-guide, nsf-rss, dedupe]
---

# Live Opportunity Connectors Design

## Purpose

Build the live opportunity ingestion layer for Grant Radar. This layer discovers currently posted or forecasted grant opportunities, preserves source-level audit records, and normalizes parsed rows into `live_opportunities` for later scoring and dashboard work.

This spec intentionally does not implement scoring, dossier generation, or the web dashboard. It creates the auditable live opportunity pool those later steps depend on.

## Scope

### In Scope

- Fetch live opportunities into the `test` runtime database.
- Preserve raw source payloads and source URLs for manual audit.
- Parse Grants.gov Search2, NIH Guide RSS, NSF Funding RSS, and NSF Upcoming Due Dates RSS.
- Require an existing imported `ResearchProfile` before live fetches.
- Use profile query families and topic terms for Grants.gov keyword searches.
- Use local profile-term filtering for RSS feeds.
- Keep production fetch disabled during the test phase.
- Implement source-level versioning and cross-source canonical grouping.

### Out of Scope

- Historical live-opportunity backfill before the first Grant Radar run.
- Scoring, ranking, Apply/Watch/Ignore assignment, or dashboard rendering.
- LLM-based eligibility interpretation.
- Scraping non-feed web pages beyond storing official opportunity links.
- Paid data sources such as Pivot or GrantForward.

## Source Behavior

### Grants.gov Search2

Purpose: keyword-based forward search for posted and forecasted federal opportunities.

Input strategy:

- Build one query per profile query family.
- Use family terms and high-value topic terms as keyword searches.
- Restrict status to posted and forecasted opportunities where the API supports it.
- Keep NIH, NSF, and SBIR/STTR opportunities if returned.

Identity strategy:

- Primary `source_record_id`: Grants.gov `id`.
- Also store opportunity `number` as parsed metadata.
- Official URL should point to Grants.gov opportunity details when reconstructable, otherwise the API-provided link if present.

Observed validation:

- `https://api.grants.gov/v1/api/search2` returned HTTP 200 for a `nanomedicine` query and produced a parseable opportunity hit.

### NIH Guide RSS

Purpose: monitor current NIH funding opportunities, reissues, and notices from NIH Guide.

Input strategy:

- Fetch the RSS feed.
- Parse all items in the feed.
- Keep records whose title, summary, link, opportunity number, or notice number matches profile terms or known NIH/SBIR/STTR terms.

Identity strategy:

- Prefer normalized notice or opportunity number extracted from the URL/title, such as `PAR-26-*`, `RFA-CA-26-*`, `PA-26-*`, or `NOT-AG-26-*`.
- If no stable number is extractable, use a canonical URL hash.

RSS retention caveat:

- RSS is a rolling feed, not a durable historical API. A live smoke test on 2026-04-27 returned 13 NIH Guide funding-opportunity items spanning 2026-04-20 to 2026-04-24, about 4 days.
- Therefore NIH Guide RSS is suitable for continuous monitoring after Grant Radar starts, but not for reliable backfill of older opportunities.
- Missing older NIH opportunities should be recovered later through Grants.gov searches, manual seed URLs, or a separate NIH Guide search/backfill connector if needed.

Observed validation:

- `https://grants.nih.gov/grants/guide/newsfeed/fundingopps.xml` returned HTTP 200 and parseable RSS items.

### NSF Funding RSS

Purpose: monitor newly listed NSF funding opportunities.

Input strategy:

- Fetch the official NSF Funding RSS URL linked from the NSF RSS page.
- Parse all items.
- Keep records whose title, summary, link, solicitation number, or program number matches profile terms or NSF/SBIR/STTR startup terms.

Identity strategy:

- Prefer solicitation or program number, such as `NSF 24-608` or `PD 26-366Y`.
- If no stable number is extractable, use a canonical URL path hash.

RSS retention caveat:

- NSF RSS has a larger but still bounded rolling window. Live smoke tests on 2026-04-27 observed 15-20 funding items, with one observed feed variant spanning roughly 90 days.
- This is sufficient for continuous monitoring but should not be treated as an exhaustive archive.

Observed validation:

- The NSF RSS index documents Funding RSS and Upcoming Due Dates RSS links.
- Official NSF funding RSS returned HTTP 200 and parseable items.

### NSF Upcoming Due Dates RSS

Purpose: detect upcoming deadlines for NSF opportunities that may already exist as opportunity records.

Input strategy:

- Fetch the official NSF Upcoming Due Dates RSS URL linked from the NSF RSS page.
- Parse due-date items.
- Store items as live opportunities if they contain enough opportunity identity and link information.
- Later scoring can use these records or aliases to improve deadline-effort scoring.

Identity strategy:

- Prefer solicitation/program number.
- Otherwise use canonical URL path hash.

Observed validation:

- `https://www.nsf.gov/rss/rss_www_funding_upcoming.xml` returned HTTP 200 and parseable items.

## Data Model Changes

### `LiveOpportunity`

Add a dataclass matching the existing `live_opportunities` table:

- `raw_record_id`
- `source_system`
- `source_record_id`
- `official_url`
- `title`
- `synopsis`
- `agency`
- `mechanism`
- `applicant_types_json`
- `eligibility_text`
- `posted_date`
- `close_date`
- `status`
- `parsed_fields_hash`
- `parser_version`
- `parse_status`
- `parse_notes`

### `OpportunityGroup`

Add a canonical grouping layer for cross-source deduplication:

- `group_id`
- `canonical_key`
- `canonical_opportunity_number`
- `agency`
- `title`
- `status`
- `created_at`
- `updated_at`

A group represents one dashboard-level opportunity. It does not replace source records.

### `OpportunityAlias`

Add a mapping table from source records to canonical groups:

- `group_id`
- `live_opportunity_id`
- `source_system`
- `source_record_id`
- `match_basis`
- `confidence`
- `created_at`

Aliases preserve the fact that one opportunity can appear in multiple sources, such as Grants.gov and NIH Guide.

## Deduplication

### Layer 1: Source-Level Versioning

Each source record is unique by `source_system + source_record_id + parsed_fields_hash + parser_version`.

Rules:

- If the same source emits the same `source_record_id` and the parsed hash is unchanged, keep the existing row current.
- If the parsed hash changes, mark the old row `is_current = 0` and insert a new current row.
- Never overwrite raw payload files.
- Never delete duplicate-looking source records during ingestion.

### Layer 2: Cross-Source Canonical Grouping

Use canonical groups to merge records for dashboard display while preserving all source rows.

Canonical key priority:

1. Normalized opportunity or notice number: `RFA-*`, `PAR-*`, `PA-*`, `NOT-*`, `NSF ##-###`, `PD ##-*`.
2. Grants.gov opportunity number.
3. Canonical official URL.
4. Conservative fallback: agency + normalized title + close date.

Fuzzy matching constraints:

- Fuzzy title matching may suggest a group only when no stable opportunity number exists.
- Fuzzy matching must not merge records with conflicting stable opportunity numbers.
- Low-confidence matches should be stored with a lower alias confidence or left ungrouped for later review.

Dashboard implication:

- Later dashboard cards should render one card per `opportunity_group`.
- Each card must show all underlying official source links and raw payload links for manual audit.

## Raw Audit Requirements

For every fetched source item, store:

- Original bytes or deterministic item-level JSON bytes.
- `source_system`.
- `source_record_id`.
- `official_url`.
- `fetched_at`.
- `retrieval_query`.
- `raw_payload_path`.
- `content_sha256`.
- `parsed_fields_hash`.
- `parser_version`.
- `source_status`.

RSS feeds may be fetched as one XML document, but each retained item should also have deterministic item-level JSON bytes so individual records can be audited and deduplicated consistently.

## CLI

Add:

```bash
grant-radar live-opportunities fetch \
  --repo-root . \
  --env test \
  --sources grants_gov,nih_guide,nsf_funding,nsf_due_dates \
  --dry-run
```

Options:

- `--env test|prod`, default `test`.
- `--sources`, comma-separated, default all live sources.
- `--max-pages`, for paginated APIs such as Grants.gov.
- `--page-size`, for paginated APIs.
- `--dry-run`, plans queries and parses fetched responses if provided by tests, but writes no raw records, opportunities, or groups.

Production guard:

- `--env prod` live fetches must fail with a clear message during the test phase.

## Error Handling

- Missing profile: fail before network calls with the existing profile import guidance.
- Network failure for one source: record fetch summary error and continue other selected sources unless all fail.
- Invalid feed or JSON: store diagnostic raw record when possible and mark source status `parse_error`.
- Missing optional fields: store opportunity as `partial` with parse notes.
- Missing title or official URL: do not insert a live opportunity; store diagnostic raw record if possible.
- Unknown source name: fail fast before network calls.

## Testing Strategy

Unit tests should cover:

- Grants.gov query construction from a profile.
- Grants.gov parser mapping API hits to `LiveOpportunity`.
- NIH Guide RSS parser extracting stable notice/opportunity IDs.
- NSF RSS parser extracting stable program/solicitation IDs.
- Source-level idempotency and version superseding.
- Canonical group creation by opportunity number.
- Alias creation for duplicate Grants.gov + NIH Guide records.
- Conservative handling of fuzzy title fallback.
- Dry-run makes no database or raw-file writes.
- Missing profile prevents network calls.
- Prod fetch guard rejects live fetching.

Integration smoke tests should stay manual or explicitly marked because live source contents change.

## Implementation Sequence

1. Add `LiveOpportunity`, grouping schema, and repositories.
2. Add shared live opportunity normalization utilities.
3. Implement Grants.gov connector.
4. Implement RSS connector base and NIH/NSF parsers.
5. Implement cross-source grouping.
6. Add CLI command and test/prod guard.
7. Verify with unit tests and one dry-run using the generated deer profile.

## Spec Self-Review

- No placeholders or TBD markers remain.
- The spec keeps `deer-wiki/` out of runtime code and relies only on imported profiles.
- RSS is explicitly treated as rolling current monitoring, not historical backfill.
- Deduplication preserves source truth and adds grouping instead of deleting source records.
- Scoring and dashboard work are explicitly deferred.
