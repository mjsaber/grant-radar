---
type: design_spec
title: Test and Production Database Isolation
created: 2026-04-26
updated: 2026-04-26
status: approved_for_review
source_ids: []
tags: [grant-radar, storage, test, prod, isolation]
---

# Test and Production Database Isolation Design

## Purpose

Separate Grant Radar test records from future production records by using separate runtime databases and raw-payload directories. Current connector development should write only to the test environment. Production storage will be initialized later when the user explicitly enters the production phase.

This avoids mixing smoke-test NIH RePORTER records with later trusted production corpus data.

## Decision

Use environment-level isolation instead of per-record flags.

- Test DB: `.grant-radar/test/grant-radar.sqlite3`
- Test raw payloads: `.grant-radar/test/raw/`
- Production DB: `.grant-radar/prod/grant-radar.sqlite3`
- Production raw payloads: `.grant-radar/prod/raw/`

For now, all CLI commands default to `test`.

Production is not used by default and should require an explicit `--env prod` flag once enabled. Until the production phase begins, the implementation may reject `--env prod` or allow only initialization/check commands, but connector fetch commands must not silently write to prod.

## Scope

This project changes runtime path resolution and CLI environment selection.

In scope:

- Extend `AppPaths` with an environment value.
- Resolve state, database, and raw paths under `.grant-radar/<env>/`.
- Add CLI `--env test|prod` to storage/profile/historical-award commands.
- Default `--env` to `test`.
- Preserve existing test profile and smoke-test data by moving or copying the current legacy `.grant-radar/grant-radar.sqlite3` and `.grant-radar/raw/` into `.grant-radar/test/`.
- Ensure dry-run and live smoke tests operate against the test DB.
- Keep `.grant-radar/` ignored by git.

Out of scope:

- Per-record `test/prod` tags.
- Dashboard environment switching.
- Production data migration from external systems.
- Deleting raw payload files.
- Building a production deployment workflow.

## Data Layout

`AppPaths.from_repo_root(repo_root, env="test")` returns:

- `repo_root`: resolved repository root.
- `env`: `test`.
- `state_dir`: `<repo_root>/.grant-radar/test`.
- `database_path`: `<repo_root>/.grant-radar/test/grant-radar.sqlite3`.
- `raw_dir`: `<repo_root>/.grant-radar/test/raw`.

`AppPaths.from_repo_root(repo_root, env="prod")` returns equivalent paths under `.grant-radar/prod`.

Invalid environments fail fast with a clear `ValueError`.

## Legacy Local Data Handling

The current runtime data was created before environment isolation:

- `.grant-radar/grant-radar.sqlite3`
- `.grant-radar/raw/`
- `.grant-radar/profile-builds/`

The implementation should add a local migration helper or one-time CLI command that moves legacy runtime data into test paths:

- `.grant-radar/grant-radar.sqlite3` → `.grant-radar/test/grant-radar.sqlite3`
- `.grant-radar/raw/` → `.grant-radar/test/raw/`
- `.grant-radar/profile-builds/` → `.grant-radar/test/profile-builds/`

If the destination already exists, the migration must not overwrite it. It should report a clear error and leave source files unchanged.

This migration is for local runtime state only and is not committed.

## CLI Behavior

Every command that opens storage accepts `--env`:

- `init-storage --repo-root <path> --env test`
- `profile import --repo-root <path> --env test --profile-json <file>`
- `profile check --repo-root <path> --env test`
- `historical-awards fetch-nih --repo-root <path> --env test ...`

Default:

- `--env test`.

Production guard:

- `historical-awards fetch-nih --env prod` must fail until production mode is explicitly enabled in a later spec.
- The error should say production fetches are disabled during test phase.
- `init-storage --env prod` may create the prod DB so schema can be inspected, but should not import or fetch data unless explicitly requested later.

## Profile Builder Output

Generated profile JSON files for testing should live under:

- `.grant-radar/test/profile-builds/`

Production profile artifacts should later live under:

- `.grant-radar/prod/profile-builds/`

Current test profile path should become:

- `.grant-radar/test/profile-builds/deer-profile-2026-04-27-70d6e5ea.json`

## Error Handling

- Invalid `--env` fails before database access.
- Missing test DB still behaves like current missing DB: commands initialize storage where appropriate, and profile guards require a profile before workflow fetches.
- Attempting to migrate legacy data when destination paths already exist fails without overwriting.
- Production fetch attempts fail clearly and perform no network calls or database writes.

## Testing Criteria

- `AppPaths.from_repo_root(path)` defaults to test paths.
- `AppPaths.from_repo_root(path, env="test")` resolves `.grant-radar/test/...`.
- `AppPaths.from_repo_root(path, env="prod")` resolves `.grant-radar/prod/...`.
- Invalid env raises `ValueError`.
- CLI `init-storage` creates the test DB by default.
- CLI `profile import/check --env test` uses the test DB.
- CLI `historical-awards fetch-nih --env test --dry-run` uses the test DB and requires the test profile.
- CLI `historical-awards fetch-nih --env prod` fails before network calls.
- Legacy migration moves current `.grant-radar/grant-radar.sqlite3`, `.grant-radar/raw/`, and `.grant-radar/profile-builds/` into `.grant-radar/test/` without overwriting existing destinations.

## Acceptance Criteria

- No connector-generated test records remain in the future production DB path.
- Existing local smoke-test NIH RePORTER records remain available under the test DB.
- All current development commands operate against test storage unless `--env` is explicitly supplied.
- Production fetches cannot happen accidentally during the current development phase.
