import sqlite3
import tempfile
import unittest
from pathlib import Path

from grant_radar.config import AppPaths
from grant_radar.db import connect, initialize_database


EXPECTED_TABLES = {
    "raw_records",
    "research_profiles",
    "historical_awards",
    "funding_paths",
    "score_weight_versions",
    "live_opportunities",
    "eligibility_rules",
    "eligibility_rule_agencies",
    "eligibility_rule_mechanisms",
    "match_dossiers",
    "user_labels",
    "feed_status",
    "user_preferences",
}


class DatabaseSchemaTests(unittest.TestCase):
    def test_initialize_database_creates_expected_tables(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = AppPaths.from_repo_root(Path(tmpdir))
            initialize_database(paths)

            with sqlite3.connect(paths.database_path) as connection:
                rows = connection.execute(
                    "select name from sqlite_master where type = 'table'"
                ).fetchall()

        table_names = {row[0] for row in rows}
        self.assertTrue(EXPECTED_TABLES.issubset(table_names))

    def test_connect_enables_foreign_keys(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = AppPaths.from_repo_root(Path(tmpdir))
            initialize_database(paths)

            with connect(paths) as connection:
                foreign_keys = connection.execute("pragma foreign_keys").fetchone()[0]

        self.assertEqual(foreign_keys, 1)

    def test_connect_closes_connection_after_context(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = AppPaths.from_repo_root(Path(tmpdir))
            initialize_database(paths)

            with connect(paths) as connection:
                connection.execute("select 1").fetchone()

            with self.assertRaises(sqlite3.ProgrammingError):
                connection.execute("select 1").fetchone()

    def test_eligibility_rules_preserve_versions(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = AppPaths.from_repo_root(Path(tmpdir))
            initialize_database(paths)

            with connect(paths) as connection:
                connection.execute(
                    """
                    insert into eligibility_rules (
                        rule_id,
                        rule_version,
                        track,
                        condition,
                        outcome,
                        severity,
                        official_policy_url,
                        manual_confirmation_required
                    ) values (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        "nih_esi_confirm_status",
                        "2026-04-26",
                        "academic",
                        "c1",
                        "o1",
                        "caveat",
                        "https://example.org/1",
                        1,
                    ),
                )
                connection.execute(
                    """
                    insert into eligibility_rules (
                        rule_id,
                        rule_version,
                        track,
                        condition,
                        outcome,
                        severity,
                        official_policy_url,
                        manual_confirmation_required
                    ) values (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        "nih_esi_confirm_status",
                        "2026-05-01",
                        "academic",
                        "c2",
                        "o2",
                        "caveat",
                        "https://example.org/2",
                        1,
                    ),
                )
                count = connection.execute(
                    "select count(*) from eligibility_rules where rule_id = ?",
                    ("nih_esi_confirm_status",),
                ).fetchone()[0]

        self.assertEqual(count, 2)

    def test_live_opportunities_preserve_source_drift_snapshots(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = AppPaths.from_repo_root(Path(tmpdir))
            initialize_database(paths)

            with connect(paths) as connection:
                first_raw_id = connection.execute(
                    """
                    insert into raw_records (
                        source_system,
                        source_record_id,
                        official_url,
                        fetched_at,
                        retrieval_query,
                        raw_payload_path,
                        source_status,
                        content_sha256
                    ) values (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        "grants_gov",
                        "opp-1",
                        "https://www.grants.gov/search-results-detail/opp-1",
                        "2026-04-26T12:00:00Z",
                        "agency:NIH",
                        ".grant-radar/raw/grants_gov/aa/hash1.json",
                        "fetched",
                        "a" * 64,
                    ),
                ).lastrowid
                second_raw_id = connection.execute(
                    """
                    insert into raw_records (
                        source_system,
                        source_record_id,
                        official_url,
                        fetched_at,
                        retrieval_query,
                        raw_payload_path,
                        source_status,
                        content_sha256
                    ) values (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        "grants_gov",
                        "opp-1",
                        "https://www.grants.gov/search-results-detail/opp-1",
                        "2026-04-27T12:00:00Z",
                        "agency:NIH",
                        ".grant-radar/raw/grants_gov/bb/hash2.json",
                        "fetched",
                        "b" * 64,
                    ),
                ).lastrowid

                for raw_id, parsed_hash in [
                    (first_raw_id, "hash-v1"),
                    (second_raw_id, "hash-v2"),
                ]:
                    connection.execute(
                        """
                        update live_opportunities
                        set is_current = 0,
                            superseded_at = ?
                        where source_system = ?
                          and source_record_id = ?
                          and is_current = 1
                        """,
                        (
                            "2026-04-27T12:00:00Z",
                            "grants_gov",
                            "opp-1",
                        ),
                    )
                    connection.execute(
                        """
                        insert into live_opportunities (
                            raw_record_id,
                            source_system,
                            source_record_id,
                            official_url,
                            title,
                            agency,
                            status,
                            parsed_fields_hash,
                            parser_version,
                            parse_status,
                            is_current
                        ) values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            raw_id,
                            "grants_gov",
                            "opp-1",
                            "https://www.grants.gov/search-results-detail/opp-1",
                            "Nanomedicine opportunity",
                            "NIH",
                            "open",
                            parsed_hash,
                            "grants_gov:v1",
                            "parsed",
                            1,
                        ),
                    )

                count = connection.execute(
                    """
                    select count(*)
                    from live_opportunities
                    where source_system = ? and source_record_id = ?
                    """,
                    ("grants_gov", "opp-1"),
                ).fetchone()[0]

                current_count = connection.execute(
                    """
                    select count(*)
                    from live_opportunities
                    where source_system = ?
                      and source_record_id = ?
                      and is_current = 1
                    """,
                    ("grants_gov", "opp-1"),
                ).fetchone()[0]

        self.assertEqual(count, 2)
        self.assertEqual(current_count, 1)

    def test_live_opportunities_allow_only_one_current_snapshot(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = AppPaths.from_repo_root(Path(tmpdir))
            initialize_database(paths)

            with connect(paths) as connection:
                first_raw_id = connection.execute(
                    """
                    insert into raw_records (
                        source_system,
                        source_record_id,
                        official_url,
                        fetched_at,
                        retrieval_query,
                        raw_payload_path,
                        source_status,
                        content_sha256
                    ) values (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        "grants_gov",
                        "opp-1",
                        "https://www.grants.gov/search-results-detail/opp-1",
                        "2026-04-26T12:00:00Z",
                        "agency:NIH",
                        ".grant-radar/raw/grants_gov/aa/hash1.json",
                        "fetched",
                        "a" * 64,
                    ),
                ).lastrowid
                second_raw_id = connection.execute(
                    """
                    insert into raw_records (
                        source_system,
                        source_record_id,
                        official_url,
                        fetched_at,
                        retrieval_query,
                        raw_payload_path,
                        source_status,
                        content_sha256
                    ) values (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        "grants_gov",
                        "opp-1",
                        "https://www.grants.gov/search-results-detail/opp-1",
                        "2026-04-27T12:00:00Z",
                        "agency:NIH",
                        ".grant-radar/raw/grants_gov/bb/hash2.json",
                        "fetched",
                        "b" * 64,
                    ),
                ).lastrowid
                insert_sql = """
                    insert into live_opportunities (
                        raw_record_id,
                        source_system,
                        source_record_id,
                        official_url,
                        title,
                        status,
                        parsed_fields_hash,
                        parser_version,
                        parse_status
                    ) values (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """
                connection.execute(
                    insert_sql,
                    (
                        first_raw_id,
                        "grants_gov",
                        "opp-1",
                        "https://www.grants.gov/search-results-detail/opp-1",
                        "Nanomedicine opportunity",
                        "open",
                        "hash-v1",
                        "grants_gov:v1",
                        "parsed",
                    ),
                )

                with self.assertRaises(sqlite3.IntegrityError):
                    connection.execute(
                        insert_sql,
                        (
                            second_raw_id,
                            "grants_gov",
                            "opp-1",
                            "https://www.grants.gov/search-results-detail/opp-1",
                            "Nanomedicine opportunity",
                            "open",
                            "hash-v2",
                            "grants_gov:v1",
                            "parsed",
                        ),
                    )

    def test_score_weight_versions_allow_only_one_active_version(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = AppPaths.from_repo_root(Path(tmpdir))
            initialize_database(paths)

            with connect(paths) as connection:
                connection.execute(
                    """
                    insert into score_weight_versions (
                        version_id,
                        scientific_fit_weight,
                        historical_precedent_weight,
                        eligibility_mechanism_weight,
                        strategic_value_weight,
                        deadline_effort_weight,
                        is_active
                    ) values (?, ?, ?, ?, ?, ?, ?)
                    """,
                    ("initial", 0.30, 0.25, 0.20, 0.15, 0.10, 1),
                )

                with self.assertRaises(sqlite3.IntegrityError):
                    connection.execute(
                        """
                        insert into score_weight_versions (
                            version_id,
                            scientific_fit_weight,
                            historical_precedent_weight,
                            eligibility_mechanism_weight,
                            strategic_value_weight,
                            deadline_effort_weight,
                            is_active
                        ) values (?, ?, ?, ?, ?, ?, ?)
                        """,
                        ("alternate", 0.25, 0.25, 0.20, 0.20, 0.10, 1),
                    )
