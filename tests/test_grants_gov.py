import tempfile
import unittest
from pathlib import Path

from grant_radar.config import AppPaths
from grant_radar.db import initialize_database
from grant_radar.grants_gov import (
    GrantsGovParser,
    GrantsGovQueryBuilder,
    run_grants_gov_source,
)
from grant_radar.profiles import profile_from_dict
from grant_radar.repositories import LiveOpportunityRepository, ResearchProfileRepository


VALID_PROFILE = {
    "profile_id": "deer-profile-test",
    "generated_at": "2026-04-27T12:00:00Z",
    "wiki_commit": "abc123",
    "generator_version": "profile-builder:test",
    "topic_terms": ["nanomedicine", "drug delivery"],
    "query_families": [
        {
            "name": "nanomedicine_translation",
            "terms": ["nanomedicine", "nanotechnology cancer", "drug delivery"],
            "source_refs": ["deer-wiki/topics/nanocapsule-platform.md"],
        }
    ],
    "source_refs": ["deer-wiki/index.md"],
    "embedding_refs": [],
    "academic_track": {"agencies": ["NIH", "NSF"], "pi_eligible": True},
    "startup_track": {"mechanisms": ["SBIR", "STTR"]},
    "eligibility_refs": ["deer-wiki/sources/S15-eligibility-profile.md"],
    "negative_filters": [],
}


def sample_search_hit():
    return {
        "id": "354058",
        "number": "PAR-26-123",
        "title": "Toward Translation of Nanotechnology Cancer Interventions",
        "agency": "National Institutes of Health",
        "agencyCode": "HHS-NIH11",
        "openDate": "04/20/2026",
        "closeDate": "06/30/2026",
        "oppStatus": "posted",
        "docType": "synopsis",
        "cfdaList": ["93.859"],
    }


def sample_search_hit_with_id(record_id, title):
    hit = sample_search_hit()
    hit["id"] = record_id
    hit["title"] = title
    return hit


def sample_response():
    return {
        "errorcode": 0,
        "msg": "success",
        "data": {
            "oppHits": [sample_search_hit()],
            "hitCount": 1,
        },
    }


def sample_response_with_hit(hit):
    return {
        "errorcode": 0,
        "msg": "success",
        "data": {
            "oppHits": [hit],
            "hitCount": 1,
        },
    }


def sample_synopsis_detail_response():
    return {
        "errorcode": 0,
        "msg": "Webservice Succeeds",
        "data": {
            "id": 354058,
            "opportunityNumber": "PAR-26-123",
            "opportunityTitle": "Toward Translation of Nanotechnology Cancer Interventions",
            "docType": "synopsis",
            "agencyDetails": {
                "agencyName": "National Institutes of Health",
                "agencyCode": "HHS-NIH11",
            },
            "synopsis": {
                "agencyName": "National Institutes of Health",
                "agencyCode": "HHS-NIH11",
                "synopsisDesc": "<p>Supports nanomedicine and drug delivery translation.</p>",
                "postingDate": "Apr 20, 2026 12:00:00 AM EDT",
                "responseDate": "Jun 30, 2026 11:59:59 PM EDT",
                "applicantTypes": [
                    {"id": "20", "description": "Private institutions of higher education"},
                    {"id": "25", "description": "Public and State controlled institutions of higher education"},
                ],
            },
        },
    }


def sample_forecast_detail_response():
    return {
        "errorcode": 0,
        "msg": "Webservice Succeeds",
        "data": {
            "id": 361519,
            "opportunityNumber": "RFA-MH-27-110",
            "opportunityTitle": "Impact of Immunotherapies on CNS Outcomes in People with HIV",
            "docType": "forecast",
            "agencyDetails": {
                "agencyName": "National Institutes of Health",
                "agencyCode": "HHS-NIH11",
            },
            "forecast": {
                "agencyName": "National Institutes of Health",
                "agencyCode": "HHS-NIH11",
                "forecastDesc": "<p>Research on CNS outcomes and antibody immunotherapies.</p>",
                "applicantEligibilityDesc": "<p>Higher education institutions may apply.</p>",
                "postingDate": "Mar 16, 2026 12:00:00 AM EDT",
                "applicantTypes": [
                    {"id": "20", "description": "Private institutions of higher education"},
                ],
            },
        },
    }


