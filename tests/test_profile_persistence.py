import tempfile
import unittest
from pathlib import Path

from grant_radar.profiles import load_research_profile_json, profile_from_dict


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
            "source_refs": ["deer-wiki/topics/cns-delivery.md"],
        }
    ],
    "source_refs": ["deer-wiki/index.md", "deer-wiki/topics/cns-delivery.md"],
    "embedding_refs": [],
    "academic_track": {"agencies": ["NIH", "NSF"], "pi_eligible": True},
    "startup_track": {"mechanisms": ["SBIR", "STTR"]},
    "eligibility_refs": ["deer-wiki/sources/S15-eligibility-profile.md"],
    "negative_filters": ["NSF CAREER without tenure-track-equivalent documentation"],
}


class ResearchProfileModelTests(unittest.TestCase):
    def test_profile_from_dict_validates_and_normalizes_profile(self):
        profile = profile_from_dict(VALID_PROFILE)

        self.assertEqual(profile.profile_id, "deer-profile-2026-04-26")
        self.assertEqual(profile.topic_terms, ("nanocapsule", "CNS delivery"))
        self.assertEqual(profile.source_refs[0], "deer-wiki/index.md")
        self.assertEqual(profile.academic_track["pi_eligible"], True)

    def test_profile_from_dict_requires_required_fields(self):
        payload = dict(VALID_PROFILE)
        del payload["wiki_commit"]

        with self.assertRaises(ValueError) as error:
            profile_from_dict(payload)

        self.assertIn("missing required profile field: wiki_commit", str(error.exception))

    def test_profile_from_dict_rejects_invalid_generated_at(self):
        payload = dict(VALID_PROFILE)
        payload["generated_at"] = "not-a-timestamp"

        with self.assertRaises(ValueError):
            profile_from_dict(payload)

    def test_load_research_profile_json_reads_profile_file(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            profile_path = Path(tmpdir) / "profile.json"
            profile_path.write_text(
                '{"profile_id":"deer-profile-2026-04-26",'
                '"generated_at":"2026-04-26T12:00:00Z",'
                '"wiki_commit":"abc123",'
                '"generator_version":"profile-builder:v1",'
                '"topic_terms":["nanocapsule"],'
                '"query_families":[],'
                '"source_refs":["deer-wiki/index.md"],'
                '"embedding_refs":[],'
                '"academic_track":{},'
                '"startup_track":{},'
                '"eligibility_refs":[],'
                '"negative_filters":[]}',
                encoding="utf-8",
            )

            profile = load_research_profile_json(profile_path)

        self.assertEqual(profile.profile_id, "deer-profile-2026-04-26")
