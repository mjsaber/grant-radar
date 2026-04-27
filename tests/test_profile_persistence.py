import tempfile
import unittest
from pathlib import Path

from grant_radar.config import AppPaths
from grant_radar.db import initialize_database
from grant_radar.profiles import (
    ProfileNotFoundError,
    load_research_profile_json,
    profile_from_dict,
    require_research_profile,
)
from grant_radar.repositories import ResearchProfileRepository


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

    def test_profile_from_dict_rejects_non_string_identity_fields(self):
        payload = dict(VALID_PROFILE)
        payload["profile_id"] = 123

        with self.assertRaises(ValueError) as error:
            profile_from_dict(payload)

        self.assertIn("profile_id must be a non-empty string", str(error.exception))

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

    def test_load_research_profile_json_rejects_invalid_json(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            profile_path = Path(tmpdir) / "profile.json"
            profile_path.write_text("{not-json", encoding="utf-8")

            with self.assertRaises(ValueError) as error:
                load_research_profile_json(profile_path)

        self.assertIn("invalid profile JSON", str(error.exception))

    def test_load_research_profile_json_rejects_non_object_payload(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            profile_path = Path(tmpdir) / "profile.json"
            profile_path.write_text("[]", encoding="utf-8")

            with self.assertRaises(ValueError) as error:
                load_research_profile_json(profile_path)

        self.assertIn("profile JSON must be an object", str(error.exception))

    def test_load_research_profile_json_wraps_missing_file(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            profile_path = Path(tmpdir) / "missing.json"

            with self.assertRaises(ValueError) as error:
                load_research_profile_json(profile_path)

        self.assertIn("profile JSON not found", str(error.exception))


class ResearchProfileRepositoryTests(unittest.TestCase):
    def test_repository_upserts_and_reads_profile(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = AppPaths.from_repo_root(Path(tmpdir))
            initialize_database(paths)
            profile = profile_from_dict(VALID_PROFILE)
            repository = ResearchProfileRepository(paths)

            profile_id = repository.upsert(profile)
            loaded = repository.get_by_id(profile_id)

        self.assertEqual(loaded.profile_id, profile.profile_id)
        self.assertEqual(loaded.topic_terms, profile.topic_terms)
        self.assertEqual(loaded.source_refs, profile.source_refs)

    def test_repository_reimport_same_profile_is_idempotent(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = AppPaths.from_repo_root(Path(tmpdir))
            initialize_database(paths)
            profile = profile_from_dict(VALID_PROFILE)
            repository = ResearchProfileRepository(paths)

            first_id = repository.upsert(profile)
            second_id = repository.upsert(profile)

        self.assertEqual(first_id, second_id)

    def test_repository_reimport_same_content_ignores_generated_at_and_profile_id(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = AppPaths.from_repo_root(Path(tmpdir))
            initialize_database(paths)
            repository = ResearchProfileRepository(paths)
            original = profile_from_dict(VALID_PROFILE)
            rerun_payload = dict(VALID_PROFILE)
            rerun_payload["profile_id"] = "rerun-profile-id"
            rerun_payload["generated_at"] = "2026-04-27T12:00:00Z"

            original_id = repository.upsert(original)
            rerun_id = repository.upsert(profile_from_dict(rerun_payload))

        self.assertEqual(original_id, "deer-profile-2026-04-26")
        self.assertEqual(rerun_id, "deer-profile-2026-04-26")

    def test_repository_rejects_changed_profile_for_same_commit_and_generator(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = AppPaths.from_repo_root(Path(tmpdir))
            initialize_database(paths)
            repository = ResearchProfileRepository(paths)
            repository.upsert(profile_from_dict(VALID_PROFILE))
            changed = dict(VALID_PROFILE)
            changed["profile_id"] = "changed-profile"
            changed["topic_terms"] = ["different"]

            with self.assertRaises(ValueError) as error:
                repository.upsert(profile_from_dict(changed))

        self.assertIn("existing research profile differs", str(error.exception))

    def test_get_latest_returns_newest_generated_profile(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = AppPaths.from_repo_root(Path(tmpdir))
            initialize_database(paths)
            repository = ResearchProfileRepository(paths)
            older = dict(VALID_PROFILE)
            older["profile_id"] = "older"
            older["generated_at"] = "2026-04-25T12:00:00Z"
            older["wiki_commit"] = "older-commit"
            newer = dict(VALID_PROFILE)
            newer["profile_id"] = "newer"
            newer["generated_at"] = "2026-04-26T12:00:00Z"
            newer["wiki_commit"] = "newer-commit"

            repository.upsert(profile_from_dict(older))
            repository.upsert(profile_from_dict(newer))
            latest = repository.get_latest()

        self.assertEqual(latest.profile_id, "newer")

    def test_require_research_profile_raises_clear_error_when_missing(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = AppPaths.from_repo_root(Path(tmpdir))
            initialize_database(paths)

            with self.assertRaises(ProfileNotFoundError) as error:
                require_research_profile(paths)

        self.assertIn("Run profile import", str(error.exception))

    def test_require_research_profile_raises_clear_error_when_database_uninitialized(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = AppPaths.from_repo_root(Path(tmpdir))

            with self.assertRaises(ProfileNotFoundError) as error:
                require_research_profile(paths)

        self.assertIn("Run profile import", str(error.exception))

    def test_repository_exists_reports_profile_presence(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = AppPaths.from_repo_root(Path(tmpdir))
            initialize_database(paths)
            repository = ResearchProfileRepository(paths)

            self.assertFalse(repository.exists())
            repository.upsert(profile_from_dict(VALID_PROFILE))

            self.assertTrue(repository.exists())

    def test_require_research_profile_returns_latest_profile(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = AppPaths.from_repo_root(Path(tmpdir))
            initialize_database(paths)
            repository = ResearchProfileRepository(paths)
            repository.upsert(profile_from_dict(VALID_PROFILE))

            profile = require_research_profile(paths)

        self.assertEqual(profile.profile_id, "deer-profile-2026-04-26")
