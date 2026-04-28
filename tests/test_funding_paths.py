import tempfile
import unittest
from pathlib import Path

from grant_radar.config import AppPaths
from grant_radar.db import initialize_database
from grant_radar.models import FundingPath
from grant_radar.repositories import FundingPathRepository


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
