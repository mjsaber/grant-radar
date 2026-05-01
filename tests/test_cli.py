import os
import json
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from grant_radar.config import AppPaths
from grant_radar.db import initialize_database
from grant_radar.eligibility_seed import seed_default_eligibility_rules
from grant_radar.profiles import profile_from_dict
from grant_radar.repositories import MatchDossierRepository, ResearchProfileRepository
from grant_radar.score_weights_seed import seed_default_score_weights
from tests.test_match_score import (
    VALID_PROFILE,
    insert_live_opportunity,
    match_dossier,
)


def create_dashboard_cli_fixture(tmpdir):
    paths = AppPaths.from_repo_root(Path(tmpdir))
    initialize_database(paths)
    seed_default_score_weights(paths)
    seed_default_eligibility_rules(paths)
    ResearchProfileRepository(paths).upsert(profile_from_dict(VALID_PROFILE))
    opportunity_id, _opportunity, _raw = insert_live_opportunity(paths)
    MatchDossierRepository(paths).upsert(match_dossier(opportunity_id))
    return paths


class CliTests(unittest.TestCase):
    def test_init_storage_command_creates_test_database_by_default(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            result = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "grant_radar.cli",
                    "init-storage",
                    "--repo-root",
                    tmpdir,
                ],
                check=False,
                capture_output=True,
                text=True,
                env={**os.environ, "PYTHONPATH": "src"},
            )

            database_path = (
                Path(tmpdir) / ".grant-radar" / "test" / "grant-radar.sqlite3"
            )
            legacy_database_path = Path(tmpdir) / ".grant-radar" / "grant-radar.sqlite3"

            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("initialized", result.stdout)
            self.assertTrue(database_path.exists())
            self.assertFalse(legacy_database_path.exists())

    def test_init_storage_command_can_create_prod_database(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            result = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "grant_radar.cli",
                    "init-storage",
                    "--repo-root",
                    tmpdir,
                    "--env",
                    "prod",
                ],
                check=False,
                capture_output=True,
                text=True,
                env={**os.environ, "PYTHONPATH": "src"},
            )

            database_path = (
                Path(tmpdir) / ".grant-radar" / "prod" / "grant-radar.sqlite3"
            )

            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertTrue(database_path.exists())

    def test_init_storage_command_is_idempotent(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            command = [
                sys.executable,
                "-m",
                "grant_radar.cli",
                "init-storage",
                "--repo-root",
                tmpdir,
            ]

            first = subprocess.run(
                command,
                check=False,
                capture_output=True,
                text=True,
                env={**os.environ, "PYTHONPATH": "src"},
            )
            second = subprocess.run(
                command,
                check=False,
                capture_output=True,
                text=True,
                env={**os.environ, "PYTHONPATH": "src"},
            )

            database_path = (
                Path(tmpdir) / ".grant-radar" / "test" / "grant-radar.sqlite3"
            )
            with sqlite3.connect(database_path) as connection:
                rule_count = connection.execute(
                    "select count(*) from eligibility_rules"
                ).fetchone()[0]
                active_weight_count = connection.execute(
                    """
                    select count(*)
                    from score_weight_versions
                    where version_id = ? and is_active = 1
                    """,
                    ("initial-2026-04-26",),
                ).fetchone()[0]

            self.assertEqual(first.returncode, 0, first.stderr)
            self.assertEqual(second.returncode, 0, second.stderr)
            self.assertEqual(rule_count, 3)
            self.assertEqual(active_weight_count, 1)

    def test_fetch_nih_requires_profile(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            result = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "grant_radar.cli",
                    "historical-awards",
                    "fetch-nih",
                    "--repo-root",
                    tmpdir,
                    "--dry-run",
                ],
                check=False,
                capture_output=True,
                text=True,
                env={**os.environ, "PYTHONPATH": "src"},
            )

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Run profile import", result.stderr)

    def test_fetch_nih_rejects_prod_environment_before_profile_or_network(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            result = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "grant_radar.cli",
                    "historical-awards",
                    "fetch-nih",
                    "--repo-root",
                    tmpdir,
                    "--env",
                    "prod",
                    "--dry-run",
                ],
                check=False,
                capture_output=True,
                text=True,
                env={**os.environ, "PYTHONPATH": "src"},
            )

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("production fetches are disabled", result.stderr)
        self.assertNotIn("Run profile import", result.stderr)

    def test_fetch_nih_dry_run_reports_planned_queries_without_raw_writes(self):
        profile_payload = {
            "profile_id": "deer-profile-2026-04-26",
            "generated_at": "2026-04-26T12:00:00Z",
            "wiki_commit": "abc123",
            "generator_version": "profile-builder:v1",
            "topic_terms": ["nanocapsule"],
            "query_families": [
                {
                    "name": "cns_delivery",
                    "terms": ["blood brain barrier", "protein delivery"],
                    "source_refs": ["deer-wiki/topics/cns-delivery.md"],
                }
            ],
            "source_refs": ["deer-wiki/index.md"],
            "embedding_refs": [],
            "academic_track": {},
            "startup_track": {},
            "eligibility_refs": ["deer-wiki/sources/S15-eligibility-profile.md"],
            "negative_filters": [],
        }
        with tempfile.TemporaryDirectory() as tmpdir:
            profile_path = Path(tmpdir) / "profile.json"
            profile_path.write_text(json.dumps(profile_payload), encoding="utf-8")
            import_result = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "grant_radar.cli",
                    "profile",
                    "import",
                    "--repo-root",
                    tmpdir,
                    "--env",
                    "test",
                    "--profile-json",
                    str(profile_path),
                ],
                check=False,
                capture_output=True,
                text=True,
                env={**os.environ, "PYTHONPATH": "src"},
            )

            result = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "grant_radar.cli",
                    "historical-awards",
                    "fetch-nih",
                    "--repo-root",
                    tmpdir,
                    "--env",
                    "test",
                    "--fiscal-years",
                    "2022,2023",
                    "--max-pages",
                    "1",
                    "--page-size",
                    "2",
                    "--dry-run",
                ],
                check=False,
                capture_output=True,
                text=True,
                env={**os.environ, "PYTHONPATH": "src"},
            )

            database_path = (
                Path(tmpdir) / ".grant-radar" / "test" / "grant-radar.sqlite3"
            )
            with sqlite3.connect(database_path) as connection:
                raw_count = connection.execute(
                    "select count(*) from raw_records"
                ).fetchone()[0]

        self.assertEqual(import_result.returncode, 0, import_result.stderr)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("cns_delivery", result.stdout)
        self.assertIn("dry run", result.stdout.lower())
        self.assertEqual(raw_count, 0)

    def test_live_fetch_dry_run_reports_sources_without_raw_writes(self):
        profile_payload = {
            "profile_id": "deer-profile-2026-04-27",
            "generated_at": "2026-04-27T12:00:00Z",
            "wiki_commit": "abc123",
            "generator_version": "profile-builder:v1",
            "topic_terms": ["nanomedicine"],
            "query_families": [
                {
                    "name": "nanomedicine_translation",
                    "terms": ["nanomedicine", "drug delivery"],
                    "source_refs": ["deer-wiki/topics/nanocapsule-platform.md"],
                }
            ],
            "source_refs": ["deer-wiki/index.md"],
            "embedding_refs": [],
            "academic_track": {},
            "startup_track": {},
            "eligibility_refs": ["deer-wiki/sources/S15-eligibility-profile.md"],
            "negative_filters": [],
        }
        with tempfile.TemporaryDirectory() as tmpdir:
            profile_path = Path(tmpdir) / "profile.json"
            profile_path.write_text(json.dumps(profile_payload), encoding="utf-8")
            import_result = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "grant_radar.cli",
                    "profile",
                    "import",
                    "--repo-root",
                    tmpdir,
                    "--env",
                    "test",
                    "--profile-json",
                    str(profile_path),
                ],
                check=False,
                capture_output=True,
                text=True,
                env={**os.environ, "PYTHONPATH": "src"},
            )

            result = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "grant_radar.cli",
                    "live-opportunities",
                    "fetch",
                    "--repo-root",
                    tmpdir,
                    "--env",
                    "test",
                    "--sources",
                    "grants_gov,nih_guide",
                    "--dry-run",
                ],
                check=False,
                capture_output=True,
                text=True,
                env={**os.environ, "PYTHONPATH": "src"},
            )

            raw_dir = Path(tmpdir) / ".grant-radar" / "test" / "raw"

        self.assertEqual(import_result.returncode, 0, import_result.stderr)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Live opportunities dry run", result.stdout)
        self.assertIn("sources=grants_gov,nih_guide", result.stdout)
        self.assertFalse(raw_dir.exists())

    def test_live_fetch_requires_profile(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            result = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "grant_radar.cli",
                    "live-opportunities",
                    "fetch",
                    "--repo-root",
                    tmpdir,
                    "--env",
                    "test",
                    "--dry-run",
                ],
                check=False,
                capture_output=True,
                text=True,
                env={**os.environ, "PYTHONPATH": "src"},
            )

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Run profile import", result.stderr)

    def test_live_fetch_rejects_unknown_source(self):
        profile_payload = {
            "profile_id": "deer-profile-2026-04-27",
            "generated_at": "2026-04-27T12:00:00Z",
            "wiki_commit": "abc123",
            "generator_version": "profile-builder:v1",
            "topic_terms": ["nanomedicine"],
            "query_families": [],
            "source_refs": ["deer-wiki/index.md"],
            "embedding_refs": [],
            "academic_track": {},
            "startup_track": {},
            "eligibility_refs": ["deer-wiki/sources/S15-eligibility-profile.md"],
            "negative_filters": [],
        }
        with tempfile.TemporaryDirectory() as tmpdir:
            profile_path = Path(tmpdir) / "profile.json"
            profile_path.write_text(json.dumps(profile_payload), encoding="utf-8")
            subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "grant_radar.cli",
                    "profile",
                    "import",
                    "--repo-root",
                    tmpdir,
                    "--env",
                    "test",
                    "--profile-json",
                    str(profile_path),
                ],
                check=False,
                capture_output=True,
                text=True,
                env={**os.environ, "PYTHONPATH": "src"},
            )

            result = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "grant_radar.cli",
                    "live-opportunities",
                    "fetch",
                    "--repo-root",
                    tmpdir,
                    "--env",
                    "test",
                    "--sources",
                    "unknown",
                    "--dry-run",
                ],
                check=False,
                capture_output=True,
                text=True,
                env={**os.environ, "PYTHONPATH": "src"},
            )

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("unknown live opportunity source: unknown", result.stderr)

    def test_live_fetch_rejects_prod_environment_before_profile_or_network(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            result = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "grant_radar.cli",
                    "live-opportunities",
                    "fetch",
                    "--repo-root",
                    tmpdir,
                    "--env",
                    "prod",
                    "--dry-run",
                ],
                check=False,
                capture_output=True,
                text=True,
                env={**os.environ, "PYTHONPATH": "src"},
            )

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("production live opportunity fetches are disabled", result.stderr)
        self.assertNotIn("Run profile import", result.stderr)

    def test_fetch_nsf_requires_profile(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            result = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "grant_radar.cli",
                    "historical-awards",
                    "fetch-nsf",
                    "--repo-root",
                    tmpdir,
                    "--dry-run",
                ],
                check=False,
                capture_output=True,
                text=True,
                env={**os.environ, "PYTHONPATH": "src"},
            )

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Run profile import", result.stderr)

    def test_fetch_nsf_rejects_prod_environment_before_profile_or_network(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            result = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "grant_radar.cli",
                    "historical-awards",
                    "fetch-nsf",
                    "--repo-root",
                    tmpdir,
                    "--env",
                    "prod",
                    "--dry-run",
                ],
                check=False,
                capture_output=True,
                text=True,
                env={**os.environ, "PYTHONPATH": "src"},
            )

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("production NSF Awards fetches are disabled", result.stderr)
        self.assertNotIn("Run profile import", result.stderr)

    def test_fetch_nsf_dry_run_reports_planned_queries_without_raw_writes(self):
        profile_payload = {
            "profile_id": "deer-profile-2026-04-27",
            "generated_at": "2026-04-27T12:00:00Z",
            "wiki_commit": "abc123",
            "generator_version": "profile-builder:v1",
            "topic_terms": ["nanomedicine"],
            "query_families": [
                {
                    "name": "nanomedicine_translation",
                    "terms": ["nanomedicine", "drug delivery"],
                    "source_refs": ["deer-wiki/topics/nanocapsule-platform.md"],
                }
            ],
            "source_refs": ["deer-wiki/index.md"],
            "embedding_refs": [],
            "academic_track": {},
            "startup_track": {},
            "eligibility_refs": ["deer-wiki/sources/S15-eligibility-profile.md"],
            "negative_filters": [],
        }
        with tempfile.TemporaryDirectory() as tmpdir:
            profile_path = Path(tmpdir) / "profile.json"
            profile_path.write_text(json.dumps(profile_payload), encoding="utf-8")
            import_result = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "grant_radar.cli",
                    "profile",
                    "import",
                    "--repo-root",
                    tmpdir,
                    "--env",
                    "test",
                    "--profile-json",
                    str(profile_path),
                ],
                check=False,
                capture_output=True,
                text=True,
                env={**os.environ, "PYTHONPATH": "src"},
            )

            result = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "grant_radar.cli",
                    "historical-awards",
                    "fetch-nsf",
                    "--repo-root",
                    tmpdir,
                    "--env",
                    "test",
                    "--date-start",
                    "2021-01-01",
                    "--date-end",
                    "2026-04-27",
                    "--max-pages",
                    "1",
                    "--dry-run",
                ],
                check=False,
                capture_output=True,
                text=True,
                env={**os.environ, "PYTHONPATH": "src"},
            )

            database_path = (
                Path(tmpdir) / ".grant-radar" / "test" / "grant-radar.sqlite3"
            )
            with sqlite3.connect(database_path) as connection:
                raw_count = connection.execute(
                    "select count(*) from raw_records"
                ).fetchone()[0]

        self.assertEqual(import_result.returncode, 0, import_result.stderr)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("NSF Awards dry run", result.stdout)
        self.assertIn("nanomedicine_translation", result.stdout)
        self.assertEqual(raw_count, 0)

    def test_fetch_nsf_rejects_invalid_date(self):
        profile_payload = {
            "profile_id": "deer-profile-2026-04-27",
            "generated_at": "2026-04-27T12:00:00Z",
            "wiki_commit": "abc123",
            "generator_version": "profile-builder:v1",
            "topic_terms": ["nanomedicine"],
            "query_families": [],
            "source_refs": ["deer-wiki/index.md"],
            "embedding_refs": [],
            "academic_track": {},
            "startup_track": {},
            "eligibility_refs": ["deer-wiki/sources/S15-eligibility-profile.md"],
            "negative_filters": [],
        }
        with tempfile.TemporaryDirectory() as tmpdir:
            profile_path = Path(tmpdir) / "profile.json"
            profile_path.write_text(json.dumps(profile_payload), encoding="utf-8")
            subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "grant_radar.cli",
                    "profile",
                    "import",
                    "--repo-root",
                    tmpdir,
                    "--env",
                    "test",
                    "--profile-json",
                    str(profile_path),
                ],
                check=False,
                capture_output=True,
                text=True,
                env={**os.environ, "PYTHONPATH": "src"},
            )

            result = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "grant_radar.cli",
                    "historical-awards",
                    "fetch-nsf",
                    "--repo-root",
                    tmpdir,
                    "--env",
                    "test",
                    "--date-start",
                    "04/27/2026",
                    "--dry-run",
                ],
                check=False,
                capture_output=True,
                text=True,
                env={**os.environ, "PYTHONPATH": "src"},
            )

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("date must use YYYY-MM-DD", result.stderr)

    def test_funding_paths_mine_rejects_prod_environment_before_data_access(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            result = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "grant_radar.cli",
                    "funding-paths",
                    "mine",
                    "--repo-root",
                    tmpdir,
                    "--env",
                    "prod",
                ],
                check=False,
                capture_output=True,
                text=True,
                env={**os.environ, "PYTHONPATH": "src"},
            )

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("production funding path mining is disabled", result.stderr)

    def test_funding_paths_mine_empty_database_reports_zero(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            result = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "grant_radar.cli",
                    "funding-paths",
                    "mine",
                    "--repo-root",
                    tmpdir,
                    "--env",
                    "test",
                    "--generated-at",
                    "2026-04-27T12:00:00Z",
                ],
                check=False,
                capture_output=True,
                text=True,
                env={**os.environ, "PYTHONPATH": "src"},
            )

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Funding paths mine", result.stdout)
        self.assertIn("awards=0", result.stdout)
        self.assertIn("paths=0", result.stdout)

    def test_match_dossiers_score_rejects_prod_environment_before_profile(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            result = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "grant_radar.cli",
                    "match-dossiers",
                    "score",
                    "--repo-root",
                    tmpdir,
                    "--env",
                    "prod",
                ],
                check=False,
                capture_output=True,
                text=True,
                env={**os.environ, "PYTHONPATH": "src"},
            )

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("production match dossier scoring is disabled", result.stderr)
        self.assertNotIn("Run profile import", result.stderr)

    def test_match_dossiers_score_empty_database_reports_zero_after_profile_import(self):
        profile_payload = {
            "profile_id": "deer-profile-2026-04-28",
            "generated_at": "2026-04-28T12:00:00Z",
            "wiki_commit": "abc123",
            "generator_version": "profile-builder:v1",
            "topic_terms": ["nanomedicine"],
            "query_families": [],
            "source_refs": ["deer-wiki/index.md"],
            "embedding_refs": [],
            "academic_track": {"pi_eligible": True},
            "startup_track": {"mechanisms": ["SBIR", "STTR"]},
            "eligibility_refs": ["deer-wiki/sources/S15-eligibility-profile.md"],
            "negative_filters": [],
        }
        with tempfile.TemporaryDirectory() as tmpdir:
            profile_path = Path(tmpdir) / "profile.json"
            profile_path.write_text(json.dumps(profile_payload), encoding="utf-8")
            import_result = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "grant_radar.cli",
                    "profile",
                    "import",
                    "--repo-root",
                    tmpdir,
                    "--env",
                    "test",
                    "--profile-json",
                    str(profile_path),
                ],
                check=False,
                capture_output=True,
                text=True,
                env={**os.environ, "PYTHONPATH": "src"},
            )

            result = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "grant_radar.cli",
                    "match-dossiers",
                    "score",
                    "--repo-root",
                    tmpdir,
                    "--env",
                    "test",
                    "--generated-at",
                    "2026-04-28T12:00:00Z",
                ],
                check=False,
                capture_output=True,
                text=True,
                env={**os.environ, "PYTHONPATH": "src"},
            )

        self.assertEqual(import_result.returncode, 0, import_result.stderr)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Match dossiers score", result.stdout)
        self.assertIn("opportunities=0", result.stdout)
        self.assertIn("dossiers=0", result.stdout)

    def test_dashboard_export_rejects_prod_environment_before_db_access(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            result = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "grant_radar.cli",
                    "dashboard",
                    "export",
                    "--repo-root",
                    tmpdir,
                    "--env",
                    "prod",
                ],
                check=False,
                capture_output=True,
                text=True,
                env={**os.environ, "PYTHONPATH": "src"},
            )

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("production dashboard exports are disabled", result.stderr)
        self.assertFalse(
            (Path(tmpdir) / ".grant-radar" / "prod" / "grant-radar.sqlite3").exists()
        )

    def test_dashboard_export_default_path_writes_html(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            create_dashboard_cli_fixture(tmpdir)

            result = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "grant_radar.cli",
                    "dashboard",
                    "export",
                    "--repo-root",
                    tmpdir,
                    "--env",
                    "test",
                ],
                check=False,
                capture_output=True,
                text=True,
                env={**os.environ, "PYTHONPATH": "src"},
            )

            output_path = (
                Path(tmpdir)
                / ".grant-radar"
                / "test"
                / "dashboard"
                / "grant-radar-dashboard.html"
            )
            output_exists = output_path.exists()

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Dashboard export", result.stdout)
        self.assertIn("dossiers=1", result.stdout)
        self.assertIn(str(output_path), result.stdout)
        self.assertTrue(output_exists)

    def test_dashboard_export_explicit_output_path_writes_html(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            create_dashboard_cli_fixture(tmpdir)
            output_path = Path(tmpdir) / "dashboard.html"

            result = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "grant_radar.cli",
                    "dashboard",
                    "export",
                    "--repo-root",
                    tmpdir,
                    "--env",
                    "test",
                    "--output",
                    str(output_path),
                    "--sort-by",
                    "scientific_fit_score",
                    "--bucket",
                    "Watch",
                    "--track",
                    "academic",
                ],
                check=False,
                capture_output=True,
                text=True,
                env={**os.environ, "PYTHONPATH": "src"},
            )
            output_exists = output_path.exists()
            output_html = (
                output_path.read_text(encoding="utf-8") if output_exists else ""
            )

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Dashboard export", result.stdout)
        self.assertTrue(output_exists)
        self.assertIn("scientific_fit_score", output_html)

    def test_dashboard_export_missing_database_does_not_create_database(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            result = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "grant_radar.cli",
                    "dashboard",
                    "export",
                    "--repo-root",
                    tmpdir,
                    "--env",
                    "test",
                ],
                check=False,
                capture_output=True,
                text=True,
                env={**os.environ, "PYTHONPATH": "src"},
            )

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Run init-storage", result.stderr)
        self.assertFalse(
            (Path(tmpdir) / ".grant-radar" / "test" / "grant-radar.sqlite3").exists()
        )
