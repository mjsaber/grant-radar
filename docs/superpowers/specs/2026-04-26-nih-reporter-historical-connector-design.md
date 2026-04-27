---
type: design_spec
title: NIH RePORTER Historical Connector
created: 2026-04-26
updated: 2026-04-26
status: approved_for_review
source_ids: []
tags: [grant-radar, nih, reporter, historical-awards, connector]
---

# NIH RePORTER Historical Connector Design

## Purpose

Build the first reverse-search connector for Grant Radar. The connector reads an existing `ResearchProfile`, queries NIH RePORTER for similar funded projects from the recent historical window, preserves raw project payloads for audit, and writes normalized award records into SQLite.

This is a connector-only slice. It does not mine funding paths, score opportunities, fetch live opportunities, or render the dashboard.

## Scope

The first implementation covers:

- NIH RePORTER API v2 `POST /projects/search`.
- Historical award search for the last five fiscal years, defaulting to FY 2022-2026 for the current project date.
- Query generation from `ResearchProfile.query_families`.
- Raw project payload storage through the existing raw payload store and `raw_records` table.
- Normalized award rows in the existing `historical_awards` table.
- CLI entry point to run the connector explicitly.

Out of scope:

- NSF Award Search.
- Grants.gov, NIH Guide, live opportunity monitoring, or dashboard UI.
- LLM matching, clustering, embeddings, or scoring.
- Automatic profile generation from `deer-wiki`.

## Data Source

NIH RePORTER API is the source for funded NIH project history.

- Endpoint: `https://api.reporter.nih.gov/v2/projects/search`.
- Method: `POST`.
- Official documentation root: `https://api.reporter.nih.gov/`.
- Rate policy used by this project: at most one request per second.
- Page size: at most 500 records per request.

Connectivity validation on 2026-04-26:

- Query: `nanocapsule`, FY 2022-2026.
- Result: HTTP 200.
- Parsed response reported 49 total matches and returned project fields including `appl_id`, `project_num`, `project_title`, `abstract_text`, `fiscal_year`, `agency_ic_admin`, `activity_code`, `funding_mechanism`, `opportunity_number`, `principal_investigators`, `program_officers`, and `project_detail_url`.

## Inputs

The connector requires a stored `ResearchProfile`.

- It calls `require_research_profile(paths)` before any fetch.
- If no profile exists, the run fails with `ProfileNotFoundError`.
- It must not crawl `deer-wiki`, read raw source folders, or call an LLM.

Each query family is converted into a NIH text search. The connector accepts a permissive query-family shape because profile generation is external, but it should prefer these keys when present:

- `name` or `id`: human-readable query family identifier.
- `terms`, `keywords`, or `search_terms`: search terms.
- `include_terms`: optional additional positive terms.
- `exclude_terms`: optional negative terms, recorded in the query metadata even if NIH RePORTER does not enforce all exclusions directly.

If a query family has no usable terms, it is skipped and reported in run output.

## Query Behavior

For each query family:

1. Build an `advanced_text_search` query against `projecttitle,terms,abstracttext`.
2. Restrict `fiscal_years` to the configured five-year window.
3. Request only fields needed for normalization and audit.
4. Fetch pages until all results are retrieved or the configured `max_pages` limit is reached.
5. Sleep at least one second between network requests.

Default include fields:

- `ApplId`
- `ProjectNum`
- `CoreProjectNum`
- `ProjectTitle`
- `AbstractText`
- `FiscalYear`
- `AgencyIcAdmin`
- `AgencyIcFundings`
- `ActivityCode`
- `FundingMechanism`
- `OpportunityNumber`
- `ProjectDetailUrl`
- `PrincipalInvestigators`
- `ProgramOfficers`
- `StudySectionName`

The retrieval query stored with every raw record includes:

- profile id
- wiki commit
- query family name/id
- fiscal years
- offset
- limit
- NIH request payload

## Storage Behavior

The connector preserves one raw record per returned NIH project per fetch run. The stored raw payload is the individual NIH project object extracted from the API response and serialized as deterministic JSON bytes. Whole-page response bytes are used only for diagnostic `parse_error` records when the response cannot be parsed into project objects.

Raw storage:

