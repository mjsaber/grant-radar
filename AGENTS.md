# Deer Wiki Maintenance Schema

Scope: this file governs all Markdown files in this repository.

## Purpose

This repository is an LLM-maintained grant-development wiki built from the immutable raw sources in `~/Dropbox/Find a grant`. It follows the Karpathy LLM Wiki pattern: raw sources remain the source of truth, while the wiki is a persistent, interlinked synthesis layer that compounds over time.

## Directory Roles

- `index.md` is the content-oriented map of the wiki. Update it whenever pages are added or materially revised.
- `log.md` is append-only. Add a dated entry for each ingest, query-to-page conversion, lint pass, or major maintenance update.
- `raw-sources.md` records the immutable source inventory and source IDs.
- `sources/` contains one page per source document.
- `topics/` contains synthesized cross-source concept pages.
- `entities/` contains people, institutions, programs, platforms, diseases, and methods that recur across sources.

## Source Discipline

- Do not modify files in `~/Dropbox/Find a grant`.
- Do not treat wiki prose as primary evidence. Trace claims back to `source_id` and `raw_path`.
- Use stable source IDs from `raw-sources.md` in every source-backed page.
- Distinguish direct source-backed facts from synthesis or inference.
- Flag contradictions, weak evidence, missing details, or stale grant assumptions explicitly.
- Exclude `.DS_Store` and other filesystem metadata from ingestion.

## Page Conventions

- Use YAML frontmatter with `type`, `title`, `created`, `updated`, `status`, `source_ids`, and `tags`.
- Prefer Obsidian-style wikilinks, including path-qualified links when useful, such as `[[topics/nanocapsule-platform|nanocapsule platform]]`.
- Keep pages concise enough to scan. Move detailed source notes into `sources/`.
- Add a `Source Links` or `Evidence` section on synthesis pages.
- When adding a new page, update inbound links from at least one existing page unless it is intentionally orphaned and documented as such.

## Ingest Workflow

1. Add or confirm the source in `raw-sources.md`.
2. Create or update the corresponding `sources/SXX-*.md` page.
3. Update relevant `topics/` and `entities/` pages.
4. Update `index.md`.
5. Append a dated entry to `log.md`.

## Query Workflow

1. Read `index.md` first.
2. Read relevant topic/entity/source pages.
3. Answer with source IDs.
4. If the answer is reusable, file it as a topic or synthesis page and append `log.md`.

## Lint Workflow

Periodically check for orphan pages, missing source IDs, broken wikilinks, duplicated concepts, stale claims superseded by newer sources, and topics that deserve their own page.
