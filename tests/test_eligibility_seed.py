import tempfile
import unittest
from pathlib import Path

from grant_radar.config import AppPaths
from grant_radar.db import initialize_database
from grant_radar.eligibility_seed import seed_default_eligibility_rules
from grant_radar.models import EligibilityRule
from grant_radar.repositories import EligibilityRuleRepository


class EligibilitySeedTests(unittest.TestCase):
    def test_seed_default_rules_adds_core_caveats(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = AppPaths.from_repo_root(Path(tmpdir))
            initialize_database(paths)

            seed_default_eligibility_rules(paths)
            rules = EligibilityRuleRepository(paths).list_all()

        rule_ids = {rule.rule_id for rule in rules}
        self.assertIn("nih_esi_confirm_status", rule_ids)
        self.assertIn("nsf_career_adjunct_caveat", rule_ids)
        self.assertIn("sbir_sttr_small_business_check", rule_ids)

        nih_rule = next(rule for rule in rules if rule.rule_id == "nih_esi_confirm_status")
        self.assertEqual(nih_rule.rule_version, "2026-04-26")
        self.assertEqual(nih_rule.agencies, ("NIH",))
        self.assertIn("R01", nih_rule.mechanisms)

    def test_repository_preserves_multiple_versions_for_same_rule(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = AppPaths.from_repo_root(Path(tmpdir))
            initialize_database(paths)
            repository = EligibilityRuleRepository(paths)

            repository.upsert(
                EligibilityRule(
                    rule_id="nih_esi_confirm_status",
                    rule_version="2026-04-26",
                    track="academic",
                    agencies=("NIH",),
                    mechanisms=("R01",),
                    condition="first condition",
                    outcome="first outcome",
                    severity="caveat",
                    official_policy_url="https://example.org/first",
                    manual_confirmation_required=True,
                )
            )
            repository.upsert(
                EligibilityRule(
                    rule_id="nih_esi_confirm_status",
                    rule_version="2026-05-01",
                    track="academic",
                    agencies=("NIH",),
                    mechanisms=("R01", "R21"),
                    condition="revised condition",
                    outcome="revised outcome",
                    severity="caveat",
                    official_policy_url="https://example.org/revised",
                    manual_confirmation_required=True,
                )
            )

            versions = {
                rule.rule_version
                for rule in repository.list_all()
                if rule.rule_id == "nih_esi_confirm_status"
            }

        self.assertEqual(versions, {"2026-04-26", "2026-05-01"})

    def test_repository_rejects_rule_content_change_without_version_bump(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = AppPaths.from_repo_root(Path(tmpdir))
            initialize_database(paths)
            repository = EligibilityRuleRepository(paths)
            repository.upsert(
                EligibilityRule(
                    rule_id="nih_esi_confirm_status",
                    rule_version="2026-04-26",
                    track="academic",
                    agencies=("NIH",),
                    mechanisms=("R01",),
                    condition="first condition",
                    outcome="first outcome",
                    severity="caveat",
                    official_policy_url="https://example.org/first",
                    manual_confirmation_required=True,
                )
            )

            with self.assertRaises(ValueError):
                repository.upsert(
                    EligibilityRule(
                        rule_id="nih_esi_confirm_status",
                        rule_version="2026-04-26",
                        track="academic",
                        agencies=("NIH",),
                        mechanisms=("R01",),
                        condition="changed condition",
                        outcome="first outcome",
                        severity="caveat",
                        official_policy_url="https://example.org/first",
                        manual_confirmation_required=True,
                    )
                )
