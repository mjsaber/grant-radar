---
type: design_spec
title: Profile Persistence Interface
created: 2026-04-26
updated: 2026-04-26
status: draft
source_ids: []
tags: [grant-radar, profile, deer-wiki, persistence]
---

# Profile Persistence Interface Design

## Purpose

Provide the storage-facing interface that lets a separate LLM-based profile builder write a structured Grant Radar research profile into SQLite. This spec does not implement the LLM profile builder itself and does not make profile generation part of the grant-discovery workflow.

## Key Decisions

- `deer-wiki/` is already the structured source of truth.
- The original raw directory `~/Dropbox/Find a grant` is not read by this layer.
- A separate profile-builder step may start from `deer-wiki/index.md` and follow linked wiki pages.
- Grant Radar workflow does not auto-generate or update profiles.
- Workflow only checks whether a usable profile exists; if not, it fails with an explicit instruction to run the profile builder.

## Scope

This project adds persistence and validation around `ResearchProfile` records:

- A `ResearchProfile` dataclass matching the existing `research_profiles` table.
- A `ResearchProfileRepository` for writing and reading profile records.
- A workflow-facing helper that requires an existing profile and raises a clear error when missing.
- Optional CLI commands for importing a generated profile JSON and checking whether a profile exists.

## Out of Scope

- LLM calls.
- Prompt design for profile generation.
- Wikilink crawling implementation.
- Reading source files from `~/Dropbox/Find a grant`.
- Automatic profile generation inside grant-fetching, matching, scoring, or dashboard workflows.
- Embeddings.

## Data Contract

The profile builder must provide a JSON object with these fields:

- `profile_id`: stable identifier chosen by the builder.
- `generated_at`: ISO-8601 UTC timestamp.
- `wiki_commit`: git commit hash for the `deer-wiki` content used.
- `generator_version`: version string for the external profile builder.
- `topic_terms`: list of grant-relevant scientific terms.
- `query_families`: list of query families for reverse and forward grant search.
- `source_refs`: list of wiki source/topic paths used as evidence.
- `embedding_refs`: list of optional embedding references; may be empty.
- `academic_track`: structured academic-route profile data.
- `startup_track`: structured startup/SBIR-STTR-route profile data.
- `eligibility_refs`: list of eligibility source/topic paths and caveats.
- `negative_filters`: list of disfavored topics, mechanisms, or eligibility blockers.

The repository serializes list/dict fields into the existing `*_json` columns.

## Repository Behavior

`ResearchProfileRepository.upsert(profile)` writes a profile into `research_profiles`.

- If `(wiki_commit, generator_version)` already exists with identical content, it is idempotent.
- If `(wiki_commit, generator_version)` already exists with different content, it raises an error. The builder must change `generator_version` or `profile_id` when profile-generation behavior changes.
- For idempotency, generated profile content excludes `profile_id` and `generated_at`. A repeated builder run with the same `wiki_commit`, same `generator_version`, and same business fields returns the existing `profile_id`.
- `get_by_id(profile_id)` returns one profile or raises `KeyError`.
- `get_latest()` returns the most recently generated profile or raises `ProfileNotFoundError`.
- `exists()` returns `True` if at least one profile is stored.

## Workflow Guard

`require_research_profile(paths)` is the only interface grant workflow code should call before matching/scoring.

- If a profile exists, it returns the latest profile.
- If no profile exists, it raises `ProfileNotFoundError` with a message instructing the user to run the separate profile builder/import step.
- It must not call an LLM, crawl the wiki, or mutate the database.

## CLI Behavior

The storage CLI may expose:

- `profile import --repo-root <path> --profile-json <file>`: validates and writes a generated profile JSON.
- `profile check --repo-root <path>`: exits 0 and prints the latest `profile_id` when present; exits nonzero with a clear message when missing.

The CLI is a convenience layer over the repository. It does not generate the profile.
The CLI may initialize storage schema and seed deterministic storage defaults before import/check; the workflow-facing guard remains read-only.

## Error Handling

- Invalid JSON input fails before DB writes.
- Missing required fields produce a clear validation error.
- Invalid `generated_at` timestamps produce a clear validation error.
- Duplicate `(wiki_commit, generator_version)` with different content raises an error rather than overwriting history.
- Missing profile for workflow use raises `ProfileNotFoundError`.
- Missing profile for workflow use raises `ProfileNotFoundError` even if the database has not been initialized yet.
- CLI import conflicts print a clear stderr message and return nonzero without a Python traceback.

## Testing Criteria

- Importing a valid generated profile writes one row to `research_profiles`.
- Re-importing the same profile is idempotent.
- Importing changed content under the same `(wiki_commit, generator_version)` raises an error.
- `get_latest()` returns the newest `generated_at` profile.
- `require_research_profile()` raises a message that tells the user to run profile builder/import when no profile exists.
- CLI `profile check` fails before import and passes after import.

## Implementation Notes

- Keep all code under `src/grant_radar/`.
- Keep tests under `tests/`.
- Do not write anything under `deer-wiki/`.
- Do not add runtime dependencies for this layer.