class FakeGrantsGovClient:
    def __init__(self, responses, detail_responses=None):
        self.responses = list(responses)
        self.detail_responses = list(detail_responses or [])
        self.requests = []
        self.detail_requests = []

    def search(self, payload):
        self.requests.append(payload)
        return self.responses.pop(0)

    def fetch_opportunity(self, opportunity_id):
        self.detail_requests.append(opportunity_id)
        if not self.detail_responses:
            raise RuntimeError("no detail response configured")
        response = self.detail_responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response


class GrantsGovTests(unittest.TestCase):
    def test_query_builder_uses_profile_query_families(self):
        profile = profile_from_dict(VALID_PROFILE)
        builder = GrantsGovQueryBuilder(page_size=25)

        planned = builder.build(profile)

        self.assertEqual(len(planned), 1)
        self.assertEqual(planned[0].query_family_name, "nanomedicine_translation")
        self.assertIn("nanomedicine", planned[0].payload["keyword"])
        self.assertEqual(planned[0].payload["rows"], 25)
        self.assertEqual(planned[0].payload["oppStatuses"], "forecasted|posted")

    def test_parser_maps_search_hit_to_live_opportunity(self):
        parser = GrantsGovParser()

        parsed = parser.parse_hit(sample_search_hit(), raw_record_id=42)

        self.assertEqual(parsed.source_system, "grants_gov")
        self.assertEqual(parsed.source_record_id, "354058")
        self.assertEqual(
            parsed.title,
            "Toward Translation of Nanotechnology Cancer Interventions",
        )
        self.assertEqual(parsed.agency, "NIH")
        self.assertEqual(parsed.mechanism, "PAR-26-123")
        self.assertEqual(parsed.status, "posted")
        self.assertEqual(parsed.posted_date, "2026-04-20")
        self.assertEqual(parsed.close_date, "2026-06-30")
        self.assertEqual(parsed.parse_status, "partial")
        self.assertEqual(len(parsed.parsed_fields_hash), 64)

    def test_parser_maps_synopsis_detail_to_live_opportunity(self):
        parser = GrantsGovParser()

        parsed = parser.parse_detail(
            sample_synopsis_detail_response(),
            raw_record_id=42,
            fallback_hit=sample_search_hit(),
        )

        self.assertEqual(parsed.source_system, "grants_gov")
        self.assertEqual(parsed.source_record_id, "354058")
        self.assertEqual(parsed.title, "Toward Translation of Nanotechnology Cancer Interventions")
        self.assertEqual(parsed.agency, "NIH")
        self.assertEqual(parsed.mechanism, "PAR-26-123")
        self.assertEqual(parsed.synopsis, "Supports nanomedicine and drug delivery translation.")
        self.assertEqual(
            parsed.applicant_types_json,
            (
                "Private institutions of higher education",
                "Public and State controlled institutions of higher education",
            ),
        )
        self.assertEqual(parsed.posted_date, "2026-04-20")
        self.assertEqual(parsed.close_date, "2026-06-30")
        self.assertEqual(parsed.parse_status, "parsed")
        self.assertIsNone(parsed.parse_notes)

    def test_parser_maps_forecast_detail_to_live_opportunity(self):
        parser = GrantsGovParser()

        parsed = parser.parse_detail(
            sample_forecast_detail_response(),
            raw_record_id=42,
            fallback_hit=sample_search_hit(),
        )

        self.assertEqual(parsed.source_record_id, "361519")
        self.assertEqual(parsed.agency, "NIH")
        self.assertEqual(parsed.mechanism, "RFA-MH-27-110")
        self.assertEqual(
            parsed.synopsis,
            "Research on CNS outcomes and antibody immunotherapies.",
        )
        self.assertEqual(
            parsed.eligibility_text,
            "Higher education institutions may apply.",
        )
        self.assertEqual(
            parsed.applicant_types_json,
            ("Private institutions of higher education",),
        )
        self.assertEqual(parsed.posted_date, "2026-03-16")
        self.assertEqual(parsed.parse_status, "parsed")

    def test_source_runner_stores_raw_opportunity_and_group(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = AppPaths.from_repo_root(Path(tmpdir))
            initialize_database(paths)
            ResearchProfileRepository(paths).upsert(profile_from_dict(VALID_PROFILE))

            summary = run_grants_gov_source(
                paths,
                client=FakeGrantsGovClient([sample_response()]),
                fetched_at="2026-04-27T12:00:00Z",
                max_pages=1,
                page_size=1,
                dry_run=False,
            )

            self.assertEqual(summary.sources_fetched, 1)
            self.assertEqual(summary.items_seen, 1)
            self.assertEqual(summary.raw_records_written, 1)
            self.assertEqual(summary.opportunities_partial, 1)
            self.assertEqual(summary.groups_assigned, 1)
            self.assertTrue(next(paths.raw_dir.rglob("*.json")).exists())

    def test_source_runner_enriches_search_hit_with_detail_payload(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = AppPaths.from_repo_root(Path(tmpdir))
            initialize_database(paths)
            ResearchProfileRepository(paths).upsert(profile_from_dict(VALID_PROFILE))
            client = FakeGrantsGovClient(
                [sample_response()],
                detail_responses=[sample_synopsis_detail_response()],
            )

            summary = run_grants_gov_source(
                paths,
                client=client,
                fetched_at="2026-04-27T12:00:00Z",
                max_pages=1,
                page_size=1,
                dry_run=False,
            )
            raw_payload = next(paths.raw_dir.rglob("*.json")).read_text(encoding="utf-8")

            self.assertEqual(client.detail_requests, ["354058"])
            self.assertEqual(summary.opportunities_parsed, 1)
            self.assertEqual(summary.opportunities_partial, 0)
            self.assertIn("opportunityTitle", raw_payload)
            self.assertIn("synopsisDesc", raw_payload)

    def test_source_runner_falls_back_to_partial_hit_when_detail_fetch_fails(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = AppPaths.from_repo_root(Path(tmpdir))
            initialize_database(paths)
            ResearchProfileRepository(paths).upsert(profile_from_dict(VALID_PROFILE))
            client = FakeGrantsGovClient(
                [sample_response()],
                detail_responses=[RuntimeError("detail unavailable")],
            )

            summary = run_grants_gov_source(
                paths,
                client=client,
                fetched_at="2026-04-27T12:00:00Z",
                max_pages=1,
                page_size=1,
                dry_run=False,
            )
            raw_payload = next(paths.raw_dir.rglob("*.json")).read_text(encoding="utf-8")

            self.assertEqual(client.detail_requests, ["354058"])
            self.assertEqual(summary.opportunities_parsed, 0)
            self.assertEqual(summary.opportunities_partial, 1)
            self.assertEqual(summary.parse_errors, 0)
            self.assertEqual(summary.errors, ())
            opportunity = LiveOpportunityRepository(paths).list_current()[0]
            self.assertIn("detail unavailable", opportunity.parse_notes)
            self.assertIn('"title"', raw_payload)
            self.assertNotIn("opportunityTitle", raw_payload)

    def test_source_runner_marks_unobserved_same_query_records_stale(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = AppPaths.from_repo_root(Path(tmpdir))
            initialize_database(paths)
            ResearchProfileRepository(paths).upsert(profile_from_dict(VALID_PROFILE))

            run_grants_gov_source(
                paths,
                client=FakeGrantsGovClient(
                    [
                        sample_response_with_hit(
                            sample_search_hit_with_id(
                                "111111",
                                "Old nanomedicine result",
                            )
                        )
                    ]
                ),
                fetched_at="2026-04-27T12:00:00Z",
                max_pages=1,
                page_size=1,
                dry_run=False,
            )
            self.assertEqual(
                LiveOpportunityRepository(paths).count_current("grants_gov", "111111"),
                1,
            )

            run_grants_gov_source(
                paths,
                client=FakeGrantsGovClient(
                    [sample_response()],
                    detail_responses=[sample_synopsis_detail_response()],
                ),
                fetched_at="2026-04-28T12:00:00Z",
                max_pages=1,
                page_size=1,
                dry_run=False,
            )

            repository = LiveOpportunityRepository(paths)
            self.assertEqual(repository.count_current("grants_gov", "111111"), 0)
            self.assertEqual(repository.count_current("grants_gov", "354058"), 1)

    def test_source_runner_skips_stale_when_pagination_truncated(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = AppPaths.from_repo_root(Path(tmpdir))
            initialize_database(paths)
            ResearchProfileRepository(paths).upsert(profile_from_dict(VALID_PROFILE))

            run_grants_gov_source(
                paths,
                client=FakeGrantsGovClient(
                    [
                        sample_response_with_hit(
                            sample_search_hit_with_id(
                                "111111",
                                "Old nanomedicine result",
                            )
                        )
                    ]
                ),
                fetched_at="2026-04-27T12:00:00Z",
                max_pages=1,
                page_size=1,
                dry_run=False,
            )
            self.assertEqual(
                LiveOpportunityRepository(paths).count_current("grants_gov", "111111"),
                1,
            )

            truncated_response = {
                "errorcode": 0,
                "msg": "success",
                "data": {
                    "oppHits": [
                        sample_search_hit_with_id("222222", "New page-1 result"),
                    ],
                    "hitCount": 5,
                },
            }
            run_grants_gov_source(
                paths,
                client=FakeGrantsGovClient(
                    [truncated_response],
                    detail_responses=[RuntimeError("detail unavailable")],
                ),
                fetched_at="2026-04-28T12:00:00Z",
                max_pages=1,
                page_size=1,
                dry_run=False,
            )

            repository = LiveOpportunityRepository(paths)
            self.assertEqual(repository.count_current("grants_gov", "111111"), 1)
            self.assertEqual(repository.count_current("grants_gov", "222222"), 1)

    def test_source_runner_skips_stale_when_response_is_empty_without_hit_count(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = AppPaths.from_repo_root(Path(tmpdir))
            initialize_database(paths)
            ResearchProfileRepository(paths).upsert(profile_from_dict(VALID_PROFILE))

            run_grants_gov_source(
                paths,
                client=FakeGrantsGovClient(
                    [
                        sample_response_with_hit(
                            sample_search_hit_with_id(
                                "111111",
                                "Old nanomedicine result",
                            )
                        )
                    ]
                ),
                fetched_at="2026-04-27T12:00:00Z",
                max_pages=1,
                page_size=1,
                dry_run=False,
            )

            error_response = {
                "errorcode": 1,
                "msg": "transient backend failure",
                "data": {"oppHits": []},
            }
            run_grants_gov_source(
                paths,
                client=FakeGrantsGovClient([error_response]),
                fetched_at="2026-04-28T12:00:00Z",
                max_pages=1,
                page_size=1,
                dry_run=False,
            )

            self.assertEqual(
                LiveOpportunityRepository(paths).count_current("grants_gov", "111111"),
                1,
            )

    def test_source_runner_skips_stale_when_error_envelope_reports_zero_hit_count(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = AppPaths.from_repo_root(Path(tmpdir))
            initialize_database(paths)
            ResearchProfileRepository(paths).upsert(profile_from_dict(VALID_PROFILE))

            run_grants_gov_source(
                paths,
                client=FakeGrantsGovClient(
                    [
                        sample_response_with_hit(
                            sample_search_hit_with_id(
                                "111111",
                                "Old nanomedicine result",
                            )
                        )
                    ]
                ),
                fetched_at="2026-04-27T12:00:00Z",
                max_pages=1,
                page_size=1,
                dry_run=False,
            )

            error_with_zero_count = {
                "errorcode": 1,
                "msg": "service degraded",
                "data": {"oppHits": [], "hitCount": 0},
            }
            run_grants_gov_source(
                paths,
                client=FakeGrantsGovClient([error_with_zero_count]),
                fetched_at="2026-04-28T12:00:00Z",
                max_pages=1,
                page_size=1,
                dry_run=False,
            )

            self.assertEqual(
                LiveOpportunityRepository(paths).count_current("grants_gov", "111111"),
                1,
            )

    def test_source_runner_marks_prior_partial_stale_when_detail_remaps_id(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = AppPaths.from_repo_root(Path(tmpdir))
            initialize_database(paths)
            ResearchProfileRepository(paths).upsert(profile_from_dict(VALID_PROFILE))

            hit_id = "999000"
            detail_id = "354058"
            search_hit = sample_search_hit_with_id(hit_id, "Old partial under hit id")
            partial_response = {
                "errorcode": 0,
                "msg": "success",
                "data": {
                    "oppHits": [search_hit],
                    "hitCount": 1,
                },
            }
            run_grants_gov_source(
                paths,
                client=FakeGrantsGovClient(
                    [partial_response],
                    detail_responses=[RuntimeError("detail unavailable")],
                ),
                fetched_at="2026-04-27T12:00:00Z",
                max_pages=1,
                page_size=1,
                dry_run=False,
            )
            self.assertEqual(
                LiveOpportunityRepository(paths).count_current("grants_gov", hit_id),
                1,
            )

            run_grants_gov_source(
                paths,
                client=FakeGrantsGovClient(
                    [partial_response],
                    detail_responses=[sample_synopsis_detail_response()],
                ),
                fetched_at="2026-04-28T12:00:00Z",
                max_pages=1,
                page_size=1,
                dry_run=False,
            )
            repository = LiveOpportunityRepository(paths)
            self.assertEqual(repository.count_current("grants_gov", hit_id), 0)
            self.assertEqual(repository.count_current("grants_gov", detail_id), 1)

    def test_source_runner_treats_parse_error_hit_as_observed(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = AppPaths.from_repo_root(Path(tmpdir))
            initialize_database(paths)
            ResearchProfileRepository(paths).upsert(profile_from_dict(VALID_PROFILE))

            valid_hit = sample_search_hit_with_id("777111", "Valid stored result")
            run_grants_gov_source(
                paths,
                client=FakeGrantsGovClient(
                    [
                        {
                            "errorcode": 0,
                            "msg": "success",
                            "data": {"oppHits": [valid_hit], "hitCount": 1},
                        }
                    ],
                    detail_responses=[RuntimeError("detail unavailable")],
                ),
                fetched_at="2026-04-27T12:00:00Z",
                max_pages=1,
                page_size=1,
                dry_run=False,
            )
            self.assertEqual(
                LiveOpportunityRepository(paths).count_current("grants_gov", "777111"),
                1,
            )

            unparsable_hit = sample_search_hit_with_id("777111", "")
            unparsable_hit.pop("title", None)
            run_grants_gov_source(
                paths,
                client=FakeGrantsGovClient(
                    [
                        {
                            "errorcode": 0,
                            "msg": "success",
                            "data": {"oppHits": [unparsable_hit], "hitCount": 1},
                        }
                    ],
                    detail_responses=[RuntimeError("detail unavailable")],
                ),
                fetched_at="2026-04-28T12:00:00Z",
                max_pages=1,
                page_size=1,
                dry_run=False,
            )
            self.assertEqual(
                LiveOpportunityRepository(paths).count_current("grants_gov", "777111"),
                1,
            )

    def test_source_runner_skips_stale_when_empty_page_advertises_more_hits(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = AppPaths.from_repo_root(Path(tmpdir))
            initialize_database(paths)
            ResearchProfileRepository(paths).upsert(profile_from_dict(VALID_PROFILE))

            run_grants_gov_source(
                paths,
                client=FakeGrantsGovClient(
                    [
                        sample_response_with_hit(
                            sample_search_hit_with_id("111111", "Old result")
                        )
                    ]
                ),
                fetched_at="2026-04-27T12:00:00Z",
                max_pages=1,
                page_size=1,
                dry_run=False,
            )

            misleading_empty = {
                "errorcode": 0,
                "msg": "success",
                "data": {"oppHits": [], "hitCount": 5},
            }
            run_grants_gov_source(
                paths,
                client=FakeGrantsGovClient([misleading_empty]),
                fetched_at="2026-04-28T12:00:00Z",
                max_pages=1,
                page_size=1,
                dry_run=False,
            )
            self.assertEqual(
                LiveOpportunityRepository(paths).count_current("grants_gov", "111111"),
                1,
            )

    def test_source_runner_marks_stale_on_successful_empty_response_without_hit_count(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = AppPaths.from_repo_root(Path(tmpdir))
            initialize_database(paths)
            ResearchProfileRepository(paths).upsert(profile_from_dict(VALID_PROFILE))

            run_grants_gov_source(
                paths,
                client=FakeGrantsGovClient(
                    [
                        sample_response_with_hit(
                            sample_search_hit_with_id("111111", "Old result")
                        )
                    ]
                ),
                fetched_at="2026-04-27T12:00:00Z",
                max_pages=1,
                page_size=1,
                dry_run=False,
            )
            self.assertEqual(
                LiveOpportunityRepository(paths).count_current("grants_gov", "111111"),
                1,
            )

            empty_success = {
                "errorcode": 0,
                "msg": "success",
                "data": {"oppHits": []},
            }
            run_grants_gov_source(
                paths,
                client=FakeGrantsGovClient([empty_success]),
                fetched_at="2026-04-28T12:00:00Z",
                max_pages=1,
                page_size=1,
                dry_run=False,
            )
            self.assertEqual(
                LiveOpportunityRepository(paths).count_current("grants_gov", "111111"),
                0,
            )

    def test_source_runner_marks_observed_under_detail_resolved_id(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = AppPaths.from_repo_root(Path(tmpdir))
            initialize_database(paths)
            ResearchProfileRepository(paths).upsert(profile_from_dict(VALID_PROFILE))

            hit_id = "999000"
            detail_id = "354058"
            search_hit = sample_search_hit_with_id(hit_id, "Hit-side identifier")
            detail_response = sample_synopsis_detail_response()

            response_with_mismatching_ids = {
                "errorcode": 0,
                "msg": "success",
                "data": {
                    "oppHits": [search_hit],
                    "hitCount": 1,
                },
            }
            run_grants_gov_source(
                paths,
                client=FakeGrantsGovClient(
                    [response_with_mismatching_ids],
                    detail_responses=[detail_response],
                ),
                fetched_at="2026-04-28T12:00:00Z",
                max_pages=1,
                page_size=1,
                dry_run=False,
            )

            repository = LiveOpportunityRepository(paths)
            self.assertEqual(repository.count_current("grants_gov", detail_id), 1)

    def test_source_runner_skips_stale_when_short_page_advertises_more_hits(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = AppPaths.from_repo_root(Path(tmpdir))
            initialize_database(paths)
            ResearchProfileRepository(paths).upsert(profile_from_dict(VALID_PROFILE))

            run_grants_gov_source(
                paths,
                client=FakeGrantsGovClient(
                    [
                        sample_response_with_hit(
                            sample_search_hit_with_id(
                                "111111",
                                "Old nanomedicine result",
                            )
                        )
                    ]
                ),
                fetched_at="2026-04-27T12:00:00Z",
                max_pages=1,
                page_size=10,
                dry_run=False,
            )
            self.assertEqual(
                LiveOpportunityRepository(paths).count_current("grants_gov", "111111"),
                1,
            )

            short_page_response = {
                "errorcode": 0,
                "msg": "success",
                "data": {
                    "oppHits": [
                        sample_search_hit_with_id("222222", "Page-1 partial result"),
                        sample_search_hit_with_id("333333", "Another partial result"),
                    ],
                    "hitCount": 7,
                },
            }
            run_grants_gov_source(
                paths,
                client=FakeGrantsGovClient(
                    [short_page_response],
                    detail_responses=[
                        RuntimeError("detail unavailable"),
                        RuntimeError("detail unavailable"),
                    ],
                ),
                fetched_at="2026-04-28T12:00:00Z",
                max_pages=1,
                page_size=10,
                dry_run=False,
            )

            repository = LiveOpportunityRepository(paths)
            self.assertEqual(repository.count_current("grants_gov", "111111"), 1)
            self.assertEqual(repository.count_current("grants_gov", "222222"), 1)

    def test_source_runner_dry_run_makes_no_writes_or_client_requests(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = AppPaths.from_repo_root(Path(tmpdir))
            initialize_database(paths)
            ResearchProfileRepository(paths).upsert(profile_from_dict(VALID_PROFILE))
            client = FakeGrantsGovClient([sample_response()])

            summary = run_grants_gov_source(
                paths,
                client=client,
                fetched_at="2026-04-27T12:00:00Z",
                max_pages=1,
                page_size=1,
                dry_run=True,
            )

            self.assertEqual(client.requests, [])
            self.assertEqual(summary.sources_fetched, 0)
            self.assertEqual(summary.items_seen, 0)
            self.assertFalse(paths.raw_dir.exists())
