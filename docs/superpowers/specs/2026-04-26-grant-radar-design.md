---
type: design_spec
title: Grant Radar Design
created: 2026-04-26
updated: 2026-04-26
status: approved_for_review
source_ids: [S01, S02, S03, S04, S05, S06, S07, S08, S09, S10, S11, S12, S13, S14, S15]
tags: [grant-radar, design, nih, nsf, sbir, sttr, evidence-graph]
---

# Grant Radar Design

## Purpose

Build a web-based Grant Radar that uses the `deer-wiki` research profile to discover NIH and NSF grant opportunities worth applying to, watching, or ignoring. The system should follow the user's methodology:

1. Reverse-search historical funded awards to learn which funding paths have supported similar science.
2. Convert successful paths into forward-search rules for live opportunities.
3. Score current opportunities with evidence, eligibility caveats, and source links.
4. Present only high-value opportunities in a dashboard built for grant strategy decisions.

## Confirmed MVP Scope

- Primary agencies: NIH and NSF.
- Primary user scenario: deep grant strategy analysis, not only quick list triage.
- Main implementation approach: Hybrid Evidence Graph.
- Dashboard tracks are equally weighted:
  - Academic NIH/NSF.
  - Startup / SBIR-STTR.
- `deer-wiki` remains the source of truth for research profile, grant history, publication history, scientific interests, strengths, and eligibility profile.

Out of scope for the MVP:

- Automatic grant writing or submission.
- All-funder coverage.
- Paid databases such as Pivot or GrantForward as required dependencies.
- Final eligibility authority; UCLA, agency rules, and program officer confirmation remain authoritative.
- Black-box scoring without sub-scores and evidence.

## Research Profile Inputs

The MVP should derive a structured `ResearchProfile` from the wiki:

- Research themes from topic pages such as [[deer-wiki/topics/nanocapsule-platform]], [[deer-wiki/topics/cns-delivery]], [[deer-wiki/topics/staged-release-regeneration]], [[deer-wiki/topics/vml-muscle-regeneration]], [[deer-wiki/topics/spinal-cord-injury-strategy]], and [[deer-wiki/topics/precision-nanomedicine-screening]].
- Publications and proposal assets from source pages S01-S14.
- Keyword inventory from [[deer-wiki/sources/S06-keywords]].
- Eligibility constraints from [[deer-wiki/sources/S15-eligibility-profile]] and [[deer-wiki/topics/eligibility-and-funder-fit]].
- Grant strategy preferences from [[deer-wiki/topics/grant-strategy]].

The profile should include both positive and negative signals:

- Positive research areas: nanomedicine, drug delivery, controlled temporal/spatial release, CNS delivery, BBB overcoming, stem cell therapy, biomaterials, spinal cord injury, volumetric muscle loss, lymphoma, brain tumors, RCIKA, precision nanomedicine screening, SBIR/STTR translation.
- Eligibility-positive signals: UCLA PI eligibility, likely NIH ESI window based on April 2018 graduation, academic NIH/NSF route, and parallel startup route.
- Eligibility caveats: NSF CAREER likely ineligible while appointment is adjunct unless tenure-track-equivalent documentation exists; NIH ESI must be confirmed in eRA Commons and against prior substantial independent NIH award history; SBIR/STTR requires small-business eligibility and role checks.

## Architecture

Use a Hybrid Evidence Graph.

### Components

- `Profile Builder`: parses `deer-wiki` Markdown into structured topics, query families, source references, exclusions, and eligibility rules.
- `Historical Award Miner`: queries NIH RePORTER and NSF Awards for funded projects from the past 3-5 years that resemble each query family.
- `Funding Path Miner`: clusters historical awards into successful paths by agency, institute, division, program, mechanism, opportunity number, program officer, study section, and keywords.
- `Live Opportunity Monitor`: fetches current NIH/NSF opportunities through Grants.gov, NIH Guide RSS, NSF RSS, and official opportunity pages where needed.
- `Eligibility Gate`: applies deterministic rules before semantic scoring.
- `Scoring Engine`: computes total and module-level scores.
- `Dossier Generator`: creates a human-readable strategy dossier with evidence links, raw-source links, caveats, and next action.
- `Dashboard`: presents Apply now, Watch, and Ignore buckets across Academic NIH/NSF and Startup/SBIR-STTR tabs.

### Design Principle

