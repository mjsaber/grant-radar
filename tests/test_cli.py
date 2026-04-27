import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


class CliTests(unittest.TestCase):
    def test_init_storage_command_creates_database(self):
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

            database_path = Path(tmpdir) / ".grant-radar" / "grant-radar.sqlite3"

            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("initialized", result.stdout)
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

            database_path = Path(tmpdir) / ".grant-radar" / "grant-radar.sqlite3"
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
