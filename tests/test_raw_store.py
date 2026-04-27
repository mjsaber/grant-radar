import json
import tempfile
import unittest
from pathlib import Path

from grant_radar.config import AppPaths
from grant_radar.raw_store import RawPayload, write_raw_payload


class RawStoreTests(unittest.TestCase):
    def test_write_raw_payload_uses_content_hash_path(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = AppPaths.from_repo_root(Path(tmpdir))
            payload = {"id": "123", "title": "Nanomedicine Award"}

            result = write_raw_payload(
                paths=paths,
                source_system="nih_reporter",
                fetched_at="2026-04-26T12:00:00Z",
                payload=payload,
            )

            self.assertIsInstance(result, RawPayload)
            self.assertTrue(result.path.exists())
            self.assertIn("nih_reporter", result.path.as_posix())
            self.assertEqual(json.loads(result.path.read_text(encoding="utf-8")), payload)
            self.assertEqual(len(result.content_sha256), 64)

    def test_write_same_payload_returns_same_path(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = AppPaths.from_repo_root(Path(tmpdir))
            payload = {"id": "123", "title": "Nanomedicine Award"}

            first = write_raw_payload(paths, "nih_reporter", "2026-04-26T12:00:00Z", payload)
            second = write_raw_payload(paths, "nih_reporter", "2026-04-27T12:00:00Z", payload)

            self.assertEqual(first.path, second.path)
            self.assertEqual(first.content_sha256, second.content_sha256)

    def test_write_raw_payload_rejects_non_utc_fetch_time(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = AppPaths.from_repo_root(Path(tmpdir))

            with self.assertRaises(ValueError):
                write_raw_payload(paths, "nih_reporter", "2026-04-26 12:00:00", {"id": "123"})
