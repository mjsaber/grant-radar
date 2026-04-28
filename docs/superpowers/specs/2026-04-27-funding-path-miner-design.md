---
type: design_spec
title: Funding Path Miner Design
created: 2026-04-27
status: approved_for_review
source_ids: [grant-radar-design, nih-reporter-connector, nsf-awards-connector]
tags: [grant-radar, funding-paths, historical-awards, deterministic-miner, evidence-graph]
---

# Funding Path Miner Design

## Purpose

Build the deterministic Funding Path Miner for Grant Radar. This component converts normalized historical NIH RePORTER and NSF Awards records into evidence-backed `funding_paths` that represent successful routes similar science has used to get funded.

This slice intentionally does not score live opportunities or render the dashboard. It creates the precedent layer that the scoring engine will later use for `historical_precedent_score` and dashboard evidence links.

## Scope

### In Scope

- Mine funding paths from current `historical_awards` rows in the selected runtime database.
- Use deterministic grouping, not LLM or embeddings.
- Group by stable funder route dimensions:
  - query family inferred from each award raw record's `retrieval_query`.
  - agency.
  - institute or division.
  - program.
  - mechanism or award type.
- Preserve evidence fields:
  - supporting award IDs.
  - opportunity numbers.
  - study sections.
  - program officers.
  - extracted keywords.
  - official award links through award IDs.
- Store mined rows in existing `funding_paths` table.
- Make repeated mining idempotent by deterministic `path_id`.
- Provide a CLI command in `test` env first.
- Keep production mining disabled during test phase.

### Out of Scope

- Semantic clustering or LLM-based route inference.
- Re-querying NIH RePORTER or NSF Awards.
- Scoring live opportunities.
- Creating match dossiers.
- Dashboard rendering.
- User feedback learning.

## Inputs

The miner reads from the local database only:

- `historical_awards` current rows where `is_current = 1`.
- Each award's linked `raw_records.retrieval_query` to recover the query family that produced the award.

The connector layer already preserves source URLs and raw payload paths. The miner should not read raw payload files.

## Output

The miner writes `funding_paths` rows:

- `path_id`: deterministic SHA-256-derived ID from grouping dimensions.
- `query_family`: retrieved from raw record `retrieval_query.query_family_name`.
- `agency`: NIH or NSF when available.
- `institute_or_division`: NIH IC or NSF division/directorate where parsed.
- `program`: NSF primary program or null for NIH until richer program parsing exists.
- `mechanism`: NIH activity/funding mechanism or NSF award type.
- `opportunity_numbers_json`: sorted unique opportunity numbers.
- `study_sections_json`: sorted unique NIH study sections.
- `program_officers_json`: sorted unique program officers.
- `keywords_json`: deterministic extracted terms from award titles and abstracts.
- `supporting_award_ids_json`: sorted unique source award IDs.
- `precedent_strength_score`: deterministic score from award count and evidence richness.
- `path_miner_version`: fixed version string for reproducibility.
- `generated_at`: UTC timestamp of mining run.

## Grouping Rules

A funding path is grouped by this key:

```text
query_family | agency | institute_or_division | program | mechanism
```

Normalization:

- Empty dimensions become `unknown` for key stability but remain null in stored fields where the source data is genuinely missing.
- Whitespace is collapsed.
- Agency and mechanism are uppercased only for key construction; stored display values preserve parsed source values.
- The same NIH/NSF award can support more than one query-family path if it was discovered by multiple query families in separate raw records. In the current schema, an award row references one raw record, so MVP uses that raw record's query family.

Rationale:

- This reflects the user's reverse-search methodology: identify which agency/program/mechanism routes have already funded similar work.
- Deterministic grouping makes results easy to audit and test.
- Semantic refinement can be layered later without changing raw awards.

## Keyword Extraction

MVP keyword extraction is deterministic and conservative:

- Source text: award title plus abstract.
- Lowercase, ASCII-preserving tokenization.
- Remove common stopwords and generic grant words.
- Keep tokens with at least 4 characters.
- Prefer terms that appear across multiple supporting awards in the same path.
- Include up to 20 sorted keywords per path.

The keyword list is not an eligibility or scoring authority. It is evidence metadata for later matching and dashboard explanations.

## Precedent Strength Score

`precedent_strength_score` is a deterministic 0-100 score.

Initial formula:

- Award count component: up to 55 points.
  - 1 award: 25.
  - 2 awards: 40.
  - 3 or more awards: 55.
- Evidence richness component: up to 30 points.
  - program present: 8.
  - mechanism present: 8.
  - program officers present: 7.
  - opportunity number or study section present: 7.
- Recency component: up to 15 points.
  - latest award fiscal year or start year within 1 year of current run year: 15.
  - within 3 years: 10.
  - within 5 years: 5.
  - older or unknown: 0.

The score is capped at 100 and rounded to two decimals. This is not the final dashboard score; it is the path-level precedent signal consumed later by scoring.

## CLI

Add:

```bash
grant-radar funding-paths mine \
  --repo-root . \
  --env test
```

Options:

- `--env test|prod`, default `test`.
- `--min-awards`, default `1`, used to suppress low-support paths if needed.
- `--generated-at`, optional UTC timestamp for deterministic tests.

Production guard:

- `--env prod` fails during test phase with a clear message before reading or writing data.

Output summary:

```text
Funding paths mine: awards=<n> paths=<n> written=<n> skipped=<n>
```

## Idempotency and Versioning

- `path_id` is deterministic from normalized grouping dimensions and `path_miner_version`.
- Re-running the miner for the same source awards and version upserts the same rows.
- If source awards change, existing path rows are updated with the latest evidence arrays and score.
- If path mining logic changes, bump `path_miner_version`. This allows old paths to be regenerated or compared if needed.

## Error Handling

- Missing research profile is not fatal for mining because paths are derived from already-ingested historical awards. However, paths without a recoverable query family are skipped and counted.
- Malformed `retrieval_query` JSON skips the affected award and records a skipped count.
- Awards missing agency are grouped under unknown key dimensions but stored with null agency.
- No current historical awards returns success with zero paths.

## Testing Criteria

- Unit tests verify grouping by query family, agency, institute/division, program, and mechanism.
- Unit tests verify deterministic `path_id` and idempotent repository upsert.
- Unit tests verify keyword extraction excludes stopwords and produces stable output.
- Unit tests verify precedent score increases with award count and evidence richness.
- CLI tests verify:
  - prod guard fires before data access.
  - empty database returns zero paths.
  - seeded historical awards produce persisted paths.
- Traceability tests verify every path stores supporting award IDs and evidence arrays as JSON.

## Implementation Notes

Use the existing style:

- Add focused module `src/grant_radar/funding_paths.py`.
- Add repository methods to `src/grant_radar/repositories.py` only if needed.
- Add tests in `tests/test_funding_paths.py` and CLI coverage in `tests/test_cli.py`.
- Do not touch `deer-wiki/`.
- Do not add migrations for this slice because `funding_paths` table already exists.
