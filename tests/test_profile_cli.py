import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


VALID_PROFILE = {
    "profile_id": "deer-profile-2026-04-26",
    "generated_at": "2026-04-26T12:00:00Z",
    "wiki_commit": "abc123",
    "generator_version": "profile-builder:v1",
    "topic_terms": ["nanocapsule", "CNS delivery"],
    "query_families": [],
    "source_refs": ["deer-wiki/index.md"],
    "embedding_refs": [],
    "academic_track": {"agencies": ["NIH", "NSF"]},
    "startup_track": {"mechanisms": ["SBIR", "STTR"]},
    "eligibility_refs": ["deer-wiki/sources/S15-eligibility-profile.md"],
    "negative_filters": [],
}


class ProfileCliTests(unittest.TestCase):
    def test_profile_check_fails_before_import(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "grant_radar.cli",
                    "init-storage",
                    "--repo-root",
                    tmpdir,
                    "--env",
                    "test",
                ],
                check=True,
                capture_output=True,
                text=True,
                env={**os.environ, "PYTHONPATH": "src"},
            )

            result = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "grant_radar.cli",
                    "profile",
                    "check",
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
        self.assertIn("No research profile found", result.stderr)

    def test_profile_import_then_check_succeeds(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            profile_path = Path(tmpdir) / "profile.json"
            profile_path.write_text(json.dumps(VALID_PROFILE), encoding="utf-8")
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
            check_result = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "grant_radar.cli",
                    "profile",
                    "check",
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
            database_path = (
                Path(tmpdir) / ".grant-radar" / "test" / "grant-radar.sqlite3"
            )
            database_exists = database_path.exists()

        self.assertEqual(import_result.returncode, 0, import_result.stderr)
        self.assertIn("imported deer-profile-2026-04-26", import_result.stdout)
        self.assertEqual(check_result.returncode, 0, check_result.stderr)
        self.assertIn("deer-profile-2026-04-26", check_result.stdout)
        self.assertTrue(database_exists)

    def test_profile_import_reports_conflicting_profile_without_traceback(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            first_profile_path = Path(tmpdir) / "profile.json"
            first_profile_path.write_text(json.dumps(VALID_PROFILE), encoding="utf-8")
            changed = dict(VALID_PROFILE)
            changed["topic_terms"] = ["different"]
            changed_profile_path = Path(tmpdir) / "changed-profile.json"
            changed_profile_path.write_text(json.dumps(changed), encoding="utf-8")

            first_result = subprocess.run(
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
                    str(first_profile_path),
                ],
                check=False,
                capture_output=True,
                text=True,
                env={**os.environ, "PYTHONPATH": "src"},
            )
            conflict_result = subprocess.run(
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
                    str(changed_profile_path),
                ],
                check=False,
                capture_output=True,
                text=True,
                env={**os.environ, "PYTHONPATH": "src"},
            )

        self.assertEqual(first_result.returncode, 0, first_result.stderr)
        self.assertNotEqual(conflict_result.returncode, 0)
        self.assertIn("existing research profile differs", conflict_result.stderr)
        self.assertNotIn("Traceback", conflict_result.stderr)
