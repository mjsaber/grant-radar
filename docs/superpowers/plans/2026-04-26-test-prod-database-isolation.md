# Test and Production Database Isolation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Route all current Grant Radar development data to an isolated test database and raw directory, with production storage unavailable for accidental connector fetches.

**Architecture:** Add environment-aware `AppPaths`, then thread `--env test|prod` through the CLI. Keep storage schema unchanged; isolation happens through separate SQLite files and raw directories under `.grant-radar/test/` and `.grant-radar/prod/`. Add a local migration command to move legacy runtime state into test storage without overwriting existing destinations.

**Tech Stack:** Python stdlib, SQLite, existing `unittest` test suite, existing CLI/storage modules.

---

## Files

- Modify: `src/grant_radar/config.py` — add environment-aware runtime paths.
- Modify: `src/grant_radar/cli.py` — add `--env` to storage/profile/fetch commands, prod fetch guard, legacy migration command.
- Create: `src/grant_radar/runtime_migration.py` — move legacy `.grant-radar` runtime files into `.grant-radar/test` safely.
- Modify: `tests/test_project_skeleton.py` — path resolution tests.
- Modify: `tests/test_cli.py` — default test DB and prod guard tests.
- Modify: `tests/test_profile_cli.py` — profile commands with explicit `--env test`.
- Create: `tests/test_runtime_migration.py` — legacy runtime migration tests.

## Task 1: Environment-Aware Paths

**Files:**
- Modify: `src/grant_radar/config.py`
- Modify: `tests/test_project_skeleton.py`

- [ ] **Step 1: Write failing path tests**

Add tests:

```python
def test_app_paths_default_to_test_environment(self):
    paths = AppPaths.from_repo_root(Path("/tmp/grant-radar"))

    self.assertEqual(paths.env, "test")
    self.assertEqual(paths.state_dir, Path("/tmp/grant-radar/.grant-radar/test"))
    self.assertEqual(
        paths.database_path,
        Path("/tmp/grant-radar/.grant-radar/test/grant-radar.sqlite3"),
    )
    self.assertEqual(paths.raw_dir, Path("/tmp/grant-radar/.grant-radar/test/raw"))


def test_app_paths_support_prod_environment(self):
    paths = AppPaths.from_repo_root(Path("/tmp/grant-radar"), env="prod")

    self.assertEqual(paths.env, "prod")
    self.assertEqual(paths.state_dir, Path("/tmp/grant-radar/.grant-radar/prod"))
    self.assertEqual(paths.raw_dir, Path("/tmp/grant-radar/.grant-radar/prod/raw"))


def test_app_paths_reject_invalid_environment(self):
    with self.assertRaises(ValueError):
        AppPaths.from_repo_root(Path("/tmp/grant-radar"), env="dev")
```

- [ ] **Step 2: Run path tests to verify RED**

Run: `PYTHONPATH=src python3 -m unittest tests.test_project_skeleton -v`

Expected: fail because `AppPaths` has no `env` and still resolves `.grant-radar/grant-radar.sqlite3`.

- [ ] **Step 3: Implement environment-aware `AppPaths`**

Change `AppPaths` to include `env: str`. Update `from_repo_root(repo_root, env="test")` to validate `env in {"test", "prod"}` and set `state_dir = resolved_root / ".grant-radar" / env`.

- [ ] **Step 4: Run path tests to verify GREEN**

Run: `PYTHONPATH=src python3 -m unittest tests.test_project_skeleton -v`

Expected: pass.

## Task 2: CLI `--env` and Production Fetch Guard

**Files:**
- Modify: `src/grant_radar/cli.py`
- Modify: `tests/test_cli.py`
- Modify: `tests/test_profile_cli.py`

- [ ] **Step 1: Write failing CLI tests**

Add tests:

```python
def test_init_storage_defaults_to_test_database(self):
    with tempfile.TemporaryDirectory() as tmpdir:
        result = subprocess.run([... "init-storage", "--repo-root", tmpdir], ...)
        self.assertTrue(Path(tmpdir, ".grant-radar", "test", "grant-radar.sqlite3").exists())
        self.assertFalse(Path(tmpdir, ".grant-radar", "grant-radar.sqlite3").exists())


def test_init_storage_can_create_prod_database(self):
    with tempfile.TemporaryDirectory() as tmpdir:
        result = subprocess.run([... "init-storage", "--repo-root", tmpdir, "--env", "prod"], ...)
        self.assertTrue(Path(tmpdir, ".grant-radar", "prod", "grant-radar.sqlite3").exists())


def test_fetch_nih_rejects_prod_environment_before_profile_or_network(self):
    with tempfile.TemporaryDirectory() as tmpdir:
        result = subprocess.run([... "historical-awards", "fetch-nih", "--repo-root", tmpdir, "--env", "prod", "--dry-run"], ...)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("production fetches are disabled", result.stderr)
```

Update profile CLI tests so at least one import/check path passes `--env test` and asserts the DB path is `.grant-radar/test/grant-radar.sqlite3`.

- [ ] **Step 2: Run CLI tests to verify RED**

Run: `PYTHONPATH=src python3 -m unittest tests.test_cli tests.test_profile_cli -v`

Expected: fail because CLI parsers do not accept `--env` and default paths are still legacy until Task 1 is complete.

- [ ] **Step 3: Implement CLI environment parsing**

Add `--env` to `init-storage`, `profile import`, `profile check`, and `historical-awards fetch-nih`. Use `AppPaths.from_repo_root(Path(args.repo_root), env=args.env)`. Before calling `run_nih_reporter_fetch`, if `args.env == "prod"`, print `production fetches are disabled during test phase` to stderr and return 1.