The LLM must not be the eligibility authority. Deterministic rules decide hard constraints such as applicant type, deadline status, mechanism mismatch, and clear eligibility blocks. LLM or semantic matching can explain, summarize, rank scientific fit, and generate dossiers, but it cannot override hard gates.

## Data Sources

Each imported record must preserve its original source URL and raw payload so the user can manually audit recommendations.

### Deer Wiki

Purpose: source of truth for the user's research profile.

Used for:

- Query family generation.
- Research topic embeddings.
- Eligibility constraints.
- Matching opportunity topics to specific wiki sources.
- Explaining which prior publications or proposal assets support a match.

### NIH RePORTER API

Purpose: reverse-search historical NIH funded projects.

Expected fields:

- Project title and abstract.
- Project number.
- Fiscal year.
- Administering institute/center.
- Funding mechanism.
- Opportunity number when available.
- Study section when available.
- Program officers.
- Project URL or reconstructable official record link.

Validation: live query to `https://api.reporter.nih.gov/v2/projects/search` returned HTTP 200 and parsed sample `nanocapsule` results.

### NSF Awards API

Purpose: reverse-search historical NSF funded awards.

Expected fields:

- Award ID.
- Title and abstract.
- Awardee.
- PI.
- Program officer.
- Primary program.
- Start and expiration dates.
- Funds obligated.
- Award URL or reconstructable official record link.

Validation: live query to `https://api.nsf.gov/services/v1/awards.json` returned HTTP 200 and parsed sample `nanomedicine` results.

### Grants.gov Search2 API

Purpose: forward-search posted and forecasted federal opportunities, including NIH and NSF opportunities where listed.

Expected fields:

- Opportunity ID.
- Opportunity number.
- Title.
- Agency.
- Posted date.
- Close date.
- Opportunity status.
- Synopsis or package link.
- Official Grants.gov URL.

Validation: live query to `https://api.grants.gov/v1/api/search2` returned HTTP 200 and parsed sample `nanomedicine` opportunity hits.

### NIH Guide RSS

Purpose: forward-search NIH funding announcements and notices, including reissues and policy notices.

Expected fields:

- Notice or NOFO title.
- Link.
- Publication date.
- Summary text.
- Activity code or opportunity number when extractable.

Validation: live fetch from `https://grants.nih.gov/grants/guide/newsfeed/fundingopps.xml` returned HTTP 200 and parsed RSS items.

### NSF RSS and NSF Live Monitoring

Purpose: forward-search NSF opportunities and upcoming due dates.

Expected fields:

- Opportunity title.
- Link.
- Publication or due date.
- Program page link.
- Summary text when present.

Validation:

- NSF funding RSS returned HTTP 200 and parsed items.
- NSF upcoming due date RSS returned HTTP 200 and parsed items.
- NSF Funding Search should not be the only live source because an official NSF unavailable page was observed. The MVP should use NSF RSS plus Grants.gov NSF agency filtering and fall back to manual seed URLs where necessary.

### NIH SEED and NSF Seed Fund

Purpose: policy and opportunity context for Startup / SBIR-STTR routing.

Expected use:

- Eligibility rules for small-business track.
- NIH SBIR/STTR status, timing, and program basics.
- NSF Seed Fund Project Pitch and eligibility workflow.
- Official links for user audit.

Validation:

- NIH SEED SBIR/STTR page returned HTTP 200 and contained SBIR/STTR content.
- NSF Seed Fund page returned HTTP 200 and contained Project Pitch/startup content.
- SBIR.gov tutorial returned HTTP 403 via `curl`; MVP should not depend on direct scraping of that page.

## Raw Source Storage Requirements

Every imported record must preserve:

- `source_system`.
- `source_record_id`.
- `official_url`.
- `fetched_at`.
- `retrieval_query`.
- `raw_payload_path`.
- `parsed_fields_hash`.
- `parser_version`.
- `source_status`.

Storage principles:

- Raw payloads are audit records and must not be overwritten without versioning.
- Parsed records are derived and can be regenerated.
- Scores and dossiers are derived and can be regenerated.
- User labels are separate decision records and must not overwrite official source data.
- Eligibility rule versions must be tracked so historical scores remain explainable.
- Detailed table/file schema is deferred to implementation planning.

## Data Model

### `ResearchProfile`

Represents the user's grant-relevant scientific and eligibility profile.

Fields:

- `profile_id`.
- `generated_at`.
- `wiki_commit`.
- `topic_terms`.
- `query_families`.
- `source_refs`.
- `embedding_refs`.
- `academic_track`.
- `startup_track`.
- `eligibility_refs`.
- `negative_filters`.

