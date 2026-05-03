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


def sample_response():
    return {
        "errorcode": 0,
        "msg": "success",
        "data": {
            "oppHits": [sample_search_hit()],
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
