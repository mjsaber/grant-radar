---
type: log
title: Deer Wiki Log
created: 2026-04-26
updated: 2026-04-26
status: active
source_ids: []
tags: [log]
---

# Deer Wiki Log

## [2026-04-26] ingest | Initial Deer wiki from `~/Dropbox/Find a grant`

- Created wiki schema in [[AGENTS]].
- Created raw source inventory in [[raw-sources]].
- Ingested 14 non-metadata sources and excluded `.DS_Store`.
- Created 14 source pages under `sources/`.
- Created synthesis pages for nanocapsule platform, CNS delivery, staged release, VML regeneration, SCI strategy, precision screening, and grant strategy.
- Created core entity pages for recurring collaborators, institution, and Sanofi iNext program.

## [2026-04-26] maintenance | Initial structure verification

- Confirmed all initial source IDs S01-S14 map to source pages.
- Confirmed raw sources remain in the Dropbox folder and were not modified.

## [2026-04-26] maintenance | Move wiki under `deer/wiki`

- Moved all wiki files from `deer/` into `deer/wiki/` so `deer/` can serve as the project root for future non-wiki needs.
- Updated schema/index language to treat `deer/wiki/` as the wiki root.

## [2026-04-26] maintenance | Promote wiki to `deer-wiki` repo root

- User reorganized the project into a standalone `deer-wiki` repository with wiki files at the repo root.
- Updated schema/index language to treat the repository root as the wiki root.

## [2026-04-26] ingest | Eligibility profile and route gating

- Added user-provided eligibility profile as S15 in [[sources/S15-eligibility-profile]].
- Added [[topics/eligibility-and-funder-fit]] for NIH ESI, NSF CAREER, and SBIR/STTR route checks.
- Updated [[raw-sources]], [[index]], [[topics/grant-strategy]], [[entities/di-wu]], and [[entities/ucla]] with S15 links.

## [2026-04-26] maintenance | Keep `deer-wiki` wiki-only

- Moved the git repository root to the parent `grant-radar/` directory.
- Moved non-wiki design docs out of `deer-wiki/` to `grant-radar/docs/`.
- Updated wiki schema/index language so `deer-wiki/` is treated as a wiki subdirectory, not the project root.
