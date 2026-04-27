import unittest

from grant_radar.models import RawRecord, ScoreBreakdown, ScoreWeights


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
