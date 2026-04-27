import unittest

from grant_radar.models import LiveOpportunity
from grant_radar.opportunity_identity import (
    build_group_id,
    canonical_url_key,
    group_key_for_opportunity,
    normalize_opportunity_number,
    normalize_title,
)


def opportunity(**overrides) -> LiveOpportunity:
    payload = dict(
        raw_record_id=1,
        source_system="nih_guide",
        source_record_id="PAR-26-123",
        official_url="https://grants.nih.gov/grants/guide/pa-files/PAR-26-123.html",
        title="PAR-26-123 Nanomedicine Delivery Program",
        synopsis="Nanomedicine delivery opportunity.",
        agency="NIH",
        mechanism="R01",
        applicant_types_json=(),
        eligibility_text=None,
        posted_date="2026-04-20",
        close_date="2026-06-30",
        status="posted",
        parsed_fields_hash="a" * 64,
        parser_version="nih-guide:v1",
        parse_status="parsed",
        parse_notes=None,
    )
    payload.update(overrides)
    return LiveOpportunity(**payload)


class OpportunityIdentityTests(unittest.TestCase):
    def test_normalize_opportunity_number_extracts_nih_numbers(self):
        self.assertEqual(normalize_opportunity_number("RFA-CA-26-001"), "RFA-CA-26-001")
        self.assertEqual(
            normalize_opportunity_number("pa-files/par-26-123.html"), "PAR-26-123"
        )
        self.assertEqual(
            normalize_opportunity_number("Notice NOT-AG-26-005"), "NOT-AG-26-005"
        )

    def test_normalize_opportunity_number_extracts_nsf_numbers(self):
        self.assertEqual(
            normalize_opportunity_number("NSF 24-608 Safe-OSE"), "NSF 24-608"
        )
        self.assertEqual(normalize_opportunity_number("/pd26-366y"), "PD 26-366Y")

    def test_canonical_url_key_removes_query_and_fragment(self):
        self.assertEqual(
            canonical_url_key("https://www.nsf.gov/funding/opportunities/safe-ose?x=1#top"),
            "url:https://www.nsf.gov/funding/opportunities/safe-ose",
        )

    def test_normalize_title_for_fallback_key(self):
        self.assertEqual(
            normalize_title(" Toward Translation: Nanotechnology Cancer Interventions! "),
            "toward translation nanotechnology cancer interventions",
        )

    def test_group_key_prefers_stable_opportunity_number(self):
        result = group_key_for_opportunity(opportunity())

        self.assertEqual(result.canonical_key, "number:PAR-26-123")
        self.assertEqual(result.canonical_opportunity_number, "PAR-26-123")
        self.assertEqual(result.match_basis, "opportunity_number")
        self.assertEqual(result.confidence, 1.0)

    def test_group_key_uses_url_when_no_number_exists(self):
        result = group_key_for_opportunity(
            opportunity(
                source_system="nih_guide",
                source_record_id="abc",
                official_url="https://example.gov/path/opportunity?utm=x",
                title="Nanomedicine Delivery Program",
            )
        )

        self.assertEqual(result.canonical_key, "url:https://example.gov/path/opportunity")
        self.assertEqual(result.match_basis, "canonical_url")
        self.assertEqual(result.confidence, 0.9)

    def test_grants_gov_group_key_uses_opportunity_number_before_internal_id(self):
        result = group_key_for_opportunity(
            opportunity(
                source_system="grants_gov",
                source_record_id="354058",
                official_url="https://www.grants.gov/search-results-detail/354058",
                title="Generic Federal Translational Program",
                mechanism="O-BJA-2026-001",
            )
        )

        self.assertEqual(result.canonical_key, "source_number:O-BJA-2026-001")
        self.assertEqual(result.match_basis, "source_number")
        self.assertEqual(result.confidence, 0.95)

    def test_group_key_uses_title_close_date_when_url_is_unstable(self):
        result = group_key_for_opportunity(
            opportunity(
                source_record_id="abc",
                official_url="https://example.gov/search?id=abc",
                title="Nanomedicine Delivery Program",
                agency="NIH",
                close_date="2026-06-30",
            ),
            allow_title_fallback=True,
        )

        self.assertEqual(
            result.canonical_key,
            "title:NIH:nanomedicine delivery program:2026-06-30",
        )
        self.assertEqual(result.match_basis, "title_close_date")
        self.assertEqual(result.confidence, 0.7)

    def test_build_group_id_is_deterministic(self):
        self.assertEqual(
            build_group_id("number:PAR-26-123"),
            build_group_id("number:PAR-26-123"),
        )
        self.assertTrue(build_group_id("number:PAR-26-123").startswith("grp_"))
