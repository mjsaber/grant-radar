---
type: design_spec
title: NSF Awards Historical Connector
created: 2026-04-27
status: approved_for_review
source_ids: [grant-radar-design, nsf-awards-smoke]
tags: [grant-radar, nsf, awards, historical-awards, connector]
---

# NSF Awards Historical Connector Design

## Purpose

Build the NSF reverse-search connector for Grant Radar. The connector reads an existing stored `ResearchProfile`, queries the NSF Awards API for historically funded awards related to the profile's query families, preserves raw award payloads for audit, and writes normalized records into the existing `historical_awards` table.

This is a connector-only slice. It does not mine funding paths, score opportunities, fetch live opportunities, or render the dashboard.

## Scope

### In Scope

- NSF Awards API `GET /services/v1/awards.json`.
- Historical award search for a configurable recent date window, defaulting to 2021-01-01 through the current run date during the test phase.
- Query generation from `ResearchProfile.query_families` and `topic_terms`.
- Raw item-level JSON payload storage through the existing raw payload store and `raw_records` table.
- Normalized award rows in the existing `historical_awards` table.
- CLI entry point under `historical-awards fetch-nsf`.
- Test/prod isolation with production fetch disabled during the test phase.

### Out of Scope

- Funding path clustering.
- Scoring or dashboard changes.
- NSF live opportunity search; live monitoring is already covered by the live opportunity connectors.
- Scraping NSF award detail pages beyond preserving official award URLs.
- Automatic profile generation from `deer-wiki`.

## Data Source

NSF Awards API is the source for funded NSF award history.

- Endpoint: `https://api.nsf.gov/services/v1/awards.json`.
- Method: `GET`.
- Official award detail URL pattern: `https://www.nsf.gov/awardsearch/showAward?AWD_ID=<award_id>`.
- Default page size: 25, matching the observed API response size.
- Pagination: use the API `offset` query parameter and stop when a page returns fewer than the requested page size, returns no awards, or reaches `max_pages`.

Connectivity validation on 2026-04-27:

- Query: `keyword=nanomedicine`, `dateStart=01/01/2021`, `dateEnd=12/31/2026`, `offset=0`.
- Result: HTTP 200.
- Parsed response contained `response.award` with 25 items.
- Observed fields included `id`, `title`, `abstractText`, `agency`, `awardeeName`, `piFirstName`, `piLastName`, `pi`, `poName`, `poEmail`, `primaryProgram`, `program`, `dirAbbr`, `divAbbr`, `startDate`, `expDate`, `fundsObligatedAmt`, and `transType`.

## Inputs

The connector requires a stored `ResearchProfile`.

- It calls `require_research_profile(paths)` before any network request.
- If no profile exists, the run fails with `ProfileNotFoundError` and does not fetch NSF data.
- It must not crawl `deer-wiki`, read raw source folders, or call an LLM.

For each query family, the connector accepts a permissive shape but prefers:

- `name` or `id`: query-family identifier.
- `terms`, `keywords`, `search_terms`, or `include_terms`: positive search terms.
- `exclude_terms`: negative terms recorded in retrieval metadata and used for local post-filtering when practical.

If all query families are malformed or empty, the connector may fall back to `ResearchProfile.topic_terms` as one broad query named `topic_terms`.

## Query Behavior

For each query family:

1. Build an NSF keyword query using family terms.
2. Use `dateStart` and `dateEnd` to constrain the historical window.
3. Request fields needed for normalization and audit through `printFields` when supported.
4. Fetch pages until `max_pages`, an empty page, or a short page.
5. Locally skip records that clearly match profile negative filters or query-family `exclude_terms` in title/abstract.
6. Store every retained award as item-level deterministic JSON bytes.

Default requested fields:

- `id`
- `title`
- `abstractText`
- `agency`
- `awardeeName`
- `awardee`
- `piFirstName`
- `piLastName`
- `pi`
- `poName`
- `poEmail`
- `primaryProgram`
- `program`
- `dirAbbr`
- `divAbbr`
- `orgLongName`
- `orgLongName2`
- `startDate`
- `expDate`
- `date`
- `fundsObligatedAmt`
- `estimatedTotalAmt`
- `transType`

The retrieval query stored with every raw record includes:

- profile id
- wiki commit
- query family name/id
- dateStart
- dateEnd
- offset
- limit/page size
- original NSF request URL or parameter JSON
- exclude terms used for local filtering

## Storage Behavior

Raw storage:

- `source_system`: `nsf_awards`
- `source_record_id`: NSF award `id`
- `official_url`: `https://www.nsf.gov/awardsearch/showAward?AWD_ID=<id>`
- `fetched_at`: UTC timestamp for this fetch run
- `retrieval_query`: JSON metadata for the API request and profile context
- `raw_payload_path`: immutable JSON payload written under `.grant-radar/<env>/raw/`
- `content_sha256`: SHA-256 of the exact stored bytes
- `source_status`: `parsed`, `partial`, or `parse_error`

