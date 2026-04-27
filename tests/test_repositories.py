import tempfile
import unittest
from pathlib import Path

from grant_radar.config import AppPaths
from grant_radar.db import initialize_database
from grant_radar.models import RawRecord
from grant_radar.repositories import RawRecordRepository


class RepositoryTests(unittest.TestCase):
    def test_raw_record_repository_inserts_and_reads_record(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = AppPaths.from_repo_root(Path(tmpdir))
            initialize_database(paths)
            repository = RawRecordRepository(paths)
            record = RawRecord(
                source_system="nih_reporter",
                source_record_id="123",
                official_url="https://reporter.nih.gov/project-details/123",
                fetched_at="2026-04-26T12:00:00Z",
                retrieval_query="nanocapsule",
                raw_payload_path=".grant-radar/raw/nih_reporter/dd/file.json",
                parsed_fields_hash="abc",
                parser_version="nih_reporter:v1",
                source_status="fetched",
                content_sha256="d" * 64,
            )

            record_id = repository.upsert(record)
            loaded = repository.get_by_id(record_id)

        self.assertEqual(loaded.source_system, "nih_reporter")
        self.assertEqual(loaded.source_record_id, "123")
        self.assertEqual(loaded.official_url, "https://reporter.nih.gov/project-details/123")

    def test_raw_record_repository_deduplicates_same_fetch(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = AppPaths.from_repo_root(Path(tmpdir))
            initialize_database(paths)
            repository = RawRecordRepository(paths)
            record = RawRecord(
                source_system="nih_reporter",
                source_record_id="123",
                official_url="https://reporter.nih.gov/project-details/123",
                fetched_at="2026-04-26T12:00:00Z",
                retrieval_query="nanocapsule",
                raw_payload_path=".grant-radar/raw/nih_reporter/dd/file.json",
                parsed_fields_hash="abc",
                parser_version="nih_reporter:v1",
                source_status="fetched",
                content_sha256="d" * 64,
            )

            first_id = repository.upsert(record)
            second_id = repository.upsert(record)

        self.assertEqual(first_id, second_id)

    def test_raw_record_repository_updates_parse_status_for_same_fetch(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = AppPaths.from_repo_root(Path(tmpdir))
            initialize_database(paths)
            repository = RawRecordRepository(paths)
            fetched = RawRecord(
                source_system="nih_reporter",
                source_record_id="123",
                official_url="https://reporter.nih.gov/project-details/123",
                fetched_at="2026-04-26T12:00:00Z",
                retrieval_query="nanocapsule",
                raw_payload_path=".grant-radar/raw/nih_reporter/dd/file.json",
                parsed_fields_hash=None,
                parser_version=None,
                source_status="fetched",
                content_sha256="d" * 64,
            )
            parsed = RawRecord(
                source_system="nih_reporter",
                source_record_id="123",
                official_url="https://reporter.nih.gov/project-details/123",
                fetched_at="2026-04-26T12:00:00Z",
                retrieval_query="nanocapsule",
                raw_payload_path=".grant-radar/raw/nih_reporter/dd/file.json",
                parsed_fields_hash="parsed-hash",
                parser_version="nih_reporter:v1",
                source_status="parsed",
                content_sha256="d" * 64,
            )

            record_id = repository.upsert(fetched)
            same_id = repository.upsert(parsed)
            loaded = repository.get_by_id(record_id)

        self.assertEqual(record_id, same_id)
        self.assertEqual(loaded.source_status, "parsed")
        self.assertEqual(loaded.parsed_fields_hash, "parsed-hash")
        self.assertEqual(loaded.parser_version, "nih_reporter:v1")
