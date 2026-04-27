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
from grant_radar.repositories import ResearchProfileRepository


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


class FakeGrantsGovClient:
    def __init__(self, responses):
        self.responses = list(responses)
        self.requests = []

    def search(self, payload):
        self.requests.append(payload)
        return self.responses.pop(0)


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
