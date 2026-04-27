import unittest
from pathlib import Path

from grant_radar import __version__
from grant_radar.config import AppPaths


class ProjectSkeletonTests(unittest.TestCase):
    def test_package_has_version(self):
        self.assertEqual(__version__, "0.1.0")

    def test_app_paths_resolve_under_repo_root(self):
        paths = AppPaths.from_repo_root(Path("/tmp/grant-radar"))

        self.assertEqual(paths.repo_root, Path("/tmp/grant-radar"))
        self.assertEqual(paths.state_dir, Path("/tmp/grant-radar/.grant-radar"))
        self.assertEqual(
            paths.database_path,
            Path("/tmp/grant-radar/.grant-radar/grant-radar.sqlite3"),
        )
        self.assertEqual(paths.raw_dir, Path("/tmp/grant-radar/.grant-radar/raw"))