Normalized storage:

- Parsed rows are written to the existing `historical_awards` table.
- The connector uses `parsed_fields_hash` and `parser_version` for versioned parsing.
- Re-running the same NSF record with unchanged parsed fields is idempotent.
- If parsed fields change for the same NSF award id and parser version, the previous current row is superseded and the new parsed row becomes current.

Field mapping:

- `source_system`: `nsf_awards`
- `source_record_id`: `id`
- `official_url`: NSF award detail URL
- `title`: `title`
- `abstract`: `abstractText`
- `agency`: `NSF`
- `institute_or_division`: prefer `dirAbbr/divAbbr`, otherwise `orgLongName/orgLongName2`
- `program`: prefer `program`, otherwise joined `primaryProgram`
- `mechanism_or_award_type`: `transType`
- `opportunity_number`: null in v1 unless the API exposes a reliable solicitation number in returned fields
- `study_section`: null because NSF awards do not map cleanly to NIH study sections
- `program_officers_json`: `poName` plus `poEmail` when available
- `pi_names_json`: prefer `pi` list/string, otherwise `piFirstName + piLastName`
- `awardee`: `awardeeName` or `awardee`
- `start_date`: `startDate`
- `end_date`: `expDate`
- `fiscal_year`: derive from `date` year when available; otherwise null
- `amount`: prefer numeric `fundsObligatedAmt`, otherwise `estimatedTotalAmt`

## Components

### `NsfAwardsClient`

Small HTTP client around the NSF Awards API.

- Depends only on Python stdlib.
- Accepts endpoint, user agent, timeout, and optional request delay.
- Returns decoded JSON plus exact response bytes for diagnostic failure handling.
- Raises connector-specific errors for network, timeout, HTTP, and JSON parse failures.

### `NsfAwardsQueryBuilder`

Builds NSF request parameters from `ResearchProfile`.

- Produces deterministic query objects for testability.
- Records query family metadata.
- Skips malformed query families but falls back to profile topic terms if no family has terms.

### `NsfAwardsParser`

Maps NSF award JSON into normalized historical-award fields.

- Computes deterministic `parsed_fields_hash`.
- Assigns `parse_status`.
- Records missing non-critical fields in `parse_notes`.
- Treats missing award id, official URL, or title as parse errors.

### `HistoricalAwardRepository`

Reuse the existing repository.

- Inserts new current records.
- Preserves parser-version history.
- Supersedes previous current records when parsed content changes.
- Does not delete raw records.

### CLI

Add:

```bash
python -m grant_radar.cli historical-awards fetch-nsf --repo-root . --env test
```

Useful options:

- `--date-start 2021-01-01`
- `--date-end 2026-04-27`
- `--max-pages <n>`
- `--page-size <n>`
- `--dry-run`

`--dry-run` builds and reports planned queries without network calls or database writes.

Production guard:

- `--env prod` NSF historical fetches must fail with a clear message during the test phase.

## Error Handling

- Missing profile: fail before network calls with the existing profile import instruction.
- Unknown or invalid date format: fail before network calls.
- NSF HTTP or timeout failure: record the failed query in summary errors and do not create normalized rows for that failed request.
- Invalid JSON response after HTTP 200: store the page bytes as one diagnostic `parse_error` raw record with source id `page:<query_hash>:<offset>`, create no normalized rows for that page, and report the error.
- Malformed response shape: store diagnostic raw when response bytes are available and report the error.
- Per-award parse error: store raw record with `parse_error`, skip normalized award insert for that award, and continue processing other awards.
- Empty result set: not an error.

## Testing Criteria

- Query builder creates expected NSF parameters from representative profile query families.
- Query builder falls back to `topic_terms` when no query family contains usable terms.
- Missing profile prevents all network calls.
- Mock NSF response writes exact raw award bytes and matching SHA-256.
- Parsed NSF award creates one `historical_awards` row with correct source link and mapped fields.
- Re-running the same response is idempotent.
- Changed parsed fields supersede the previous current historical award row.
- Per-award parse errors store raw audit data but do not create normalized award rows.
- Invalid JSON stores one diagnostic `parse_error` raw record.
- CLI `--dry-run` performs no network or database writes.
- CLI `--env prod` rejects NSF historical fetch before profile or network access.

## Spec Self-Review

- No incomplete markers or unresolved scope markers remain.
- The spec keeps `deer-wiki/` out of runtime code and relies only on imported profiles.
- The connector reuses existing `historical_awards`, `raw_records`, and repository patterns rather than introducing duplicate award storage.
- NSF-specific fields that lack NIH analogs are mapped conservatively or left null.
- Scoring, funding path mining, and dashboard behavior are explicitly deferred.
