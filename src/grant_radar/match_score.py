import re
from dataclasses import dataclass
from datetime import UTC, date, datetime

from grant_radar.models import (
    EligibilityRule,
    FundingPath,
    LiveOpportunity,
    ResearchProfile,
    ScoreBreakdown,
    ScoreWeights,
)


SCORING_ENGINE_VERSION = "match_score:v1"
STOPWORDS = {
    "and",
    "are",
    "for",
    "from",
    "may",
    "the",
    "this",
    "that",
    "with",
    "will",
    "your",
    "into",
    "through",
    "using",
    "supports",
    "opportunity",
    "funding",
}
ACADEMIC_AGENCIES = {"nih", "nsf"}
STARTUP_TERMS = {
    "sbir",
    "sttr",
    "seed",
    "startup",
    "small",
    "business",
    "commercialization",
    "translational",
}


@dataclass(frozen=True)
class EligibilityEvaluation:
    score: float
    apply_now_allowed: bool
    hard_block: bool
    caveats: tuple[str, ...]
    applied_rule_versions: tuple[str, ...]


def today_iso() -> str:
    return datetime.now(UTC).date().isoformat()


def clamp_score(value: float) -> float:
    return round(max(0.0, min(100.0, value)), 2)


def normalize_tokens(text: str | None) -> set[str]:
    if not text:
        return set()
    tokens = set()
    for token in re.findall(r"[A-Za-z0-9]+", text.lower()):
        if len(token) < 3 and not any(character.isdigit() for character in token):
            continue
        if token in STOPWORDS:
            continue
        tokens.add(token)
    return tokens


def opportunity_text(opportunity: LiveOpportunity) -> str:
    return " ".join(
        value
        for value in (
            opportunity.title,
            opportunity.synopsis,
            opportunity.eligibility_text,
            opportunity.agency,
            opportunity.mechanism,
        )
        if value
    )


def term_matches_text(term: str, text: str, tokens: set[str]) -> bool:
    normalized = term.strip().lower()
    if not normalized:
        return False
    if normalized in text:
        return True
    term_tokens = normalize_tokens(normalized)
    return bool(term_tokens and term_tokens.issubset(tokens))


def profile_query_terms(profile: ResearchProfile) -> tuple[str, ...]:
    terms = list(profile.topic_terms)
    for family in profile.query_families:
        for key in ("terms", "include_terms", "keywords", "search_terms"):
            value = family.get(key)
            if isinstance(value, list):
                terms.extend(item for item in value if isinstance(item, str))
            elif isinstance(value, str):
                terms.append(value)
    seen = []
    for term in terms:
        cleaned = term.strip()
        if cleaned and cleaned not in seen:
            seen.append(cleaned)
    return tuple(seen)


def scientific_fit_score(
    opportunity: LiveOpportunity,
    profile: ResearchProfile,
) -> tuple[float, tuple[str, ...], tuple[str, ...], tuple[str, ...]]:
    text = opportunity_text(opportunity).lower()
    title_text = opportunity.title.lower()
    tokens = normalize_tokens(text)
    terms = profile_query_terms(profile)
    matched_terms = [term for term in terms if term_matches_text(term, text, tokens)]
    denominator = min(8, max(1, len(terms)))
    overlap_points = min(55.0, 55.0 * len(matched_terms) / denominator)

    matched_families = []
    matched_sources = []
    for family in profile.query_families:
        family_terms = []
        for key in ("terms", "include_terms", "keywords", "search_terms"):
            value = family.get(key)
            if isinstance(value, list):
                family_terms.extend(item for item in value if isinstance(item, str))
            elif isinstance(value, str):
                family_terms.append(value)
        if any(term_matches_text(term, text, tokens) for term in family_terms):
            name = str(family.get("name") or family.get("id") or "query_family")
            matched_families.append(name)
            refs = family.get("source_refs", [])
            if isinstance(refs, list):
                matched_sources.extend(ref for ref in refs if isinstance(ref, str))
    family_points = min(30.0, 15.0 * len(matched_families))

    title_boost = 0.0
    title_tokens = normalize_tokens(title_text)
    for term in terms:
        if term_matches_text(term, title_text, title_tokens):
            title_boost = 15.0
            break
    if title_boost == 0 and matched_terms:
        title_boost = 8.0

    negative_matches = tuple(
        term for term in profile.negative_filters if term_matches_text(term, text, tokens)
    )
    fallback_sources = list(profile.source_refs) if not matched_sources else []
    sources = tuple(sorted(set(matched_sources + fallback_sources)))
    return (
        clamp_score(overlap_points + family_points + title_boost),
        sources,
        tuple(sorted(set(matched_families))),
        negative_matches,
    )


def mechanism_matches(left: str | None, right: str | None) -> bool:
    if not left or not right:
        return False
    left_text = left.lower()
    right_text = right.lower()
    return left_text == right_text or left_text in right_text or right_text in left_text


def funding_path_matches_opportunity(path: FundingPath, opportunity: LiveOpportunity) -> bool:
    agency_match = (path.agency or "").lower() == (opportunity.agency or "").lower()
    if not agency_match:
        return False
    text = opportunity_text(opportunity).lower()
    tokens = normalize_tokens(text)
    if mechanism_matches(path.mechanism, opportunity.mechanism):
        return True
    if any(term_matches_text(keyword, text, tokens) for keyword in path.keywords_json):
        return True
    if path.program and term_matches_text(path.program, text, tokens):
        return True
    return False


