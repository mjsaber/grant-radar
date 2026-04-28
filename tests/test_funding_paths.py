import dataclasses
import json
import tempfile
import unittest
from pathlib import Path

from grant_radar.config import AppPaths
from grant_radar.db import initialize_database
from grant_radar.funding_paths import (
    PATH_MINER_VERSION,
    FundingPathBuilder,
    extract_keywords,
    path_id_for_key,
    query_family_from_retrieval_query,
    run_funding_path_mine,
)
from grant_radar.models import FundingPath, HistoricalAward, RawRecord
from grant_radar.repositories import (
    FundingPathRepository,
    HistoricalAwardRepository,
    RawRecordRepository,
)


class FundingPathRepositoryTests(unittest.TestCase):
    def test_repository_upserts_and_lists_funding_path(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = AppPaths.from_repo_root(Path(tmpdir))
            initialize_database(paths)
            repository = FundingPathRepository(paths)
            path = FundingPath(
                path_id="path_abc123",
                query_family="cns_delivery",
                agency="NIH",
                institute_or_division="NINDS",
                program=None,
                mechanism="R01",
                opportunity_numbers_json=("PA-24-001",),
                study_sections_json=("BTSS",),
                program_officers_json=("Program Officer <po@nih.gov>",),
                keywords_json=("delivery", "nanocapsules", "protein"),
                supporting_award_ids_json=("12345",),
                precedent_strength_score=85.0,
                path_miner_version="funding_paths:v1",
                generated_at="2026-04-27T12:00:00Z",
            )

            first_id = repository.upsert(path)
            second_id = repository.upsert(path)
            loaded = repository.list_all()

        self.assertEqual(first_id, "path_abc123")
        self.assertEqual(second_id, "path_abc123")
        self.assertEqual(len(loaded), 1)
        self.assertEqual(loaded[0], path)

    def test_repository_updates_existing_path_for_same_id(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = AppPaths.from_repo_root(Path(tmpdir))
            initialize_database(paths)
            repository = FundingPathRepository(paths)
            original = FundingPath(
                path_id="path_abc123",
                query_family="cns_delivery",
                agency="NIH",
                institute_or_division="NINDS",
                program=None,
                mechanism="R01",
                opportunity_numbers_json=("PA-24-001",),
                study_sections_json=("BTSS",),
                program_officers_json=("Program Officer <po@nih.gov>",),
                keywords_json=("delivery",),
                supporting_award_ids_json=("12345",),
                precedent_strength_score=70.0,
                path_miner_version="funding_paths:v1",
                generated_at="2026-04-27T12:00:00Z",
            )
            updated = FundingPath(
                path_id="path_abc123",
                query_family="cns_delivery",
                agency="NIH",
                institute_or_division="NINDS",
                program=None,
                mechanism="R01",
                opportunity_numbers_json=("PA-24-001", "RFA-NS-25-001"),
                study_sections_json=("BTSS",),
                program_officers_json=("Program Officer <po@nih.gov>",),
                keywords_json=("delivery", "protein"),
                supporting_award_ids_json=("12345", "67890"),
                precedent_strength_score=92.0,
                path_miner_version="funding_paths:v1",
                generated_at="2026-04-27T13:00:00Z",
            )

            repository.upsert(original)
            repository.upsert(updated)
            loaded = repository.list_all()

        self.assertEqual(len(loaded), 1)
        self.assertEqual(loaded[0], updated)

    def test_funding_path_rejects_invalid_score_and_empty_identity(self):
        with self.assertRaises(ValueError):
            FundingPath(
                path_id="",
                query_family="cns_delivery",
                agency="NIH",
                institute_or_division=None,
                program=None,
                mechanism="R01",
                opportunity_numbers_json=(),
                study_sections_json=(),
                program_officers_json=(),
                keywords_json=(),
                supporting_award_ids_json=("12345",),
                precedent_strength_score=50.0,
                path_miner_version="funding_paths:v1",
                generated_at="2026-04-27T12:00:00Z",
            )
        with self.assertRaises(ValueError):
            FundingPath(
                path_id="path_abc123",
                query_family="cns_delivery",
                agency="NIH",
                institute_or_division=None,
                program=None,
                mechanism="R01",
                opportunity_numbers_json=(),
                study_sections_json=(),
                program_officers_json=(),
                keywords_json=(),
                supporting_award_ids_json=("12345",),
                precedent_strength_score=101.0,
                path_miner_version="funding_paths:v1",
                generated_at="2026-04-27T12:00:00Z",
            )


def raw_record(query_family="cns_delivery"):
    return RawRecord(
        source_system="nih_reporter",
        source_record_id="12345",
        official_url="https://reporter.nih.gov/project-details/12345",
        fetched_at="2026-04-27T12:00:00Z",
        retrieval_query=json.dumps(
            {
                "profile_id": "deer-profile-test",
                "query_family_name": query_family,
                "query_family": {"name": query_family},
            },
            sort_keys=True,
        ),
        raw_payload_path=".grant-radar/test/raw/nih_reporter/aa/file.json",
        parsed_fields_hash="a" * 64,
        parser_version="nih_reporter:v1",
        source_status="parsed",
        content_sha256="b" * 64,
    )


def historical_award(**overrides):
    payload = {
        "raw_record_id": 1,
        "source_system": "nih_reporter",
        "source_record_id": "12345",
        "official_url": "https://reporter.nih.gov/project-details/12345",
        "title": "Nanocapsules for CNS Protein Delivery",
        "abstract": (
            "This project studies blood brain barrier protein delivery using "
            "nanocapsules."
        ),
        "agency": "NIH",
        "institute_or_division": "NINDS",
        "program": None,
        "mechanism_or_award_type": "R01",
        "opportunity_number": "PA-24-001",
        "study_section": "BTSS",
        "program_officers_json": ("Program Officer <po@nih.gov>",),
        "pi_names_json": ("Ada Lovelace",),
        "awardee": "UCLA",
        "start_date": "2024-09-01",
        "end_date": "2029-08-31",
        "fiscal_year": 2024,
        "amount": None,
        "parsed_fields_hash": "c" * 64,
        "parser_version": "nih_reporter:v1",
        "parse_status": "parsed",
        "parse_notes": None,
    }
    payload.update(overrides)
    return HistoricalAward(**payload)


class FundingPathBuilderTests(unittest.TestCase):
    def test_query_family_from_retrieval_query(self):
        self.assertEqual(
            query_family_from_retrieval_query(raw_record("cns_delivery")),
            "cns_delivery",
        )
        malformed = RawRecord(
            source_system="nih_reporter",
            source_record_id="bad",
            official_url="https://reporter.nih.gov/project-details/bad",
            fetched_at="2026-04-27T12:00:00Z",
            retrieval_query="not json",
            raw_payload_path=".grant-radar/test/raw/bad.json",
            parsed_fields_hash=None,
            parser_version=None,
            source_status="parse_error",
            content_sha256="d" * 64,
        )
        self.assertIsNone(query_family_from_retrieval_query(malformed))

    def test_path_id_for_key_is_deterministic(self):
        first = path_id_for_key(
            "cns_delivery", "NIH", "NINDS", None, "R01", PATH_MINER_VERSION
        )
        second = path_id_for_key(
            "cns_delivery", "nih", " ninds ", None, "r01", PATH_MINER_VERSION
        )
        self.assertEqual(first, second)
        self.assertTrue(first.startswith("fp_"))

    def test_extract_keywords_is_stable_and_removes_stopwords(self):
        keywords = extract_keywords(
            [
                historical_award(),
                historical_award(
                    source_record_id="67890",
                    title="Protein Delivery Across the Blood Brain Barrier",
                ),
            ]
        )

        self.assertIn("delivery", keywords)
        self.assertIn("protein", keywords)
        self.assertIn("nanocapsules", keywords)
        self.assertNotIn("this", keywords)
        self.assertEqual(tuple(sorted(keywords)), keywords)

    def test_builder_groups_awards_and_computes_path_evidence(self):
        awards = [
            (historical_award(), raw_record("cns_delivery")),
            (
                historical_award(
                    source_record_id="67890",
                    opportunity_number="RFA-NS-25-001",
                    title="Nanocapsule CNS Protein Delivery",
                    fiscal_year=2025,
                ),
                raw_record("cns_delivery"),
            ),
            (
                historical_award(
                    source_record_id="99999",
                    mechanism_or_award_type="R21",
                    opportunity_number="PA-24-002",
                ),
                raw_record("cns_delivery"),
            ),
        ]
        builder = FundingPathBuilder(generated_at="2026-04-27T12:00:00Z")

        paths, skipped = builder.build(awards)

        self.assertEqual(skipped, 0)
        self.assertEqual(len(paths), 2)
        r01_path = next(path for path in paths if path.mechanism == "R01")
        self.assertEqual(r01_path.query_family, "cns_delivery")
        self.assertEqual(r01_path.agency, "NIH")
        self.assertEqual(r01_path.institute_or_division, "NINDS")
        self.assertEqual(
            r01_path.opportunity_numbers_json, ("PA-24-001", "RFA-NS-25-001")
        )
        self.assertEqual(r01_path.study_sections_json, ("BTSS",))
        self.assertEqual(r01_path.supporting_award_ids_json, ("12345", "67890"))
        self.assertGreater(r01_path.precedent_strength_score, 70.0)

    def test_builder_skips_awards_without_query_family(self):
        bad_raw = RawRecord(
            source_system="nih_reporter",
            source_record_id="bad",
            official_url="https://reporter.nih.gov/project-details/bad",
            fetched_at="2026-04-27T12:00:00Z",
            retrieval_query="not json",
            raw_payload_path=".grant-radar/test/raw/bad.json",
            parsed_fields_hash=None,
            parser_version=None,
            source_status="parse_error",
            content_sha256="d" * 64,
        )
        builder = FundingPathBuilder(generated_at="2026-04-27T12:00:00Z")

        paths, skipped = builder.build([(historical_award(), bad_raw)])

        self.assertEqual(paths, [])
        self.assertEqual(skipped, 1)

    def test_builder_rejects_invalid_generated_at_even_without_awards(self):
        with self.assertRaises(ValueError):
            FundingPathBuilder(generated_at="2026-04-27")


def initialized_paths(tmpdir):
    paths = AppPaths.from_repo_root(Path(tmpdir))
    initialize_database(paths)
    return paths


def insert_award_with_raw(paths, award=None, raw=None):
    raw = raw or raw_record("cns_delivery")
    raw_id = RawRecordRepository(paths).upsert(raw)
    award = award or historical_award(raw_record_id=raw_id)
    award = dataclasses.replace(award, raw_record_id=raw_id)
    HistoricalAwardRepository(paths).upsert(award)
    return raw_id


class FundingPathRunnerTests(unittest.TestCase):
    def test_runner_returns_zero_when_no_awards_exist(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = initialized_paths(tmpdir)
            summary = run_funding_path_mine(
                paths,
                generated_at="2026-04-27T12:00:00Z",
            )
            count = FundingPathRepository(paths).count_all()

        self.assertEqual(summary.awards_seen, 0)
        self.assertEqual(summary.paths_built, 0)
        self.assertEqual(summary.paths_written, 0)
        self.assertEqual(count, 0)

    def test_runner_reads_current_awards_and_writes_paths(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = initialized_paths(tmpdir)
            insert_award_with_raw(paths)
            insert_award_with_raw(
                paths,
                award=historical_award(source_record_id="67890"),
                raw=raw_record("cns_delivery"),
            )

            summary = run_funding_path_mine(
                paths,
                generated_at="2026-04-27T12:00:00Z",
            )
            loaded = FundingPathRepository(paths).list_all()

        self.assertEqual(summary.awards_seen, 2)
        self.assertEqual(summary.paths_built, 1)
        self.assertEqual(summary.paths_written, 1)
        self.assertEqual(loaded[0].supporting_award_ids_json, ("12345", "67890"))

    def test_runner_min_awards_skips_low_support_paths(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = initialized_paths(tmpdir)
            insert_award_with_raw(paths)

            summary = run_funding_path_mine(
                paths,
                min_awards=2,
                generated_at="2026-04-27T12:00:00Z",
            )
            count = FundingPathRepository(paths).count_all()

        self.assertEqual(summary.awards_seen, 1)
        self.assertEqual(summary.paths_built, 0)
        self.assertEqual(summary.paths_written, 0)
        self.assertEqual(count, 0)

    def test_runner_replaces_stale_paths_for_same_miner_version(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = initialized_paths(tmpdir)
            FundingPathRepository(paths).upsert(
                FundingPath(
                    path_id="path_stale",
                    query_family="old",
                    agency="NSF",
                    institute_or_division="OLD",
                    program="01002526DB NSF RESEARCH & RELATED ACTIVIT",
                    mechanism="Standard Grant",
                    opportunity_numbers_json=(),
                    study_sections_json=(),
                    program_officers_json=(),
                    keywords_json=("old",),
                    supporting_award_ids_json=("old-award",),
                    precedent_strength_score=25.0,
                    path_miner_version=PATH_MINER_VERSION,
                    generated_at="2026-04-27T12:00:00Z",
                )
            )

            summary = run_funding_path_mine(
                paths,
                generated_at="2026-04-27T12:00:00Z",
            )
            count = FundingPathRepository(paths).count_all()

        self.assertEqual(summary.paths_built, 0)
        self.assertEqual(summary.paths_written, 0)
        self.assertEqual(count, 0)