- `source_system`: `nih_reporter`
- `source_record_id`: `appl_id` when present, otherwise `project_num`
- `official_url`: `project_detail_url` when present, otherwise a stable NIH RePORTER project-search URL derived from the project number
- `fetched_at`: UTC timestamp for this fetch run
- `retrieval_query`: JSON metadata for the API request and profile context
- `raw_payload_path`: immutable JSON payload written under `.grant-radar/raw/`
- `content_sha256`: SHA-256 of the exact stored bytes
- `source_status`: `parsed`, `partial`, or `parse_error`

Normalized storage:

- Parsed rows are written to `historical_awards`.
- The connector uses `parsed_fields_hash` and `parser_version` for versioned parsing.
- If the same NIH source record is parsed with unchanged fields and parser version, the run is idempotent.
- If a current row exists for the same source record and new parsed fields differ, the old row is marked non-current and superseded before inserting the new current row.

Field mapping:

- `title`: `project_title`
- `abstract`: `abstract_text`
- `agency`: `NIH`
- `institute_or_division`: `agency_ic_admin.name`, `agency_ic_admin.abbreviation`, or best available IC value
- `program`: null for v1 unless NIH provides a reliable program field
- `mechanism_or_award_type`: `activity_code` preferred, with `funding_mechanism` retained when activity code is absent
- `opportunity_number`: `opportunity_number`
- `study_section`: `study_section_name`
- `program_officers_json`: names/emails from `program_officers`
- `pi_names_json`: names from `principal_investigators`
- `awardee`: null in v1 because organization fields are not part of the default requested field set
- `fiscal_year`: `fiscal_year`
- `amount`: null in v1 because award amount fields are not part of the default requested field set

## Components

### `NihReporterClient`

Small HTTP client around NIH RePORTER.

- Depends only on Python stdlib.
- Accepts endpoint, user agent, timeout, page size, and request delay.
- Returns decoded JSON plus exact page response bytes for diagnostic failure handling.
- Raises a connector-specific error for network, timeout, HTTP, and JSON parse failures.

### `NihReporterQueryBuilder`

Builds NIH request payloads from `ResearchProfile.query_families`.

- Keeps query family metadata explicit.
- Produces deterministic request JSON for testability.
- Skips malformed query families rather than guessing aggressively.

### `NihReporterAwardParser`

Maps NIH project JSON into normalized historical-award fields.

- Computes deterministic `parsed_fields_hash`.
- Assigns `parse_status`.
- Records missing non-critical fields in `parse_notes`.
- Treats missing `project_title` or source id as parse errors.

### `HistoricalAwardRepository`

Persists normalized historical awards.

- Inserts new current records.
- Preserves parser-version history.
- Supersedes previous current records when parsed content changes.
- Does not delete raw records.

### CLI

Add a command such as:

```bash
python -m grant_radar.cli historical-awards fetch-nih --repo-root .
```

Useful options:

- `--fiscal-years 2022,2023,2024,2025,2026`
- `--max-pages <n>`
- `--page-size <n>`
- `--dry-run`

`--dry-run` builds and reports planned queries without network calls or database writes.

## Error Handling

- Missing profile: fail before network calls with the existing profile-builder/import instruction.
- NIH HTTP or timeout failure: fail the run, record no partial normalized rows for the failed request, and print the failed query family.
- Invalid JSON response after HTTP 200: store the page bytes as one diagnostic `parse_error` raw record with source id `page:<query_hash>:<offset>`, create no normalized rows for that page, and fail the run.
- Per-project parse error: store raw record with `parse_error`, skip normalized award insert for that project, and continue processing other projects.
- Malformed query family: skip it and include it in the run summary.
- Empty result set: not an error; report zero awards for that query family.

## Testing Criteria

- Query builder creates the expected NIH payload from representative profile query families.
- Missing profile prevents all network calls.
- Mock NIH response writes exact raw project bytes and matching SHA-256.
- Parsed NIH project creates one `historical_awards` row with correct source link and mapped fields.
- Re-running the same response is idempotent.
- Changed parsed fields supersede the previous current historical award row.
- Per-project parse errors store raw audit data but do not create normalized award rows.
- API failure does not create partial normalized rows for the failed request.
- CLI `--dry-run` performs no network or database writes.

## Acceptance Criteria

- A user with an imported `ResearchProfile` can run one command to fetch NIH historical awards.
- Every fetched NIH project has an auditable raw payload and official/source link.
- Normalized historical awards are queryable from SQLite.
- Re-running the same connector does not duplicate current awards.
- The implementation stays isolated from live-opportunity monitoring, scoring, and dashboard code.
