import unittest

from grant_radar.models import EligibilityRule, RawRecord, ScoreBreakdown, ScoreWeights


class ModelTests(unittest.TestCase):
    def test_score_breakdown_total_uses_supplied_weight_version(self):
        weights = ScoreWeights(
            version_id="initial-2026-04-26",
            scientific_fit_weight=0.30,
            historical_precedent_weight=0.25,
            eligibility_mechanism_weight=0.20,
            strategic_value_weight=0.15,
            deadline_effort_weight=0.10,
        )
        score = ScoreBreakdown(
            scientific_fit_score=90.0,
            historical_precedent_score=80.0,
            eligibility_mechanism_score=70.0,
            strategic_value_score=60.0,
            deadline_effort_score=50.0,
            risk_penalty=5.0,
            confidence_score=75.0,
        )

        self.assertEqual(score.total_score(weights), 70.0)

    def test_score_weights_require_weights_to_sum_to_one(self):
        with self.assertRaises(ValueError):
            ScoreWeights(
                version_id="bad-weights",
                scientific_fit_weight=0.30,
                historical_precedent_weight=0.25,
                eligibility_mechanism_weight=0.20,
                strategic_value_weight=0.15,
                deadline_effort_weight=0.05,
            )

    def test_raw_record_requires_official_url(self):
        record = RawRecord(
            source_system="nih_reporter",
            source_record_id="123",
            official_url="https://reporter.nih.gov/project-details/123",
            fetched_at="2026-04-26T12:00:00Z",
            retrieval_query="nanocapsule",
            raw_payload_path=".grant-radar/raw/nih_reporter/dd/file.json",
            parsed_fields_hash="abc",
            parser_version="nih_reporter:v1",
            source_status="fetched",
            content_sha256="d" * 64,
        )

        self.assertEqual(record.source_system, "nih_reporter")
        self.assertTrue(record.official_url.startswith("https://"))

    def test_raw_record_rejects_invalid_status_and_timestamp(self):
        with self.assertRaises(ValueError):
            RawRecord(
                source_system="nih_reporter",
                source_record_id="123",
                official_url="https://reporter.nih.gov/project-details/123",
                fetched_at="abcTzzzZ",
                retrieval_query="nanocapsule",
                raw_payload_path=".grant-radar/raw/nih_reporter/dd/file.json",
                parsed_fields_hash=None,
                parser_version=None,
                source_status="not-a-status",
                content_sha256="d" * 64,
            )

    def test_eligibility_rule_rejects_empty_match_dimensions(self):
        with self.assertRaises(ValueError):
            EligibilityRule(
                rule_id="nih_esi_confirm_status",
                rule_version="2026-04-26",
                track="academic",
                agencies=(),
                mechanisms=("R01",),
                condition="condition",
                outcome="outcome",
                severity="caveat",
                official_policy_url="https://example.org/policy",
                manual_confirmation_required=True,
            )
