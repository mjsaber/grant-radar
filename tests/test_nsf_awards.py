import unittest

from grant_radar.nsf_awards import (
    DEFAULT_DATE_START,
    DEFAULT_PRINT_FIELDS,
    NsfAwardsParser,
    NsfAwardsQueryBuilder,
    date_to_nsf,
    official_url_for_award_id,
    parse_iso_date,
    should_exclude_award,
)
from grant_radar.profiles import profile_from_dict


VALID_PROFILE = {
    "profile_id": "deer-profile-test",
    "generated_at": "2026-04-27T12:00:00Z",
    "wiki_commit": "abc123",
    "generator_version": "profile-builder:test",
    "topic_terms": ["nanomedicine", "drug delivery"],
    "query_families": [
        {
            "name": "nanomedicine_translation",
            "terms": ["nanomedicine", "drug delivery"],
            "exclude_terms": ["quantum computing"],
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


class NsfAwardsQueryBuilderTests(unittest.TestCase):
    def test_date_helpers_convert_iso_to_nsf_format(self):
        self.assertEqual(parse_iso_date("2026-04-27").isoformat(), "2026-04-27")
        self.assertEqual(date_to_nsf("2026-04-27"), "04/27/2026")
        self.assertEqual(DEFAULT_DATE_START, "2021-01-01")

    def test_date_helpers_reject_invalid_date(self):
        with self.assertRaises(ValueError) as error:
            parse_iso_date("04/27/2026")

        self.assertIn("date must use YYYY-MM-DD", str(error.exception))

    def test_official_url_for_award_id(self):
        self.assertEqual(
            official_url_for_award_id("2544091"),
            "https://www.nsf.gov/awardsearch/showAward?AWD_ID=2544091",
        )

    def test_query_builder_uses_profile_query_families(self):
        profile = profile_from_dict(VALID_PROFILE)
        builder = NsfAwardsQueryBuilder(
            date_start="2021-01-01",
            date_end="2026-04-27",
            page_size=25,
        )

        planned = builder.build(profile)

        self.assertEqual(len(planned), 1)
        self.assertEqual(planned[0].query_family_name, "nanomedicine_translation")
        self.assertEqual(planned[0].params["keyword"], "nanomedicine OR drug delivery")
        self.assertEqual(planned[0].params["dateStart"], "01/01/2021")
        self.assertEqual(planned[0].params["dateEnd"], "04/27/2026")
        self.assertEqual(planned[0].params["offset"], 0)
        self.assertEqual(
            planned[0].params["printFields"], ",".join(DEFAULT_PRINT_FIELDS)
        )
        self.assertEqual(planned[0].exclude_terms, ("quantum computing",))

    def test_query_builder_falls_back_to_topic_terms(self):
        payload = dict(VALID_PROFILE)
        payload["query_families"] = [{"name": "empty", "terms": []}]
        profile = profile_from_dict(payload)
        builder = NsfAwardsQueryBuilder(
            date_start="2021-01-01",
            date_end="2026-04-27",
            page_size=10,
        )

        planned = builder.build(profile)

        self.assertEqual(len(planned), 1)
        self.assertEqual(planned[0].query_family_name, "topic_terms")
        self.assertEqual(planned[0].params["keyword"], "nanomedicine OR drug delivery")
        self.assertEqual(planned[0].params["offset"], 0)

    def test_query_builder_page_for_sets_offset(self):
        profile = profile_from_dict(VALID_PROFILE)
        builder = NsfAwardsQueryBuilder(
            date_start="2021-01-01",
            date_end="2026-04-27",
            page_size=25,
        )
        planned = builder.build(profile)[0]

        page = builder.page_for(planned, offset=50)

        self.assertEqual(page.params["offset"], 50)
        self.assertEqual(planned.params["offset"], 0)


def sample_award(**overrides):
    payload = {
        "id": "2544091",
        "title": "Nanomedicine Platform for Targeted Drug Delivery",
        "abstractText": "This project develops nanomedicine delivery methods.",
        "agency": "NSF",
        "awardeeName": "University of California Los Angeles",
        "piFirstName": "Jane",
        "piLastName": "Doe",
        "poName": "Program Officer",
        "poEmail": "po@nsf.gov",
        "primaryProgram": "Biomedical Engineering",
        "program": "Engineering Biology and Health",
        "dirAbbr": "ENG",
        "divAbbr": "CBET",
        "startDate": "09/01/2025",
        "expDate": "08/31/2028",
        "fundsObligatedAmt": "681682",
        "estimatedTotalAmt": "681682",
        "transType": "Standard Grant",
    }
    payload.update(overrides)
    return payload


class NsfAwardsParserTests(unittest.TestCase):
    def test_parser_maps_nsf_award_to_historical_award(self):
        parsed = NsfAwardsParser().parse(sample_award(), raw_record_id=12)
        award = parsed.award

        self.assertEqual(award.raw_record_id, 12)
        self.assertEqual(award.source_system, "nsf_awards")
        self.assertEqual(award.source_record_id, "2544091")
        self.assertEqual(
            award.official_url,
            "https://www.nsf.gov/awardsearch/showAward?AWD_ID=2544091",
        )
        self.assertEqual(award.title, "Nanomedicine Platform for Targeted Drug Delivery")
        self.assertEqual(award.agency, "NSF")
        self.assertEqual(award.institute_or_division, "CBET")
        self.assertEqual(award.program, "Biomedical Engineering")
        self.assertEqual(award.mechanism_or_award_type, "Standard Grant")
        self.assertEqual(award.program_officers_json, ("Program Officer <po@nsf.gov>",))
        self.assertEqual(award.pi_names_json, ("Jane Doe",))
        self.assertEqual(award.awardee, "University of California Los Angeles")
        self.assertEqual(award.start_date, "2025-09-01")
        self.assertEqual(award.end_date, "2028-08-31")
        self.assertEqual(award.fiscal_year, 2025)
        self.assertEqual(award.amount, 681682.0)
        self.assertEqual(award.parse_status, "parsed")
        self.assertIsNone(award.parse_notes)

    def test_parser_marks_missing_optional_fields_partial(self):
        parsed = NsfAwardsParser().parse(
            sample_award(
                abstractText="",
                primaryProgram="",
                program="",
                poName="",
                poEmail="",
                fundsObligatedAmt="",
                estimatedTotalAmt="",
            ),
            raw_record_id=1,
        )

        self.assertEqual(parsed.award.parse_status, "partial")
        self.assertIn("abstractText", parsed.award.parse_notes)
        self.assertIsNone(parsed.award.abstract)
        self.assertIsNone(parsed.award.program)
        self.assertEqual(parsed.award.program_officers_json, ())
        self.assertIsNone(parsed.award.amount)

    def test_parser_rejects_missing_id(self):
        with self.assertRaises(ValueError) as error:
            NsfAwardsParser().parse(sample_award(id=""), raw_record_id=1)

        self.assertIn("id is required", str(error.exception))

    def test_parser_rejects_missing_title(self):
        with self.assertRaises(ValueError) as error:
            NsfAwardsParser().parse(sample_award(title=""), raw_record_id=1)

        self.assertIn("title is required", str(error.exception))

    def test_should_exclude_award_matches_title_and_abstract(self):
        self.assertTrue(
            should_exclude_award(
                sample_award(title="Quantum computing platform"),
                ("quantum computing",),
            )
        )
        self.assertTrue(
            should_exclude_award(
                sample_award(abstractText="This work studies agriculture sensors."),
                ("agriculture",),
            )
        )
        self.assertFalse(should_exclude_award(sample_award(), ("quantum computing",)))
