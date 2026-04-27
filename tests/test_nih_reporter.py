import dataclasses
import json
import tempfile
import unittest
from pathlib import Path

from grant_radar.config import AppPaths
from grant_radar.db import connect, initialize_database
from grant_radar.models import RawRecord
from grant_radar.nih_reporter import (
    NihReporterAwardParser,
    NihReporterError,
    NihReporterInvalidJsonError,
    NihReporterPage,
    NihReporterQueryBuilder,
    run_nih_reporter_fetch,
)
from grant_radar.profiles import ProfileNotFoundError, profile_from_dict
from grant_radar.repositories import (
    HistoricalAwardRepository,
    RawRecordRepository,
    ResearchProfileRepository,
)


VALID_PROFILE = {
    "profile_id": "deer-profile-2026-04-26",
    "generated_at": "2026-04-26T12:00:00Z",
    "wiki_commit": "abc123",
    "generator_version": "profile-builder:v1",
    "topic_terms": ["nanocapsule", "CNS delivery"],
    "query_families": [
        {
            "name": "cns_delivery",
            "terms": ["blood brain barrier", "protein delivery"],
            "include_terms": ["nanocapsule"],
            "exclude_terms": ["small molecule"],
            "source_refs": ["deer-wiki/topics/cns-delivery.md"],
        },
        {
            "name": "empty_family",
            "terms": [],
            "source_refs": ["deer-wiki/topics/grant-strategy.md"],
        },
    ],
    "source_refs": ["deer-wiki/index.md", "deer-wiki/topics/cns-delivery.md"],
    "embedding_refs": [],
    "academic_track": {"agencies": ["NIH", "NSF"], "pi_eligible": True},
    "startup_track": {"mechanisms": ["SBIR", "STTR"]},
    "eligibility_refs": ["deer-wiki/sources/S15-eligibility-profile.md"],
    "negative_filters": ["NSF CAREER without tenure-track-equivalent documentation"],
}


def sample_project(**overrides):
    project = {
        "appl_id": 12345,
        "project_num": "1R01NS123456-01",
        "core_project_num": "R01NS123456",
        "project_title": "Nanocapsules for CNS Delivery",
        "abstract_text": "Tests BBB delivery of protein nanocapsules.",
        "fiscal_year": 2024,
        "agency_ic_admin": {"abbreviation": "NINDS", "name": "Neurological Disorders"},
        "activity_code": "R01",
        "funding_mechanism": "Research Project Grant",
        "opportunity_number": "PA-24-001",
        "project_detail_url": "https://reporter.nih.gov/project-details/12345",
        "principal_investigators": [
            {"full_name": "Ada Lovelace"},
            {"first_name": "Grace", "last_name": "Hopper"},
        ],
        "program_officers": [{"full_name": "Program Officer", "email": "po@nih.gov"}],
        "study_section_name": "BTSS",
    }
    project.update(overrides)
    return project


def sample_response(projects=None, total=None):
    projects = [sample_project()] if projects is None else projects
    return {
        "meta": {"total": len(projects) if total is None else total},
        "results": projects,
    }


