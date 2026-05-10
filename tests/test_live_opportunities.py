import dataclasses
import sqlite3
import tempfile
import unittest
from pathlib import Path

from grant_radar.config import AppPaths
from grant_radar.db import initialize_database
from grant_radar.models import LiveOpportunity, OpportunityAlias, OpportunityGroup, RawRecord
from grant_radar.live_opportunities import (
    assign_group_for_opportunity,
    run_live_opportunity_fetch,
)
from grant_radar.profiles import profile_from_dict
from grant_radar.repositories import (
    LiveOpportunityRepository,
    OpportunityGroupRepository,
    RawRecordRepository,
    ResearchProfileRepository,
)
from tests.test_grants_gov import VALID_PROFILE


def sample_raw_record() -> RawRecord:
    return RawRecord(
        source_system="grants_gov",
        source_record_id="123456",
        official_url="https://www.grants.gov/search-results-detail/123456",
        fetched_at="2026-04-27T12:00:00Z",
        retrieval_query='{"keyword":"nanomedicine"}',
        raw_payload_path="raw/grants_gov/aa/item.json",
        parsed_fields_hash="a" * 64,
        parser_version="grants-gov:v1",
        source_status="parsed",
        content_sha256="b" * 64,
    )


def sample_raw_record_for(
    source_record_id: str,
    retrieval_query: str,
    content_hash_character: str,
) -> RawRecord:
    return dataclasses.replace(
        sample_raw_record(),
        source_record_id=source_record_id,
        retrieval_query=retrieval_query,
        raw_payload_path=f"raw/grants_gov/{content_hash_character * 2}/item.json",
        content_sha256=content_hash_character * 64,
    )


def sample_opportunity(raw_record_id: int) -> LiveOpportunity:
    return LiveOpportunity(
        raw_record_id=raw_record_id,
        source_system="grants_gov",
        source_record_id="123456",
        official_url="https://www.grants.gov/search-results-detail/123456",
        title="Toward Translation of Nanotechnology Cancer Interventions",
        synopsis="Supports translational nanotechnology cancer interventions.",
        agency="NIH",
        mechanism="R01",
        applicant_types_json=("Higher Education",),
        eligibility_text="Public and private institutions of higher education are eligible.",
        posted_date="2026-04-20",
        close_date="2026-06-30",
        status="posted",
        parsed_fields_hash="a" * 64,
        parser_version="grants-gov:v1",
        parse_status="parsed",
        parse_notes=None,
    )


