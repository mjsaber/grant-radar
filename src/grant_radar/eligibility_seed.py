from grant_radar.config import AppPaths
from grant_radar.models import EligibilityRule
from grant_radar.repositories import EligibilityRuleRepository


DEFAULT_ELIGIBILITY_RULES = [
    EligibilityRule(
        rule_id="nih_esi_confirm_status",
        rule_version="2026-04-26",
        track="academic",
        agencies=("NIH",),
        mechanisms=("R01", "R21", "R03", "parent", "NOFO"),
        condition=(
            "Investigator likely falls within ESI window from April 2018 graduation, "
            "but status depends on eRA Commons and prior substantial NIH independent "
            "award history."
        ),
        outcome=(
            "Show ESI caveat and require manual confirmation before using ESI as a "
            "strategic advantage."
        ),
        severity="caveat",
        official_policy_url=(
            "https://grants.nih.gov/policy-and-compliance/policy-topics/"
            "early-stage-investigators"
        ),
        manual_confirmation_required=True,
    ),
    EligibilityRule(
        rule_id="nsf_career_adjunct_caveat",
        rule_version="2026-04-26",
        track="academic",
        agencies=("NSF",),
        mechanisms=("CAREER",),
        condition="Current appointment is UCLA adjunct assistant professor.",
        outcome=(
            "Downgrade NSF CAREER-like opportunities unless tenure-track-equivalent "
            "documentation exists."
        ),
        severity="block_apply_now",
        official_policy_url="https://www.nsf.gov/funding/early-career-researchers",
        manual_confirmation_required=True,
    ),
    EligibilityRule(
        rule_id="sbir_sttr_small_business_check",
        rule_version="2026-04-26",
        track="startup",
        agencies=("NIH", "NSF"),
        mechanisms=("SBIR", "STTR", "Seed Fund"),
        condition=(
            "Startup/SBIR-STTR route requires small-business applicant eligibility "
            "and PI role/employment checks."
        ),
        outcome=(
            "Keep opportunities in Watch until company eligibility and PI role checks "
            "are complete."
        ),
        severity="caveat",
        official_policy_url=(
            "https://seed.nih.gov/small-business-funding/small-business-program-basics/"
            "understanding-sbir-sttr"
        ),
        manual_confirmation_required=True,
    ),
]


def seed_default_eligibility_rules(paths: AppPaths) -> None:
    repository = EligibilityRuleRepository(paths)
    for rule in DEFAULT_ELIGIBILITY_RULES:
        repository.upsert(rule)