class FakeClient:
    def __init__(self, responses):
        self.responses = list(responses)
        self.requests = []

    def search(self, payload):
        self.requests.append(payload)
        response = self.responses.pop(0)
        response_bytes = json.dumps(
            response, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")
        return NihReporterPage(payload=response, response_bytes=response_bytes)


class InvalidJsonClient:
    def __init__(self, response_bytes):
        self.response_bytes = response_bytes
        self.requests = []

    def search(self, payload):
        self.requests.append(payload)
        raise NihReporterInvalidJsonError(
            "NIH RePORTER returned invalid JSON", self.response_bytes
        )


class ErrorClient:
    def __init__(self):
        self.requests = []

    def search(self, payload):
        self.requests.append(payload)
        raise NihReporterError("NIH RePORTER request failed: timeout")


def insert_raw_record(paths):
    repository = RawRecordRepository(paths)
    return repository.upsert(
        RawRecord(
            source_system="nih_reporter",
            source_record_id="12345",
            official_url="https://reporter.nih.gov/project-details/12345",
            fetched_at="2026-04-26T12:00:00Z",
            retrieval_query="{}",
            raw_payload_path=".grant-radar/raw/nih_reporter/dd/file.json",
            parsed_fields_hash="a" * 64,
            parser_version="nih_reporter:v1",
            source_status="parsed",
            content_sha256="d" * 64,
        )
    )


class NihReporterQueryBuilderTests(unittest.TestCase):
    def test_query_builder_uses_query_family_terms_and_fiscal_years(self):
        profile = profile_from_dict(VALID_PROFILE)
        builder = NihReporterQueryBuilder(fiscal_years=(2022, 2023), page_size=25)

        planned = builder.build(profile)

        self.assertEqual(len(planned), 1)
        self.assertEqual(planned[0].query_family_name, "cns_delivery")
        self.assertEqual(planned[0].payload["criteria"]["fiscal_years"], [2022, 2023])
        self.assertEqual(planned[0].payload["limit"], 25)
        search_text = planned[0].payload["criteria"]["advanced_text_search"][
            "search_text"
        ]
        self.assertIn("blood brain barrier", search_text)
        self.assertIn("nanocapsule", search_text)
        self.assertIn("ProjectTitle", planned[0].payload["include_fields"])

    def test_query_builder_treats_terms_within_family_as_alternatives(self):
        profile = profile_from_dict(VALID_PROFILE)
        builder = NihReporterQueryBuilder(fiscal_years=(2022,), page_size=25)

        planned = builder.build(profile)

        operator = planned[0].payload["criteria"]["advanced_text_search"]["operator"]
        self.assertEqual(operator, "or")

    def test_query_builder_quotes_multi_word_terms(self):
        profile = profile_from_dict(VALID_PROFILE)
        builder = NihReporterQueryBuilder(fiscal_years=(2022,), page_size=25)

        planned = builder.build(profile)

        search_text = planned[0].payload["criteria"]["advanced_text_search"][
            "search_text"
        ]
        self.assertIn('"blood brain barrier"', search_text)
        self.assertIn('"protein delivery"', search_text)
        self.assertIn("nanocapsule", search_text)


class NihReporterAwardParserTests(unittest.TestCase):
    def test_parser_maps_nih_project_to_historical_award(self):
        parser = NihReporterAwardParser()
        parsed = parser.parse(sample_project(), raw_record_id=42)

        self.assertEqual(parsed.award.raw_record_id, 42)
        self.assertEqual(parsed.award.source_system, "nih_reporter")
        self.assertEqual(parsed.award.source_record_id, "12345")
        self.assertEqual(parsed.award.title, "Nanocapsules for CNS Delivery")
        self.assertEqual(parsed.award.agency, "NIH")
        self.assertEqual(parsed.award.institute_or_division, "NINDS")
        self.assertEqual(parsed.award.mechanism_or_award_type, "R01")
        self.assertEqual(parsed.award.program_officers_json, ("Program Officer <po@nih.gov>",))
        self.assertEqual(parsed.award.pi_names_json, ("Ada Lovelace", "Grace Hopper"))
        self.assertEqual(parsed.award.parse_status, "parsed")
        self.assertEqual(len(parsed.award.parsed_fields_hash), 64)

    def test_parser_falls_back_to_project_number_and_marks_partial(self):
        parser = NihReporterAwardParser()
        parsed = parser.parse(
            sample_project(appl_id=None, project_detail_url=None), raw_record_id=42
        )

        self.assertEqual(parsed.award.source_record_id, "1R01NS123456-01")
        self.assertTrue(parsed.award.official_url.startswith("https://reporter.nih.gov"))
        self.assertEqual(parsed.award.parse_status, "partial")
        self.assertIn("project_detail_url", parsed.award.parse_notes)

    def test_parser_rejects_project_without_title(self):
        parser = NihReporterAwardParser()

        with self.assertRaises(ValueError) as error:
            parser.parse(sample_project(project_title=""), raw_record_id=42)

        self.assertIn("project_title is required", str(error.exception))


class HistoricalAwardRepositoryTests(unittest.TestCase):
    def test_repository_inserts_current_award(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = AppPaths.from_repo_root(Path(tmpdir))
            initialize_database(paths)
            raw_record_id = insert_raw_record(paths)
            award = NihReporterAwardParser().parse(
                sample_project(), raw_record_id=raw_record_id
            ).award
            repository = HistoricalAwardRepository(paths)

            repository.upsert(award)
            loaded = repository.list_current()

        self.assertEqual(len(loaded), 1)
        self.assertEqual(loaded[0].source_record_id, "12345")

    def test_repository_same_hash_is_idempotent(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = AppPaths.from_repo_root(Path(tmpdir))
            initialize_database(paths)
            raw_record_id = insert_raw_record(paths)
            award = NihReporterAwardParser().parse(
                sample_project(), raw_record_id=raw_record_id
            ).award
            repository = HistoricalAwardRepository(paths)

            first_id = repository.upsert(award)
            second_id = repository.upsert(award)
            current_count = repository.count_current("nih_reporter", "12345")

        self.assertEqual(first_id, second_id)
        self.assertEqual(current_count, 1)

    def test_repository_changed_hash_supersedes_current_row(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = AppPaths.from_repo_root(Path(tmpdir))
            initialize_database(paths)
            raw_record_id = insert_raw_record(paths)
            award = NihReporterAwardParser().parse(
                sample_project(), raw_record_id=raw_record_id
            ).award
            repository = HistoricalAwardRepository(paths)

            repository.upsert(award)
            changed = dataclasses.replace(
                award, title="Changed", parsed_fields_hash="b" * 64
            )
            repository.upsert(changed)

            current_count = repository.count_current("nih_reporter", "12345")
            all_count = repository.count_all("nih_reporter", "12345")
            current = repository.list_current()[0]

        self.assertEqual(current_count, 1)
        self.assertEqual(all_count, 2)
        self.assertEqual(current.title, "Changed")


class NihReporterRunnerTests(unittest.TestCase):
    def test_runner_requires_profile_before_network(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = AppPaths.from_repo_root(Path(tmpdir))
            initialize_database(paths)
            client = FakeClient([sample_response()])

            with self.assertRaises(ProfileNotFoundError):
                run_nih_reporter_fetch(
                    paths,
                    client=client,
                    fetched_at="2026-04-26T12:00:00Z",
                    request_delay_seconds=0,
                )

        self.assertEqual(client.requests, [])

    def test_runner_stores_raw_payload_and_award(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = AppPaths.from_repo_root(Path(tmpdir))
            initialize_database(paths)
            ResearchProfileRepository(paths).upsert(profile_from_dict(VALID_PROFILE))

            summary = run_nih_reporter_fetch(
                paths,
                client=FakeClient([sample_response()]),
                fetched_at="2026-04-26T12:00:00Z",
                max_pages=1,
                request_delay_seconds=0,
            )

            with connect(paths) as connection:
                raw_count = connection.execute("select count(*) from raw_records").fetchone()[
                    0
                ]
                award_count = connection.execute(
                    "select count(*) from historical_awards"
                ).fetchone()[0]
                raw_path = Path(
                    connection.execute(
                        "select raw_payload_path from raw_records"
                    ).fetchone()[0]
                )
                raw_exists = (Path(tmpdir) / raw_path).exists()

        self.assertEqual(summary.awards_parsed, 1)
        self.assertEqual(summary.raw_records_written, 1)
        self.assertEqual(raw_count, 1)
        self.assertEqual(award_count, 1)
        self.assertTrue(raw_exists)

    def test_runner_records_exclude_terms_in_retrieval_query(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = AppPaths.from_repo_root(Path(tmpdir))
            initialize_database(paths)
            ResearchProfileRepository(paths).upsert(profile_from_dict(VALID_PROFILE))

            run_nih_reporter_fetch(
                paths,
                client=FakeClient([sample_response()]),
                fetched_at="2026-04-26T12:00:00Z",
                max_pages=1,
                request_delay_seconds=0,
            )

            with connect(paths) as connection:
                retrieval_query = json.loads(
                    connection.execute(
                        "select retrieval_query from raw_records"
                    ).fetchone()[0]
                )

        self.assertEqual(
            retrieval_query["query_family"]["exclude_terms"], ["small molecule"]
        )

    def test_runner_advances_pagination_by_received_project_count(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = AppPaths.from_repo_root(Path(tmpdir))
            initialize_database(paths)
            ResearchProfileRepository(paths).upsert(profile_from_dict(VALID_PROFILE))
            client = FakeClient(
                [
                    sample_response(
                        [sample_project(appl_id=1, project_title="First")], total=3
                    ),
                    sample_response(
                        [
                            sample_project(appl_id=2, project_title="Second"),
                            sample_project(appl_id=3, project_title="Third"),
                        ],
                        total=3,
                    ),
                ]
            )

            summary = run_nih_reporter_fetch(
                paths,
                client=client,
                fetched_at="2026-04-26T12:00:00Z",
                max_pages=2,
                page_size=2,
                request_delay_seconds=0,
            )

        self.assertEqual([request["offset"] for request in client.requests], [0, 1])
        self.assertEqual(summary.projects_seen, 3)

    def test_runner_records_error_without_partial_rows(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = AppPaths.from_repo_root(Path(tmpdir))
            initialize_database(paths)
            ResearchProfileRepository(paths).upsert(profile_from_dict(VALID_PROFILE))

            summary = run_nih_reporter_fetch(
                paths,
                client=ErrorClient(),
                fetched_at="2026-04-26T12:00:00Z",
                max_pages=1,
                request_delay_seconds=0,
            )

            with connect(paths) as connection:
                raw_count = connection.execute("select count(*) from raw_records").fetchone()[
                    0
                ]
                award_count = connection.execute(
                    "select count(*) from historical_awards"
                ).fetchone()[0]

        self.assertEqual(
            summary.errors,
            ("cns_delivery: NIH RePORTER request failed: timeout",),
        )
        self.assertEqual(raw_count, 0)
        self.assertEqual(award_count, 0)

    def test_runner_rejects_zero_max_pages(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = AppPaths.from_repo_root(Path(tmpdir))
            initialize_database(paths)
            ResearchProfileRepository(paths).upsert(profile_from_dict(VALID_PROFILE))

            with self.assertRaises(ValueError) as error:
                run_nih_reporter_fetch(
                    paths,
                    client=FakeClient([sample_response()]),
                    fetched_at="2026-04-26T12:00:00Z",
                    max_pages=0,
                    request_delay_seconds=0,
                )

        self.assertIn("max_pages must be positive", str(error.exception))

    def test_runner_counts_unique_raw_records_when_projects_repeat(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = AppPaths.from_repo_root(Path(tmpdir))
            initialize_database(paths)
            ResearchProfileRepository(paths).upsert(profile_from_dict(VALID_PROFILE))

            summary = run_nih_reporter_fetch(
                paths,
                client=FakeClient([sample_response([sample_project(), sample_project()])]),
                fetched_at="2026-04-26T12:00:00Z",
                max_pages=1,
                request_delay_seconds=0,
            )

            with connect(paths) as connection:
                raw_count = connection.execute("select count(*) from raw_records").fetchone()[
                    0
                ]

        self.assertEqual(summary.projects_seen, 2)
        self.assertEqual(summary.raw_records_written, 1)
        self.assertEqual(raw_count, 1)

    def test_runner_stores_parse_error_raw_record_without_award(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = AppPaths.from_repo_root(Path(tmpdir))
            initialize_database(paths)
            ResearchProfileRepository(paths).upsert(profile_from_dict(VALID_PROFILE))

            summary = run_nih_reporter_fetch(
                paths,
                client=FakeClient([sample_response([sample_project(project_title="")])]),
                fetched_at="2026-04-26T12:00:00Z",
                max_pages=1,
                request_delay_seconds=0,
            )

            with connect(paths) as connection:
                raw_status = connection.execute(
                    "select source_status from raw_records"
                ).fetchone()[0]
                award_count = connection.execute(
                    "select count(*) from historical_awards"
                ).fetchone()[0]

        self.assertEqual(summary.awards_parse_errors, 1)
        self.assertEqual(raw_status, "parse_error")
        self.assertEqual(award_count, 0)

    def test_runner_stores_invalid_json_page_as_diagnostic_raw_record(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = AppPaths.from_repo_root(Path(tmpdir))
            initialize_database(paths)
            ResearchProfileRepository(paths).upsert(profile_from_dict(VALID_PROFILE))

            summary = run_nih_reporter_fetch(
                paths,
                client=InvalidJsonClient(b"{not-json"),
                fetched_at="2026-04-26T12:00:00Z",
                max_pages=1,
                request_delay_seconds=0,
            )

            with connect(paths) as connection:
                row = connection.execute(
                    """
                    select source_record_id, source_status, raw_payload_path
                    from raw_records
                    """
                ).fetchone()
                award_count = connection.execute(
                    "select count(*) from historical_awards"
                ).fetchone()[0]
                raw_bytes = (Path(tmpdir) / Path(row[2])).read_bytes()

        self.assertEqual(summary.errors, ("cns_delivery: NIH RePORTER returned invalid JSON",))
        self.assertTrue(row[0].startswith("page:"))
        self.assertEqual(row[1], "parse_error")
        self.assertEqual(raw_bytes, b"{not-json")
        self.assertEqual(award_count, 0)

    def test_dry_run_makes_no_network_or_database_writes(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = AppPaths.from_repo_root(Path(tmpdir))
            initialize_database(paths)
            ResearchProfileRepository(paths).upsert(profile_from_dict(VALID_PROFILE))
            client = FakeClient([sample_response()])

            summary = run_nih_reporter_fetch(
                paths,
                client=client,
                fetched_at="2026-04-26T12:00:00Z",
                dry_run=True,
                request_delay_seconds=0,
            )

            with connect(paths) as connection:
                raw_count = connection.execute("select count(*) from raw_records").fetchone()[
                    0
                ]

        self.assertEqual(summary.queries_planned, 1)
        self.assertEqual(summary.query_families_skipped, ("empty_family",))
        self.assertEqual(client.requests, [])
        self.assertEqual(raw_count, 0)


if __name__ == "__main__":
    unittest.main()
