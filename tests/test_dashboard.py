import sqlite3
import tempfile
import unittest
from pathlib import Path

from grant_radar.config import AppPaths
from grant_radar.dashboard import (
    DASHBOARD_SORT_COLUMNS,
    DashboardDataError,
    load_dashboard_snapshot,
)
from grant_radar.db import initialize_database
from grant_radar.eligibility_seed import seed_default_eligibility_rules
from grant_radar.repositories import MatchDossierRepository
from grant_radar.score_weights_seed import seed_default_score_weights
from tests.test_match_score import (
    initialized_paths,
    insert_live_opportunity,
    live_opportunity,
    match_dossier,
    raw_record,
)


def empty_initialized_paths(tmpdir):
    app_paths = AppPaths.from_repo_root(Path(tmpdir))
    initialize_database(app_paths)
    seed_default_score_weights(app_paths)
    seed_default_eligibility_rules(app_paths)
    return app_paths


def insert_dossier(paths, opportunity=None, raw=None, dossier_overrides=None):
    opportunity_id, _opportunity, _raw = insert_live_opportunity(
        paths,
        opportunity=opportunity,
        raw=raw,
    )
    dossier = match_dossier(opportunity_id, **(dossier_overrides or {}))
    MatchDossierRepository(paths).upsert(dossier)
    return opportunity_id, dossier


class DashboardReadModelTests(unittest.TestCase):
    def test_sort_columns_include_total_and_all_module_scores(self):
        self.assertEqual(
            DASHBOARD_SORT_COLUMNS,
            {
                "total_score",
                "scientific_fit_score",
                "historical_precedent_score",
                "eligibility_mechanism_score",
                "strategic_value_score",
                "deadline_effort_score",
                "risk_penalty",
                "confidence_score",
            },
        )

    def test_snapshot_reads_dossier_with_opportunity_and_source_metadata(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = initialized_paths(tmpdir)
            _opportunity_id, dossier = insert_dossier(paths)

            snapshot = load_dashboard_snapshot(
                paths,
                generated_at="2026-05-01T12:00:00Z",
            )

        self.assertEqual(snapshot.env, "test")
        self.assertEqual(snapshot.database_path, paths.database_path)
        self.assertEqual(snapshot.generated_at, "2026-05-01T12:00:00Z")
        self.assertEqual(snapshot.dossier_count, 1)
        self.assertEqual(snapshot.opportunity_count, 1)
        self.assertEqual(snapshot.bucket_counts["Watch"], 1)
        self.assertEqual(snapshot.track_counts["academic"], 1)
        self.assertEqual(snapshot.profile_ids, ("deer-profile-test",))
        self.assertEqual(snapshot.scoring_engine_versions, ("match_score:v1",))
        self.assertEqual(snapshot.raw_fetched_at_min, "2026-04-28T12:00:00Z")
        self.assertEqual(snapshot.raw_fetched_at_max, "2026-04-28T12:00:00Z")
        self.assertEqual(len(snapshot.dossiers), 1)
        loaded = snapshot.dossiers[0]
        self.assertEqual(loaded.title, "NIH protein delivery nanomedicine opportunity")
        self.assertEqual(loaded.agency, "NIH")
        self.assertEqual(loaded.mechanism, "R01")
        self.assertEqual(loaded.total_score, dossier.total_score)
        self.assertEqual(
            loaded.matched_deer_sources, ("deer-wiki/topics/cns-delivery.md",)
        )
        self.assertEqual(
            loaded.precedent_award_links, ("https://reporter.nih.gov/search/12345",)
        )
        self.assertEqual(loaded.official_opportunity_link, dossier.official_opportunity_link)
        self.assertEqual(loaded.raw_payload_link, dossier.raw_payload_link)

    def test_snapshot_sorts_and_filters_by_score_bucket_and_track(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = initialized_paths(tmpdir)
            first_id, _first = insert_dossier(
                paths,
                opportunity=live_opportunity(
                    source_record_id="opp-1",
                    parsed_fields_hash="c" * 64,
                    title="Lower scientific fit",
                ),
                raw=raw_record(source_record_id="opp-1"),
                dossier_overrides={
                    "bucket": "Watch",
                    "track": "academic",
                    "total_score": 80.0,
                    "scientific_fit_score": 35.0,
                },
            )
            second_id, _second = insert_dossier(
                paths,
                opportunity=live_opportunity(
                    source_record_id="opp-2",
                    parsed_fields_hash="d" * 64,
                    title="Higher scientific fit",
                ),
                raw=raw_record(source_record_id="opp-2"),
                dossier_overrides={
                    "bucket": "Apply now",
                    "track": "startup",
                    "total_score": 60.0,
                    "scientific_fit_score": 95.0,
                },
            )

            snapshot = load_dashboard_snapshot(
                paths,
                sort_by="scientific_fit_score",
                bucket="Apply now",
                track="startup",
                generated_at="2026-05-01T12:00:00Z",
            )

        self.assertEqual([dossier.opportunity_id for dossier in snapshot.dossiers], [second_id])
        self.assertNotIn(first_id, [dossier.opportunity_id for dossier in snapshot.dossiers])
        self.assertEqual(snapshot.bucket_counts["Apply now"], 1)
        self.assertEqual(snapshot.track_counts["startup"], 1)

    def test_snapshot_rejects_invalid_sort_bucket_and_track(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = initialized_paths(tmpdir)

            with self.assertRaisesRegex(ValueError, "unsupported dashboard sort column"):
                load_dashboard_snapshot(paths, sort_by="title")
            with self.assertRaisesRegex(ValueError, "unsupported dashboard bucket"):
                load_dashboard_snapshot(paths, bucket="Maybe")
            with self.assertRaisesRegex(ValueError, "unsupported dashboard track"):
                load_dashboard_snapshot(paths, track="industry")

    def test_snapshot_empty_initialized_database_succeeds(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = empty_initialized_paths(tmpdir)

            snapshot = load_dashboard_snapshot(
                paths,
                generated_at="2026-05-01T12:00:00Z",
            )

        self.assertEqual(snapshot.dossiers, ())
        self.assertEqual(snapshot.dossier_count, 0)
        self.assertEqual(snapshot.opportunity_count, 0)
        self.assertTrue(snapshot.profile_missing)

    def test_snapshot_rejects_malformed_evidence_json_with_field_name(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = initialized_paths(tmpdir)
            insert_dossier(paths)
            with sqlite3.connect(paths.database_path) as connection:
                connection.execute(
                    "update match_dossiers set precedent_award_links_json = ?",
                    ("not-json",),
                )

            with self.assertRaisesRegex(
                DashboardDataError,
                "precedent_award_links_json",
            ):
                load_dashboard_snapshot(paths)

    def test_snapshot_missing_database_fails_without_creating_database(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = AppPaths.from_repo_root(Path(tmpdir))

            with self.assertRaisesRegex(FileNotFoundError, "Run init-storage"):
                load_dashboard_snapshot(paths)

        self.assertFalse(paths.database_path.exists())
