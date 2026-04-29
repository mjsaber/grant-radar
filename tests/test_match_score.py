import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from grant_radar.config import AppPaths
from grant_radar.db import initialize_database
from grant_radar.eligibility_seed import seed_default_eligibility_rules
from grant_radar.models import LiveOpportunity, MatchDossier, RawRecord
from grant_radar.profiles import profile_from_dict
from grant_radar.repositories import (
    LiveOpportunityRepository,
    MatchDossierRepository,
    RawRecordRepository,
    ResearchProfileRepository,
    ScoreWeightRepository,
)
from grant_radar.score_weights_seed import DEFAULT_SCORE_WEIGHTS, seed_default_score_weights


VALID_PROFILE = {
    "profile_id": "deer-profile-test",
    "generated_at": "2026-04-28T12:00:00Z",
    "wiki_commit": "abc123",
    "generator_version": "profile-builder:test",
    "topic_terms": ["nanomedicine", "drug delivery", "protein delivery"],
    "query_families": [
        {
            "name": "cns_delivery",
            "terms": ["blood brain barrier", "protein delivery"],
            "include_terms": ["nanocapsule"],
            "source_refs": ["deer-wiki/topics/cns-delivery.md"],
        }
    ],
    "source_refs": ["deer-wiki/index.md"],
    "embedding_refs": [],
    "academic_track": {"agencies": ["NIH", "NSF"], "pi_eligible": True},
    "startup_track": {"mechanisms": ["SBIR", "STTR"]},
    "eligibility_refs": ["deer-wiki/sources/S15-eligibility-profile.md"],
    "negative_filters": ["NSF CAREER without tenure-track-equivalent documentation"],
}


def initialized_paths(tmpdir):
    paths = AppPaths.from_repo_root(Path(tmpdir))
    initialize_database(paths)
    seed_default_score_weights(paths)
    seed_default_eligibility_rules(paths)
    ResearchProfileRepository(paths).upsert(profile_from_dict(VALID_PROFILE))
    return paths


def stable_hash(payload: dict) -> str:
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(encoded).hexdigest()


def raw_record(**overrides):
    payload = {
        "source_system": "grants_gov",
        "source_record_id": "opp-1",
        "official_url": "https://www.grants.gov/search-results-detail/opp-1",
        "fetched_at": "2026-04-28T12:00:00Z",
        "retrieval_query": json.dumps({"source": "test"}, sort_keys=True),
        "raw_payload_path": ".grant-radar/test/raw/grants_gov/aa/file.json",
        "parsed_fields_hash": "a" * 64,
        "parser_version": "grants_gov:v1",
        "source_status": "parsed",
        "content_sha256": "b" * 64,
    }
    payload.update(overrides)
    return RawRecord(**payload)


def live_opportunity(raw_record_id=1, **overrides):
    payload = {
        "raw_record_id": raw_record_id,
        "source_system": "grants_gov",
        "source_record_id": "opp-1",
        "official_url": "https://www.grants.gov/search-results-detail/opp-1",
        "title": "NIH protein delivery nanomedicine opportunity",
        "synopsis": "Supports blood brain barrier drug delivery and nanocapsule platforms.",
        "agency": "NIH",
        "mechanism": "R01",
        "applicant_types_json": ("Higher Education",),
        "eligibility_text": "Academic institutions may apply.",
        "posted_date": "2026-04-01",
        "close_date": "2026-06-30",
        "status": "posted",
        "parsed_fields_hash": "c" * 64,
        "parser_version": "grants_gov:v1",
        "parse_status": "parsed",
        "parse_notes": None,
    }
    payload.update(overrides)
    return LiveOpportunity(**payload)


def insert_live_opportunity(paths, opportunity=None, raw=None):
    raw = raw or raw_record()
    raw_id = RawRecordRepository(paths).upsert(raw)
    opportunity = opportunity or live_opportunity(raw_record_id=raw_id)
    opportunity = LiveOpportunity(
        raw_record_id=raw_id,
        source_system=opportunity.source_system,
        source_record_id=opportunity.source_record_id,
        official_url=opportunity.official_url,
        title=opportunity.title,
        synopsis=opportunity.synopsis,
        agency=opportunity.agency,
        mechanism=opportunity.mechanism,
        applicant_types_json=opportunity.applicant_types_json,
        eligibility_text=opportunity.eligibility_text,
        posted_date=opportunity.posted_date,
        close_date=opportunity.close_date,
        status=opportunity.status,
        parsed_fields_hash=opportunity.parsed_fields_hash,
        parser_version=opportunity.parser_version,
        parse_status=opportunity.parse_status,
        parse_notes=opportunity.parse_notes,
    )
    opportunity_id = LiveOpportunityRepository(paths).upsert(opportunity)
    return opportunity_id, opportunity, raw


