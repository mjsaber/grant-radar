# Grants.gov Detail Enrichment Design

## Goal

Improve live opportunity quality by enriching Grants.gov Search2 hits with the official `fetchOpportunity` detail response before scoring.

This fixes the observed issue where all current Grants.gov opportunities in the test database have empty `synopsis` and `eligibility_text`, causing `scientific_fit_score` to be mostly zero even when the official Grants.gov detail page contains useful text.

## Evidence

- Current test DB records from `grants_gov` contain title, agency, opportunity number, and status, but `synopsis_len=0`.
- The official Grants.gov API guide says `search2` and `fetchOpportunity` do not require authentication.
- The official `fetchOpportunity` API page documents request body `{ "opportunityId": 289999 }` at `https://api.grants.gov/v1/api/fetchOpportunity`.
- Manual live checks on May 2, 2026 returned detail payloads for real opportunity IDs:
  - `361519` returned `forecast.forecastDesc` and `forecast.applicantTypes`.
  - `347326` returned `synopsis.synopsisDesc` and `synopsis.applicantTypes`.
  - `360666` returned `forecast.forecastDesc`, `forecast.applicantEligibilityDesc`, and applicant types.

## Scope

In scope:

- Add Grants.gov detail fetch support after Search2 returns hits.
- Store the detail JSON as the raw payload when detail fetch succeeds.
- Parse detail payloads into `LiveOpportunity` fields:
  - `title`
  - `agency`
  - `mechanism`
  - `synopsis`
  - `eligibility_text`
  - `applicant_types_json`
  - `posted_date`
  - `close_date`
  - `status`
- Fall back to existing search-hit partial parsing if detail fetch fails or returns invalid data.
- Keep production fetch disabled exactly as it is today.
- Keep test/prod DB separation unchanged.

Out of scope:

- Changing score weights.
- Adding LLM scoring.
- Adding workflow orchestration.
- Fetching or parsing PDF attachments.
- Changing dashboard layout.

## Design

### Client

Extend `GrantsGovClient` with:

- `search(payload)`: existing Search2 POST.
- `fetch_opportunity(opportunity_id)`: new POST to `https://api.grants.gov/v1/api/fetchOpportunity`.

The method accepts the Search2 hit `id` and sends `{ "opportunityId": int(id) }` when possible. If the ID is not numeric, the runner does not call detail fetch and uses the existing partial parser.

### Parser

Keep the existing `parse_hit` path as fallback.

Add `parse_detail(detail, raw_record_id, fallback_hit=None)`.

The parser reads from the top-level detail payload and either `synopsis` or `forecast` section:

- `source_record_id`: `data.id`
- `title`: `data.opportunityTitle`, fallback to hit `title`
- `mechanism`: `data.opportunityNumber`, fallback to hit `number`
- `agency`: normalized from section agency fields, top-level agency details, or fallback hit agency fields
- `synopsis`: `synopsis.synopsisDesc` or `forecast.forecastDesc`, with simple HTML tag stripping
- `eligibility_text`: `synopsis.applicantEligibilityDesc`, `forecast.applicantEligibilityDesc`, or equivalent eligibility fields
- `applicant_types_json`: applicant type descriptions from the active section
- `posted_date`: section posting date or hit open date
- `close_date`: response date / close date where available
- `status`: hit `oppStatus` if available, otherwise `docType`
- `parse_status`: `parsed` when either synopsis or eligibility/applicant types exist, otherwise `partial`

### Runner

For each Search2 hit:

1. Extract `source_record_id`.
2. Try `client.fetch_opportunity(source_record_id)`.
3. If detail succeeds, store detail JSON in raw storage, parse detail, and upsert the parsed opportunity.
4. If detail fails or parsing fails, store the original hit JSON and parse hit using the existing partial behavior.
5. Count detail failures as partial opportunities, record the detail failure in `LiveOpportunity.parse_notes`, and do not set `summary.errors` when fallback parsing succeeds.

This preserves auditability because each parsed opportunity points to the exact raw JSON used to compute `parsed_fields_hash`.

## Error Handling

- Search failures keep current behavior: the source run fails because no page response exists.
- Detail failures are per-hit recoverable failures and should not cause a non-zero CLI exit when fallback parsing succeeds.
- Invalid detail payloads fall back to search-hit partial parsing.
- Non-numeric Grants.gov IDs skip detail fetch.
- Raw payload paths continue using content-addressed storage.

## Testing

Add tests for:

- `GrantsGovClient.fetch_opportunity` request shape through the fake client boundary.
- `GrantsGovParser.parse_detail` mapping a synopsis detail payload into a fully parsed `LiveOpportunity`.
- `GrantsGovParser.parse_detail` mapping a forecast detail payload.
- `run_grants_gov_source` storing detail raw payload and producing `opportunities_parsed=1`.
- `run_grants_gov_source` falling back to partial search-hit parsing when detail fetch raises.

## Expected Impact

After re-fetching Grants.gov in the test DB and rerunning scoring:

- `live_opportunities.synopsis` should be populated for detail-backed records.
- Some opportunities should get non-zero `scientific_fit_score` when official detail text overlaps the profile.
- Dashboard explanations should become more defensible because scoring has enough source text to evaluate scientific fit.