### `HistoricalAward`

Represents a funded NIH or NSF award discovered during reverse search.

Fields:

- `source_system`.
- `source_record_id`.
- `official_url`.
- `title`.
- `abstract`.
- `agency`.
- `institute_or_division`.
- `program`.
- `mechanism_or_award_type`.
- `opportunity_number`.
- `study_section`.
- `program_officers`.
- `pi_names`.
- `awardee`.
- `start_date`.
- `end_date`.
- `fiscal_year`.
- `amount`.
- `raw_payload_path`.

### `FundingPath`

Represents an evidence-backed funding route inferred from historical awards.

Fields:

- `path_id`.
- `query_family`.
- `agency`.
- `institute_or_division`.
- `program`.
- `mechanism`.
- `opportunity_numbers`.
- `study_sections`.
- `program_officers`.
- `keywords`.
- `supporting_award_ids`.
- `precedent_strength_score`.

### `LiveOpportunity`

Represents a current or forecasted opportunity.

Fields:

- `source_system`.
- `source_record_id`.
- `official_url`.
- `title`.
- `synopsis`.
- `agency`.
- `mechanism`.
- `applicant_types`.
- `eligibility_text`.
- `posted_date`.
- `close_date`.
- `status`.
- `raw_payload_path`.
- `parsed_fields_hash`.

### `EligibilityRule`

Represents deterministic gates and caveats.

Fields:

- `rule_id`.
- `rule_version`.
- `track`.
- `applies_to_agency`.
- `applies_to_mechanism`.
- `condition`.
- `outcome`.
- `severity`.
- `official_policy_url`.
- `manual_confirmation_required`.

### `MatchDossier`

Represents the dashboard unit for one opportunity.

Fields:

- `opportunity_id`.
- `track`.
- `bucket`.
- `total_score`.
- `scientific_fit_score`.
- `historical_precedent_score`.
- `eligibility_mechanism_score`.
- `strategic_value_score`.
- `deadline_effort_score`.
- `risk_penalty`.
- `confidence_score`.
- `matched_funding_paths`.
- `matched_deer_sources`.
- `precedent_award_links`.
- `official_opportunity_link`.
- `raw_payload_link`.
- `eligibility_caveats`.
- `why_fit_summary`.
- `why_not_summary`.
- `recommended_next_action`.
- `generated_at`.

## Scoring

The dashboard must show both total score and module scores. Every module score must be sortable and filterable.

### Score Modules

- `scientific_fit_score`: match between the opportunity and `deer-wiki` research profile.
- `historical_precedent_score`: strength of similar awards and concentrated funding paths.
- `eligibility_mechanism_score`: deterministic eligibility and mechanism fit after hard gates.
- `strategic_value_score`: relevance to academic or startup track, funder fit, and ability to reuse preliminary data.
- `deadline_effort_score`: time remaining, LOI requirements, internal review buffer, collaborator/company readiness.
- `risk_penalty`: penalties for unclear eligibility, weak source parse, stale feed, low confidence, or impossible timeline.
- `confidence_score`: evidence quality score for the recommendation.
- `total_score`: weighted aggregate.

Initial total-score weighting:

- Scientific fit: 30%.
- Historical precedent: 25%.
- Eligibility and mechanism fit: 20%.
- Strategic value: 15%.
- Deadline and effort realism: 10%.

These weights are editable later, but each module must remain visible.

### Bucket Rules

- `Apply now`: strong scientific fit, eligible or likely eligible, strong precedent, actionable deadline, and sufficient evidence.
- `Watch`: promising path but needs reissue, eligibility confirmation, partner, company readiness, preliminary data, or more time.
- `Ignore`: low fit, blocked eligibility, wrong mechanism, weak precedent, or not aligned with current strategy.

Hard gates run before semantic scoring. A semantically strong opportunity with a clear eligibility block cannot be promoted to `Apply now`.

## Dashboard

The MVP dashboard must have two primary tabs:

- `Academic NIH/NSF`.
- `Startup / SBIR-STTR`.

Each opportunity row must display:

- Bucket.
- Total score.
- Every module score.
- Deadline and status.
- Agency and mechanism.
- Official opportunity link.
- Raw source payload link.
- Historical precedent links.
- Matched `deer-wiki` source/topic links.
- Eligibility caveats.
- Recommended next action.

Interactions:

- Sort by total score.
- Sort by any module score.
- Filter by bucket.
- Filter by agency.
- Filter by track.
- Filter by eligibility status.
- Expand row into full strategy dossier.
- Open original official source for manual review.
- Open raw payload for audit.
- Label result as Apply now, Watch, Ignore, Not relevant, or Wrong eligibility.

User labels should update ranking preferences and exclusions, but they must not rewrite eligibility rules automatically.

## Workflow

### 1. Profile Build

Read `deer-wiki` and produce a structured `ResearchProfile`.

Inputs:

- `index.md`.
- `raw-sources.md`.
- `sources/`.
- `topics/`.
- `entities/`.

Outputs:

- Topic query families.
- Embedding-ready profile chunks.
- Eligibility rule references.
- Source references for future dossier explanations.

### 2. Reverse Search

For each query family, query NIH RePORTER and NSF Awards.

Outputs:

- Historical funded awards.
- Raw payloads.
- Parsed award records.
- Similarity scores.
- Official links.

### 3. Path Mining

Cluster historical funded awards into successful funding paths.

Outputs:

- Agency/program/mechanism concentrations.
- Program officer and study section patterns.
- Keyword patterns.
- Precedent strength scores.
- Funding paths connected to `deer-wiki` topics.

### 4. Forward Search

Fetch current opportunities from Grants.gov, NIH Guide RSS, NSF RSS, and seeded official pages.

Outputs:

- Live opportunities.
- Raw payloads.
- Parsed opportunity records.
- Status and deadline changes.

### 5. Match and Score

Run deterministic gates, semantic matching, precedent linking, and scoring.

Outputs:

- Match dossiers.
- Score matrix.
- Bucket assignments.
- Eligibility caveats.
- Evidence links.

### 6. Review and Learn

Dashboard presents the scored opportunities. The user reviews official sources and labels each opportunity.

Outputs:

- User labels.
- Ranking preference updates.
- Negative filters.
- Watchlist entries.

## Update Cadence

- Daily: fetch live opportunity feeds and detect changed records by hash.
- Weekly: refresh top historical precedent clusters for active research topics.
- On demand: generate deep dossiers for specific opportunities or newly added research directions.

## Error Handling

- Source failure: mark feed stale, retain last successful snapshot, show warning.
- Parse failure: keep raw payload, mark parsed fields incomplete, do not score as `Apply now`.
- Eligibility uncertainty: downgrade to `Watch`, show caveat and official policy link.
- LLM uncertainty: require evidence links; otherwise reduce confidence score.
- Source drift: if parsed-field hash changes, mark opportunity changed and regenerate score.
- Missing official URL: record cannot be shown as trusted; it may appear only in diagnostics until source link is restored.

## Testing Criteria

- Connector tests:
  - NIH RePORTER fetches and parses sample project records.
  - NSF Awards fetches and parses sample award records.
  - Grants.gov fetches and parses sample opportunity records.
  - NIH Guide RSS fetches and parses sample items.
  - NSF RSS fetches and parses sample items.
- Golden dossier tests:
  - A known strong NIH-like opportunity produces `Apply now` or `Watch` with correct evidence links.
  - A semantically strong but eligibility-blocked NSF CAREER-like opportunity is downgraded.
  - A startup-oriented opportunity routes to Startup / SBIR-STTR, not Academic NIH/NSF.
- Eligibility tests:
  - NIH ESI caveat displays until eRA Commons status is confirmed.
  - NSF CAREER adjunct caveat displays and blocks `Apply now` unless tenure-track-equivalent documentation exists.
  - SBIR/STTR checks require small-business and role/employment confirmation.
- Traceability tests:
  - Every dashboard row has `official_url`.
  - Every dashboard row has `raw_payload_path`.
  - Every dossier has at least one matched `deer-wiki` source or an explicit low-confidence reason.
- Scoring tests:
  - Total score is reproducible from module scores.
  - Each module score is sortable.
  - Risk penalties lower bucket or confidence as expected.

## Open Implementation Decisions

These decisions are intentionally deferred to implementation planning:

- SQLite versus Postgres.
- Local filesystem raw payload layout.
- Embedding store choice.
- Job scheduler.
- Schema migration strategy.
- Web framework.
- Authentication.
- Whether to support cloud deployment or local-only use first.

## Implementation Readiness

This design is ready to be converted into an implementation plan. The first implementation plan should start with storage and data model details because raw payload auditability, parsed record deduplication, and score reproducibility are core constraints.
