import unittest
from pathlib import Path

from grant_radar import __version__
from grant_radar.config import AppPaths


class ProjectSkeletonTests(unittest.TestCase):
    def test_package_has_version(self):
        self.assertEqual(__version__, "0.1.0")

    def test_app_paths_default_to_test_environment(self):
        paths = AppPaths.from_repo_root(Path("/tmp/grant-radar"))

        self.assertEqual(paths.repo_root, Path("/tmp/grant-radar"))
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
        self.assertEqual(
            paths.database_path,
            Path("/tmp/grant-radar/.grant-radar/prod/grant-radar.sqlite3"),
        )
        self.assertEqual(paths.raw_dir, Path("/tmp/grant-radar/.grant-radar/prod/raw"))

    def test_app_paths_reject_invalid_environment(self):
        with self.assertRaises(ValueError):
            AppPaths.from_repo_root(Path("/tmp/grant-radar"), env="dev")