- [ ] **Step 4: Run CLI tests to verify GREEN**

Run: `PYTHONPATH=src python3 -m unittest tests.test_cli tests.test_profile_cli -v`

Expected: pass.

## Task 3: Legacy Runtime Migration

**Files:**
- Create: `src/grant_radar/runtime_migration.py`
- Modify: `src/grant_radar/cli.py`
- Create: `tests/test_runtime_migration.py`

- [ ] **Step 1: Write failing migration tests**

Create tests:

```python
def test_migrate_legacy_runtime_to_test_moves_database_raw_and_profile_builds(self):
    with tempfile.TemporaryDirectory() as tmpdir:
        root = Path(tmpdir)
        legacy = root / ".grant-radar"
        (legacy / "raw").mkdir(parents=True)
        (legacy / "profile-builds").mkdir()
        (legacy / "grant-radar.sqlite3").write_text("db", encoding="utf-8")
        (legacy / "raw" / "payload.json").write_text("{}", encoding="utf-8")
        (legacy / "profile-builds" / "profile.json").write_text("{}", encoding="utf-8")

        result = migrate_legacy_runtime_to_test(root)

        self.assertEqual(result.moved_count, 3)
        self.assertTrue((legacy / "test" / "grant-radar.sqlite3").exists())
        self.assertTrue((legacy / "test" / "raw" / "payload.json").exists())
        self.assertTrue((legacy / "test" / "profile-builds" / "profile.json").exists())
        self.assertFalse((legacy / "grant-radar.sqlite3").exists())


def test_migrate_legacy_runtime_to_test_refuses_to_overwrite_destination(self):
    with tempfile.TemporaryDirectory() as tmpdir:
        root = Path(tmpdir)
        legacy = root / ".grant-radar"
        (legacy / "test").mkdir(parents=True)
        (legacy / "grant-radar.sqlite3").write_text("legacy", encoding="utf-8")
        (legacy / "test" / "grant-radar.sqlite3").write_text("existing", encoding="utf-8")

        with self.assertRaises(RuntimeError):
            migrate_legacy_runtime_to_test(root)

        self.assertEqual((legacy / "grant-radar.sqlite3").read_text(), "legacy")
        self.assertEqual((legacy / "test" / "grant-radar.sqlite3").read_text(), "existing")
```

- [ ] **Step 2: Run migration tests to verify RED**

Run: `PYTHONPATH=src python3 -m unittest tests.test_runtime_migration -v`

Expected: fail because `grant_radar.runtime_migration` does not exist.

- [ ] **Step 3: Implement migration helper and CLI command**

Create `MigrationResult(moved_count, moved_paths)` and `migrate_legacy_runtime_to_test(repo_root)`. Add CLI command `migrate-legacy-runtime --repo-root <path>` that prints moved paths and returns nonzero on overwrite risk.

- [ ] **Step 4: Run migration tests to verify GREEN**

Run: `PYTHONPATH=src python3 -m unittest tests.test_runtime_migration -v`

Expected: pass.

## Task 4: Apply Local Migration and Verify Test DB

**Files:**
- Runtime only: `.grant-radar/`

- [ ] **Step 1: Run local migration**

Run: `PYTHONPATH=src python3 -m grant_radar.cli migrate-legacy-runtime --repo-root .`

Expected: moves existing legacy DB/raw/profile-builds into `.grant-radar/test/` and prints moved paths. If `.grant-radar/test/` already exists, inspect and resolve manually without overwriting.

- [ ] **Step 2: Confirm profile is in test DB**

Run: `PYTHONPATH=src python3 -m grant_radar.cli profile check --repo-root . --env test`

Expected: `deer-profile-2026-04-27-70d6e5ea`.

- [ ] **Step 3: Confirm legacy DB path is gone**

Run: `test ! -f .grant-radar/grant-radar.sqlite3 && test -f .grant-radar/test/grant-radar.sqlite3`

Expected: exit 0.

- [ ] **Step 4: Confirm prod fetch is blocked**

Run: `PYTHONPATH=src python3 -m grant_radar.cli historical-awards fetch-nih --repo-root . --env prod --dry-run`

Expected: nonzero exit and stderr contains `production fetches are disabled during test phase`.

## Task 5: Full Verification and Commit

**Files:**
- All modified source and test files.

- [ ] **Step 1: Run full test suite**

Run: `PYTHONPATH=src python3 -m unittest discover -s tests -v`

Expected: all tests pass.

- [ ] **Step 2: Run generated-profile test dry-run against test DB**

Run: `PYTHONPATH=src python3 -m grant_radar.cli historical-awards fetch-nih --repo-root . --env test --fiscal-years 2022,2023,2024,2025,2026 --max-pages 1 --page-size 1 --dry-run`

Expected: reports profile `deer-profile-2026-04-27-70d6e5ea`, 9 planned queries, no network calls.

- [ ] **Step 3: Commit implementation**

Run:

```bash
git add src tests docs/superpowers/plans/2026-04-26-test-prod-database-isolation.md
git commit -m "feat: isolate test and prod runtime storage"
```

## Self-Review

- Spec coverage: path layout, default test environment, explicit prod path, prod fetch guard, legacy migration, profile-build path migration, CLI environment flags, and verification are covered.
- Red-flag scan: no deferred implementation steps remain.
- Type consistency: `AppPaths.env`, `AppPaths.from_repo_root(..., env=...)`, `migrate_legacy_runtime_to_test`, and CLI `--env` are used consistently.
