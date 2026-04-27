import hashlib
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
            payload_bytes = json.dumps(payload, sort_keys=True).encode("utf-8")

            result = write_raw_payload(
                paths=paths,
                source_system="nih_reporter",
                fetched_at="2026-04-26T12:00:00Z",
                payload_bytes=payload_bytes,
                content_type="application/json",
            )

            self.assertIsInstance(result, RawPayload)
            self.assertTrue(result.path.exists())
            self.assertIn("nih_reporter", result.path.as_posix())
            self.assertEqual(result.path.suffix, ".json")
            self.assertEqual(result.path.read_bytes(), payload_bytes)
            self.assertEqual(json.loads(result.path.read_text(encoding="utf-8")), payload)
            self.assertEqual(len(result.content_sha256), 64)
            self.assertEqual(
                result.content_sha256,
                hashlib.sha256(result.path.read_bytes()).hexdigest(),
            )

    def test_write_raw_payload_supports_rss_xml_bytes(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = AppPaths.from_repo_root(Path(tmpdir))
            payload_bytes = b'<?xml version="1.0"?><rss><channel /></rss>'

            result = write_raw_payload(
                paths=paths,
                source_system="nih_guide_rss",
                fetched_at="2026-04-26T12:00:00Z",
                payload_bytes=payload_bytes,
                content_type="application/rss+xml",
            )

            self.assertEqual(result.path.suffix, ".xml")
            self.assertEqual(result.path.read_bytes(), payload_bytes)
            self.assertEqual(result.content_type, "application/rss+xml")

    def test_write_same_payload_returns_same_path(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = AppPaths.from_repo_root(Path(tmpdir))
            payload_bytes = b'{"id":"123","title":"Nanomedicine Award"}'

            first = write_raw_payload(
                paths,
                "nih_reporter",
                "2026-04-26T12:00:00Z",
                payload_bytes,
                "application/json",
            )
            second = write_raw_payload(
                paths,
                "nih_reporter",
                "2026-04-27T12:00:00Z",
                payload_bytes,
                "application/json",
            )

            self.assertEqual(first.path, second.path)
            self.assertEqual(first.content_sha256, second.content_sha256)

    def test_write_raw_payload_rejects_non_utc_fetch_time(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = AppPaths.from_repo_root(Path(tmpdir))

            with self.assertRaises(ValueError):
                write_raw_payload(
                    paths,
                    "nih_reporter",
                    "abcTzzzZ",
                    b'{"id":"123"}',
                    "application/json",
                )
