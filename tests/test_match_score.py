import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from grant_radar.config import AppPaths
from grant_radar.db import initialize_database
from grant_radar.eligibility_seed import seed_default_eligibility_rules
from grant_radar.funding_paths import PATH_MINER_VERSION
from grant_radar.match_score import (
    EligibilityEvaluation,
    assign_bucket,
    build_match_dossier,
    deadline_effort_score,
    evaluate_eligibility,
    funding_path_matches_opportunity,
    historical_precedent_score,
    normalize_tokens,
    official_award_link,
    run_match_dossier_scoring,
    scientific_fit_score,
    strategic_value_score,
)
from grant_radar.models import (
    EligibilityRule,
    FundingPath,
    LiveOpportunity,
    MatchDossier,
    RawRecord,
    ScoreBreakdown,
)
from grant_radar.profiles import profile_from_dict
from grant_radar.repositories import (
    FundingPathRepository,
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


def funding_path(**overrides):
    payload = {
        "path_id": "fp_cns",
        "query_family": "cns_delivery",
        "agency": "NIH",
        "institute_or_division": "NINDS",
        "program": None,
        "mechanism": "R01",
        "opportunity_numbers_json": ("PA-24-001",),
        "study_sections_json": ("BTSS",),
        "program_officers_json": ("Program Officer <po@nih.gov>",),
        "keywords_json": ("nanocapsule", "protein", "delivery", "barrier"),
        "supporting_award_ids_json": ("12345", "67890"),
        "precedent_strength_score": 78.0,
        "path_miner_version": PATH_MINER_VERSION,
        "generated_at": "2026-04-28T12:00:00Z",
    }
    payload.update(overrides)
    return FundingPath(**payload)


class MatchScorePrimitiveTests(unittest.TestCase):
    def test_normalize_tokens_preserves_acronyms_and_removes_stopwords(self):
        tokens = normalize_tokens("NIH R01 protein delivery and the nanocapsule platform")

        self.assertIn("nih", tokens)
        self.assertIn("r01", tokens)
        self.assertIn("protein", tokens)
        self.assertNotIn("the", tokens)

    def test_scientific_fit_scores_profile_overlap(self):
        profile = profile_from_dict(VALID_PROFILE)
        opportunity = live_opportunity(
            title="Protein delivery nanocapsule opportunity",
            synopsis="Blood brain barrier drug delivery for nanomedicine.",
        )

        score, matched_sources, matched_families, negative_matches = scientific_fit_score(
            opportunity, profile
        )

        self.assertGreaterEqual(score, 70.0)
        self.assertIn("deer-wiki/topics/cns-delivery.md", matched_sources)
        self.assertIn("cns_delivery", matched_families)
        self.assertEqual(negative_matches, ())

    def test_funding_path_matching_and_historical_precedent_score(self):
        opportunity = live_opportunity(mechanism="R01")
        paths = [
            funding_path(),
            funding_path(path_id="fp_other", agency="NSF", mechanism="Standard Grant"),
        ]

        self.assertTrue(funding_path_matches_opportunity(paths[0], opportunity))
        self.assertFalse(funding_path_matches_opportunity(paths[1], opportunity))
        score, matched = historical_precedent_score(opportunity, paths)

        self.assertGreaterEqual(score, 70.0)
        self.assertEqual(tuple(path.path_id for path in matched), ("fp_cns",))

    def test_eligibility_evaluation_blocks_apply_now_for_nsf_career(self):
        opportunity = live_opportunity(
            agency="NSF",
            mechanism="CAREER",
            title="NSF CAREER nanomedicine opportunity",
        )
        rule = EligibilityRule(
            rule_id="nsf_career_adjunct_caveat",
            rule_version="2026-04-26",
            track="academic",
            agencies=("NSF",),
            mechanisms=("CAREER",),
            condition="Adjunct appointment.",
            outcome="Block Apply now.",
            severity="block_apply_now",
            official_policy_url="https://www.nsf.gov/funding/early-career-researchers",
            manual_confirmation_required=True,
        )

        evaluation = evaluate_eligibility(opportunity, "academic", [rule])

        self.assertIsInstance(evaluation, EligibilityEvaluation)
        self.assertFalse(evaluation.apply_now_allowed)
        self.assertFalse(evaluation.hard_block)
        self.assertIn(
            "nsf_career_adjunct_caveat@2026-04-26",
            evaluation.applied_rule_versions,
        )
        self.assertGreater(len(evaluation.caveats), 0)

    def test_deadline_effort_scores_closed_and_actionable_windows(self):
        self.assertEqual(deadline_effort_score("2026-04-01", "posted", "2026-04-28"), 0.0)
        self.assertEqual(deadline_effort_score("2026-06-30", "posted", "2026-04-28"), 85.0)
        self.assertEqual(deadline_effort_score(None, "forecasted", "2026-04-28"), 70.0)

    def test_bucket_assignment_respects_blocks_and_thresholds(self):
        weights = DEFAULT_SCORE_WEIGHTS
        strong = ScoreBreakdown(
            scientific_fit_score=90.0,
            historical_precedent_score=80.0,
            eligibility_mechanism_score=85.0,
            strategic_value_score=75.0,
            deadline_effort_score=85.0,
            risk_penalty=0.0,
            confidence_score=85.0,
        )
        blocked = EligibilityEvaluation(
            score=0.0,
            apply_now_allowed=False,
            hard_block=False,
            caveats=("Needs confirmation",),
            applied_rule_versions=("rule@v1",),
        )

        self.assertEqual(assign_bucket(strong, weights, True, False), "Apply now")
        self.assertEqual(assign_bucket(strong, weights, False, False, blocked), "Watch")
        self.assertEqual(assign_bucket(strong, weights, True, True), "Ignore")

    def test_strategic_value_favors_startup_for_sbir_language(self):
        profile = profile_from_dict(VALID_PROFILE)
        opportunity = live_opportunity(
            title="SBIR drug delivery commercialization opportunity",
            synopsis="Small business translational therapeutic platform funding.",
            mechanism="SBIR",
        )

        startup = strategic_value_score(opportunity, profile, "startup", ("cns_delivery",))
        academic = strategic_value_score(opportunity, profile, "academic", ("cns_delivery",))

        self.assertGreater(startup, academic)
        self.assertGreaterEqual(startup, 70.0)


class MatchDossierBuilderTests(unittest.TestCase):
    def test_official_award_link_reconstructs_nih_and_nsf_links(self):
        self.assertEqual(
            official_award_link("NIH", "12345"),
            "https://reporter.nih.gov/search/12345",
        )
        self.assertEqual(
            official_award_link("NSF", "2544091"),
            "https://www.nsf.gov/awardsearch/showAward?AWD_ID=2544091",
        )

    def test_build_match_dossier_creates_apply_now_with_evidence_links(self):
        profile = profile_from_dict(VALID_PROFILE)
        opportunity = live_opportunity()
        raw = raw_record()
        weights = DEFAULT_SCORE_WEIGHTS
        path = funding_path()

        dossier = build_match_dossier(
            opportunity_id=1,
            opportunity=opportunity,
            raw_record=raw,
            profile=profile,
            funding_paths=[path],
            eligibility_rules=[],
            weights=weights,
            track="academic",
            generated_at="2026-04-28T12:00:00Z",
        )

        self.assertEqual(dossier.track, "academic")
        self.assertEqual(dossier.bucket, "Apply now")
        self.assertGreaterEqual(dossier.total_score, 75.0)
        self.assertGreaterEqual(dossier.scientific_fit_score, 65.0)
        self.assertEqual(dossier.official_opportunity_link, opportunity.official_url)
        self.assertEqual(dossier.raw_payload_link, raw.raw_payload_path)
        self.assertEqual(
            dossier.matched_deer_sources_json,
            ("deer-wiki/topics/cns-delivery.md",),
        )
        self.assertEqual(
            dossier.precedent_award_links_json[0],
            "https://reporter.nih.gov/search/12345",
        )
        self.assertEqual(dossier.matched_funding_paths_json[0]["path_id"], "fp_cns")

    def test_build_match_dossier_does_not_claim_profile_match_when_fit_is_zero(self):
        profile = profile_from_dict(VALID_PROFILE)
        opportunity = live_opportunity(
            title="Interfacial engineering",
            synopsis=None,
            agency="NIH",
            mechanism="R01",
        )

        dossier = build_match_dossier(
            opportunity_id=1,
            opportunity=opportunity,
            raw_record=raw_record(),
            profile=profile,
            funding_paths=[funding_path()],
            eligibility_rules=[],
            weights=DEFAULT_SCORE_WEIGHTS,
            track="academic",
            generated_at="2026-04-28T12:00:00Z",
        )

        self.assertEqual(dossier.scientific_fit_score, 0.0)
        self.assertGreater(dossier.historical_precedent_score, 0.0)
        self.assertEqual(
            dossier.why_fit_summary,
            "Historical precedent matched, but no direct profile-term match.",
        )

    def test_build_match_dossier_blocks_nsf_career_from_apply_now(self):
        profile = profile_from_dict(VALID_PROFILE)
        opportunity = live_opportunity(
            agency="NSF",
            mechanism="CAREER",
            title="NSF CAREER protein delivery nanomedicine opportunity",
            synopsis="Blood brain barrier drug delivery platform.",
        )
        rule = EligibilityRule(
            rule_id="nsf_career_adjunct_caveat",
            rule_version="2026-04-26",
            track="academic",
            agencies=("NSF",),
            mechanisms=("CAREER",),
            condition="Adjunct appointment.",
            outcome="Block Apply now unless eligibility is documented.",
            severity="block_apply_now",
            official_policy_url="https://www.nsf.gov/funding/early-career-researchers",
            manual_confirmation_required=True,
        )

        dossier = build_match_dossier(
            opportunity_id=1,
            opportunity=opportunity,
            raw_record=raw_record(),
            profile=profile,
            funding_paths=[funding_path(agency="NSF", mechanism="CAREER")],
            eligibility_rules=[rule],
            weights=DEFAULT_SCORE_WEIGHTS,
            track="academic",
            generated_at="2026-04-28T12:00:00Z",
        )

        self.assertEqual(dossier.bucket, "Watch")
        self.assertIn(
            "nsf_career_adjunct_caveat@2026-04-26",
            dossier.applied_rule_versions_json,
        )
        self.assertGreater(len(dossier.eligibility_caveats_json), 0)

    def test_build_match_dossier_scores_closed_opportunity_ignore(self):
        profile = profile_from_dict(VALID_PROFILE)
        opportunity = live_opportunity(close_date="2026-04-01", status="posted")

        dossier = build_match_dossier(
            opportunity_id=1,
            opportunity=opportunity,
            raw_record=raw_record(),
            profile=profile,
            funding_paths=[funding_path()],
            eligibility_rules=[],
            weights=DEFAULT_SCORE_WEIGHTS,
            track="academic",
            generated_at="2026-04-28T12:00:00Z",
        )

        self.assertEqual(dossier.deadline_effort_score, 0.0)
        self.assertEqual(dossier.bucket, "Ignore")


class MatchScoreRunnerTests(unittest.TestCase):
    def test_runner_requires_profile_before_scoring(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = AppPaths.from_repo_root(Path(tmpdir))
            initialize_database(paths)
            seed_default_score_weights(paths)
            seed_default_eligibility_rules(paths)

            with self.assertRaisesRegex(RuntimeError, "Run profile import"):
                run_match_dossier_scoring(
                    paths,
                    generated_at="2026-04-28T12:00:00Z",
                )

    def test_runner_returns_zero_when_no_live_opportunities_exist(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = initialized_paths(tmpdir)
            summary = run_match_dossier_scoring(
                paths,
                generated_at="2026-04-28T12:00:00Z",
            )

        self.assertEqual(summary.opportunities_seen, 0)
        self.assertEqual(summary.dossiers_written, 0)

    def test_runner_rejects_invalid_generated_at_even_without_opportunities(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = initialized_paths(tmpdir)

            with self.assertRaisesRegex(ValueError, "timestamp must"):
                run_match_dossier_scoring(paths, generated_at="2026-04-28")

    def test_runner_scores_live_opportunity_for_both_tracks(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = initialized_paths(tmpdir)
            insert_live_opportunity(paths)
            FundingPathRepository(paths).upsert(funding_path())

            summary = run_match_dossier_scoring(
                paths,
                generated_at="2026-04-28T12:00:00Z",
            )
            dossiers = MatchDossierRepository(paths).list_all()

        self.assertEqual(summary.opportunities_seen, 1)
        self.assertEqual(summary.tracks_scored, ("academic", "startup"))
        self.assertEqual(summary.dossiers_written, 2)
        self.assertEqual(len(dossiers), 2)
        self.assertEqual({dossier.track for dossier in dossiers}, {"academic", "startup"})

    def test_runner_track_filter_scores_only_requested_track(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = initialized_paths(tmpdir)
            insert_live_opportunity(paths)
            FundingPathRepository(paths).upsert(funding_path())

            summary = run_match_dossier_scoring(
                paths,
                track="academic",
                generated_at="2026-04-28T12:00:00Z",
            )
            dossiers = MatchDossierRepository(paths).list_all()

        self.assertEqual(summary.tracks_scored, ("academic",))
        self.assertEqual(summary.dossiers_written, 1)
        self.assertEqual(dossiers[0].track, "academic")