class LiveOpportunityStorageTests(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.paths = AppPaths.from_repo_root(Path(self.tmpdir.name))
        initialize_database(self.paths)
        self.raw_id = RawRecordRepository(self.paths).upsert(sample_raw_record())

    def tearDown(self):
        self.tmpdir.cleanup()

    def test_schema_has_grouping_tables(self):
        with sqlite3.connect(self.paths.database_path) as connection:
            rows = connection.execute(
                "select name from sqlite_master where type = 'table'"
            ).fetchall()
        table_names = {row[0] for row in rows}
        self.assertIn("opportunity_groups", table_names)
        self.assertIn("opportunity_aliases", table_names)

    def test_live_opportunity_repository_inserts_current_row(self):
        repository = LiveOpportunityRepository(self.paths)

        opportunity_id = repository.upsert(sample_opportunity(self.raw_id))
        loaded = repository.list_current()

        self.assertGreater(opportunity_id, 0)
        self.assertEqual(len(loaded), 1)
        self.assertEqual(loaded[0].source_record_id, "123456")
        self.assertEqual(loaded[0].applicant_types_json, ("Higher Education",))

    def test_live_opportunity_repository_is_idempotent_for_same_hash(self):
        repository = LiveOpportunityRepository(self.paths)

        first_id = repository.upsert(sample_opportunity(self.raw_id))
        second_id = repository.upsert(sample_opportunity(self.raw_id))

        self.assertEqual(first_id, second_id)
        self.assertEqual(repository.count_current("grants_gov", "123456"), 1)
        self.assertEqual(repository.count_all("grants_gov", "123456"), 1)

    def test_live_opportunity_repository_supersedes_changed_hash(self):
        repository = LiveOpportunityRepository(self.paths)
        repository.upsert(sample_opportunity(self.raw_id))
        changed = dataclasses.replace(
            sample_opportunity(self.raw_id),
            title="Changed title",
            parsed_fields_hash="c" * 64,
        )

        changed_id = repository.upsert(changed)
        loaded = repository.list_current()

        self.assertGreater(changed_id, 0)
        self.assertEqual(repository.count_current("grants_gov", "123456"), 1)
        self.assertEqual(repository.count_all("grants_gov", "123456"), 2)
        self.assertEqual(loaded[0].title, "Changed title")

    def test_live_opportunity_repository_marks_unobserved_query_scope_stale(self):
        repository = LiveOpportunityRepository(self.paths)
        raw_repository = RawRecordRepository(self.paths)
        same_scope_raw_id = raw_repository.upsert(
            sample_raw_record_for(
                "same-scope-old",
                '{"keyword":"nanomedicine","oppStatuses":"forecasted|posted","rows":1,"startRecordNum":0}',
                "c",
            )
        )
        other_scope_raw_id = raw_repository.upsert(
            sample_raw_record_for(
                "other-scope-old",
                '{"keyword":"muscle regeneration","oppStatuses":"forecasted|posted","rows":1,"startRecordNum":0}',
                "d",
            )
        )
        repository.upsert(
            dataclasses.replace(
                sample_opportunity(same_scope_raw_id),
                source_record_id="same-scope-old",
                parsed_fields_hash="c" * 64,
            )
        )
        repository.upsert(
            dataclasses.replace(
                sample_opportunity(other_scope_raw_id),
                source_record_id="other-scope-old",
                parsed_fields_hash="d" * 64,
            )
        )

        stale_count = repository.mark_unobserved_current_stale_by_retrieval_scope(
            "grants_gov",
            {"keyword": "nanomedicine", "oppStatuses": "forecasted|posted"},
            {"same-scope-new"},
        )

        self.assertEqual(stale_count, 1)
        self.assertEqual(repository.count_current("grants_gov", "same-scope-old"), 0)
        self.assertEqual(repository.count_current("grants_gov", "other-scope-old"), 1)

    def test_group_repository_creates_group_and_alias(self):
        opportunity_repository = LiveOpportunityRepository(self.paths)
        opportunity_id = opportunity_repository.upsert(sample_opportunity(self.raw_id))
        group_repository = OpportunityGroupRepository(self.paths)
        group = OpportunityGroup(
            group_id="grp_rfa_ca_26_001",
            canonical_key="number:RFA-CA-26-001",
            canonical_opportunity_number="RFA-CA-26-001",
            agency="NIH",
            title="Toward Translation of Nanotechnology Cancer Interventions",
            status="posted",
        )
        alias = OpportunityAlias(
            group_id=group.group_id,
            live_opportunity_id=opportunity_id,
            source_system="grants_gov",
            source_record_id="123456",
            match_basis="opportunity_number",
            confidence=1.0,
        )

        stored_group_id = group_repository.upsert_group(group)
        group_repository.upsert_alias(alias)
        aliases = group_repository.list_aliases(stored_group_id)

        self.assertEqual(stored_group_id, group.group_id)
        self.assertEqual(len(aliases), 1)
        self.assertEqual(aliases[0].source_system, "grants_gov")
        self.assertEqual(aliases[0].confidence, 1.0)


class OpportunityGroupingIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.paths = AppPaths.from_repo_root(Path(self.tmpdir.name))
        initialize_database(self.paths)
        self.raw_id = RawRecordRepository(self.paths).upsert(sample_raw_record())

    def tearDown(self):
        self.tmpdir.cleanup()

    def test_assign_group_for_opportunity_aliases_duplicate_sources(self):
        opportunity_repository = LiveOpportunityRepository(self.paths)
        first = dataclasses.replace(
            sample_opportunity(self.raw_id),
            source_system="grants_gov",
            source_record_id="123456",
            title="RFA-CA-26-001 Nanotechnology Cancer Interventions",
        )
        second = dataclasses.replace(
            sample_opportunity(self.raw_id),
            source_system="nih_guide",
            source_record_id="RFA-CA-26-001",
            official_url="https://grants.nih.gov/grants/guide/rfa-files/RFA-CA-26-001.html",
            title="RFA-CA-26-001 Nanotechnology Cancer Interventions",
        )
        first_id = opportunity_repository.upsert(first)
        second_id = opportunity_repository.upsert(second)

        first_group = assign_group_for_opportunity(self.paths, first_id, first)
        second_group = assign_group_for_opportunity(self.paths, second_id, second)
        aliases = OpportunityGroupRepository(self.paths).list_aliases(first_group)

        self.assertEqual(first_group, second_group)
        self.assertEqual({alias.live_opportunity_id for alias in aliases}, {first_id, second_id})


class LiveOpportunityRunnerTests(unittest.TestCase):
    def test_runner_rejects_unknown_source_before_network(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = AppPaths.from_repo_root(Path(tmpdir))
            initialize_database(paths)
            ResearchProfileRepository(paths).upsert(profile_from_dict(VALID_PROFILE))

            with self.assertRaises(ValueError) as error:
                run_live_opportunity_fetch(paths, sources=("unknown",), dry_run=True)

            self.assertIn("unknown live opportunity source: unknown", str(error.exception))

    def test_runner_requires_profile_before_source_calls(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = AppPaths.from_repo_root(Path(tmpdir))
            initialize_database(paths)

            with self.assertRaises(Exception) as error:
                run_live_opportunity_fetch(paths, sources=("grants_gov",), dry_run=True)

            self.assertIn("No research profile found", str(error.exception))

    def test_runner_dry_run_reports_selected_sources_without_writes(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = AppPaths.from_repo_root(Path(tmpdir))
            initialize_database(paths)
            ResearchProfileRepository(paths).upsert(profile_from_dict(VALID_PROFILE))

            summary = run_live_opportunity_fetch(
                paths,
                sources=("grants_gov", "nih_guide"),
                dry_run=True,
            )

            self.assertEqual(summary.sources_planned, ("grants_gov", "nih_guide"))
            self.assertEqual(summary.sources_fetched, 0)
            self.assertEqual(summary.items_seen, 0)
            self.assertFalse(paths.raw_dir.exists())
