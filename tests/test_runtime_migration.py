import tempfile
import unittest
from pathlib import Path

from grant_radar.runtime_migration import migrate_legacy_runtime_to_test


class RuntimeMigrationTests(unittest.TestCase):
    def test_migrate_legacy_runtime_to_test_moves_database_raw_and_profile_builds(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            legacy = root / ".grant-radar"
            (legacy / "raw").mkdir(parents=True)
            (legacy / "profile-builds").mkdir()
            (legacy / "grant-radar.sqlite3").write_text("db", encoding="utf-8")
            (legacy / "raw" / "payload.json").write_text("{}", encoding="utf-8")
            (legacy / "profile-builds" / "profile.json").write_text(
                "{}", encoding="utf-8"
            )

            result = migrate_legacy_runtime_to_test(root)

            self.assertEqual(result.moved_count, 3)
            self.assertTrue((legacy / "test" / "grant-radar.sqlite3").exists())
            self.assertTrue((legacy / "test" / "raw" / "payload.json").exists())
            self.assertTrue(
                (legacy / "test" / "profile-builds" / "profile.json").exists()
            )
            self.assertFalse((legacy / "grant-radar.sqlite3").exists())

    def test_migrate_legacy_runtime_to_test_refuses_to_overwrite_destination(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            legacy = root / ".grant-radar"
            (legacy / "test").mkdir(parents=True)
            (legacy / "grant-radar.sqlite3").write_text("legacy", encoding="utf-8")
            (legacy / "test" / "grant-radar.sqlite3").write_text(
                "existing", encoding="utf-8"
            )

            with self.assertRaises(RuntimeError):
                migrate_legacy_runtime_to_test(root)

            self.assertEqual(
                (legacy / "grant-radar.sqlite3").read_text(encoding="utf-8"),
                "legacy",
            )
            self.assertEqual(
                (legacy / "test" / "grant-radar.sqlite3").read_text(encoding="utf-8"),
                "existing",
            )


if __name__ == "__main__":
    unittest.main()