def historical_precedent_score(
    opportunity: LiveOpportunity,
    funding_paths: list[FundingPath],
) -> tuple[float, tuple[FundingPath, ...]]:
    matched = tuple(path for path in funding_paths if funding_path_matches_opportunity(path, opportunity))
    if not matched:
        return 0.0, ()
    best = max(path.precedent_strength_score for path in matched)
    count_points = 20.0 if len(matched) >= 4 else 15.0 if len(matched) >= 2 else 10.0
    supporting_count = sum(len(path.supporting_award_ids_json) for path in matched)
    richness = min(20.0, supporting_count * 3.0)
    if any(path.program_officers_json for path in matched):
        richness += 4.0
    if any(path.opportunity_numbers_json or path.study_sections_json for path in matched):
        richness += 4.0
    return clamp_score(min(60.0, best * 0.60) + count_points + min(20.0, richness)), matched


def rule_matches(rule: EligibilityRule, opportunity: LiveOpportunity, track: str) -> bool:
    if rule.track != track:
        return False
    agency = (opportunity.agency or "").lower()
    mechanism = (opportunity.mechanism or "").lower()
    full_text = opportunity_text(opportunity).lower()
    agency_match = any(rule_agency.lower() in agency for rule_agency in rule.agencies)
    mechanism_match = any(
        rule_mechanism.lower() in mechanism or rule_mechanism.lower() in full_text
        for rule_mechanism in rule.mechanisms
    )
    return agency_match and mechanism_match


def base_eligibility_score(opportunity: LiveOpportunity, track: str) -> float:
    agency = (opportunity.agency or "").lower()
    mechanism = (opportunity.mechanism or "").lower()
    text = opportunity_text(opportunity).lower()
    startup_signal = any(term in mechanism or term in text for term in STARTUP_TERMS)
    if track == "academic":
        if agency in ACADEMIC_AGENCIES and not startup_signal:
            return 80.0 if mechanism else 60.0
        if agency in ACADEMIC_AGENCIES:
            return 35.0
        return 25.0
    if startup_signal:
        return 80.0
    if agency in ACADEMIC_AGENCIES:
        return 35.0
    return 25.0


def evaluate_eligibility(
    opportunity: LiveOpportunity,
    track: str,
    rules: list[EligibilityRule],
) -> EligibilityEvaluation:
    score = base_eligibility_score(opportunity, track)
    caveats = []
    applied = []
    apply_now_allowed = True
    hard_block = False
    for rule in rules:
        if not rule_matches(rule, opportunity, track):
            continue
        applied.append(f"{rule.rule_id}@{rule.rule_version}")
        caveats.append(rule.outcome)
        if rule.severity == "hard_block":
            score = 0.0
            hard_block = True
            apply_now_allowed = False
        elif rule.severity == "block_apply_now":
            apply_now_allowed = False
            score = min(score, 55.0)
        elif rule.severity == "caveat":
            score = min(score, 75.0)
    return EligibilityEvaluation(
        score=clamp_score(score),
        apply_now_allowed=apply_now_allowed,
        hard_block=hard_block,
        caveats=tuple(caveats),
        applied_rule_versions=tuple(applied),
    )


def strategic_value_score(
    opportunity: LiveOpportunity,
    profile: ResearchProfile,
    track: str,
    matched_families: tuple[str, ...],
) -> float:
    text = opportunity_text(opportunity).lower()
    agency = (opportunity.agency or "").lower()
    mechanism = (opportunity.mechanism or "").lower()
    startup_signal = any(term in mechanism or term in text for term in STARTUP_TERMS)
    score = 0.0
    if track == "academic" and agency in ACADEMIC_AGENCIES and not startup_signal:
        score += 35
    elif track == "startup" and startup_signal:
        score += 35
    elif agency in ACADEMIC_AGENCIES:
        score += 20
    score += min(25.0, 12.5 * len(matched_families))
    if track == "academic" and agency in {
        item.lower() for item in profile.academic_track.get("agencies", [])
    }:
        score += 20
    if track == "startup" and any(
        item.lower() in mechanism or item.lower() in text
        for item in profile.startup_track.get("mechanisms", [])
    ):
        score += 20
    if any(
        term in text
        for term in (
            "commercialization",
            "platform",
            "translational",
            "clinical",
            "therapeutic",
            "startup",
            "small business",
        )
    ):
        score += 20
    return clamp_score(score)


def parse_iso_date(value: str) -> date:
    return date.fromisoformat(value)


def deadline_effort_score(
    close_date: str | None,
    status: str,
    run_date: str | None = None,
) -> float:
    status_text = status.lower()
    if close_date is None:
        return 70.0 if status_text in ("forecasted", "upcoming") else 55.0
    run = parse_iso_date(run_date or today_iso())
    close = parse_iso_date(close_date)
    days = (close - run).days
    if days < 0 or "closed" in status_text:
        return 0.0
    if days <= 14:
        return 20.0
    if days <= 30:
        return 45.0
    if days <= 90:
        return 85.0
    if days <= 180:
        return 75.0
    return 65.0


def total_score_for(breakdown: ScoreBreakdown, weights: ScoreWeights) -> float:
    return breakdown.total_score(weights)


def assign_bucket(
    breakdown: ScoreBreakdown,
    weights: ScoreWeights,
    apply_now_allowed: bool,
    closed: bool,
    eligibility: EligibilityEvaluation | None = None,
) -> str:
    total = breakdown.total_score(weights)
    if closed or (eligibility is not None and eligibility.hard_block):
        return "Ignore"
    if (
        total >= 75
        and breakdown.scientific_fit_score >= 65
        and breakdown.historical_precedent_score >= 45
        and breakdown.eligibility_mechanism_score >= 65
        and breakdown.deadline_effort_score >= 45
        and breakdown.confidence_score >= 60
        and apply_now_allowed
    ):
        return "Apply now"
    if total >= 45 or breakdown.scientific_fit_score >= 70:
        return "Watch"
    return "Ignore"