def match_dossier(opportunity_id=1, **overrides):
    payload = {
        "opportunity_id": opportunity_id,
        "profile_id": "deer-profile-test",
        "score_weight_version_id": DEFAULT_SCORE_WEIGHTS.version_id,
        "track": "academic",
        "bucket": "Watch",
        "total_score": 72.5,
        "scientific_fit_score": 80.0,
        "historical_precedent_score": 70.0,
        "eligibility_mechanism_score": 75.0,
        "strategic_value_score": 65.0,
        "deadline_effort_score": 85.0,
        "risk_penalty": 5.0,
        "confidence_score": 80.0,
        "matched_funding_paths_json": ({"path_id": "fp_1"},),
        "matched_deer_sources_json": ("deer-wiki/topics/cns-delivery.md",),
        "precedent_award_links_json": ("https://reporter.nih.gov/search/12345",),
        "official_opportunity_link": "https://www.grants.gov/search-results-detail/opp-1",
        "raw_payload_link": ".grant-radar/test/raw/grants_gov/aa/file.json",
        "applied_rule_versions_json": ("nih_esi_confirm_status@2026-04-26",),
        "scoring_engine_version": "match_score:v1",
        "eligibility_caveats_json": ("Confirm NIH ESI status.",),
        "why_fit_summary": "Matches profile terms and historical NIH precedent.",
        "why_not_summary": "Eligibility requires manual confirmation.",
        "recommended_next_action": "Watch: confirm eligibility and monitor deadline.",
        "generated_at": "2026-04-28T12:00:00Z",
    }
    payload.update(overrides)
    return MatchDossier(**payload)


class MatchDossierRepositoryTests(unittest.TestCase):
    def test_score_weight_repository_reads_active_weights(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = initialized_paths(tmpdir)
            weights = ScoreWeightRepository(paths).get_active()

        self.assertEqual(weights, DEFAULT_SCORE_WEIGHTS)

    def test_live_opportunity_repository_lists_current_with_ids_and_raw(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = initialized_paths(tmpdir)
            opportunity_id, opportunity, raw = insert_live_opportunity(paths)

            loaded = LiveOpportunityRepository(paths).list_current_with_ids_and_raw_records()

        self.assertEqual(len(loaded), 1)
        self.assertEqual(loaded[0][0], opportunity_id)
        self.assertEqual(loaded[0][1], opportunity)
        self.assertEqual(loaded[0][2].raw_payload_path, raw.raw_payload_path)

    def test_match_dossier_repository_upserts_and_sorts_by_module_score(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = initialized_paths(tmpdir)
            first_id, _first, _raw = insert_live_opportunity(paths)
            second_id, _second, _raw2 = insert_live_opportunity(
                paths,
                opportunity=live_opportunity(
                    source_record_id="opp-2",
                    parsed_fields_hash="d" * 64,
                    title="Lower fit opportunity",
                ),
                raw=raw_record(source_record_id="opp-2"),
            )
            repository = MatchDossierRepository(paths)

            repository.upsert(
                match_dossier(first_id, total_score=60.0, scientific_fit_score=95.0)
            )
            repository.upsert(
                match_dossier(second_id, total_score=90.0, scientific_fit_score=40.0)
            )
            repository.upsert(
                match_dossier(first_id, total_score=65.0, scientific_fit_score=98.0)
            )
            by_total = repository.list_all(sort_by="total_score")
            by_fit = repository.list_all(sort_by="scientific_fit_score")

        self.assertEqual(len(by_total), 2)
        self.assertEqual(by_total[0].opportunity_id, second_id)
        self.assertEqual(by_total[1].opportunity_id, first_id)
        self.assertEqual(by_fit[0].opportunity_id, first_id)
        self.assertEqual(by_fit[0].total_score, 65.0)

    def test_match_dossier_rejects_invalid_bucket_and_links(self):
        with self.assertRaises(ValueError):
            match_dossier(bucket="Maybe")
        with self.assertRaises(ValueError):
            match_dossier(official_opportunity_link="not-a-url")
        with self.assertRaises(ValueError):
            match_dossier(generated_at="2026-04-28")
