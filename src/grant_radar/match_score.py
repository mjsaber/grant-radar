import re
from dataclasses import dataclass
from datetime import UTC, date, datetime

from grant_radar.config import AppPaths
from grant_radar.models import (
    EligibilityRule,
    FundingPath,
    LiveOpportunity,
    MatchDossier,
    RawRecord,
    ResearchProfile,
    ScoreBreakdown,
    ScoreWeights,
)
from grant_radar.profiles import require_research_profile
from grant_radar.repositories import (
    EligibilityRuleRepository,
    FundingPathRepository,
    LiveOpportunityRepository,
    MatchDossierRepository,
    ScoreWeightRepository,
)
from grant_radar.time_utils import validate_utc_timestamp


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


@dataclass(frozen=True)
class MatchScoreSummary:
    opportunities_seen: int
    tracks_scored: tuple[str, ...]
    dossiers_written: int
    apply_now: int
    watch: int
    ignore: int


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


def official_award_link(agency: str | None, source_record_id: str) -> str | None:
    if not source_record_id or source_record_id.startswith("unknown:"):
        return None
    agency_text = (agency or "").lower()
    if agency_text == "nih":
        return f"https://reporter.nih.gov/search/{source_record_id}"
    if agency_text == "nsf":
        return f"https://www.nsf.gov/awardsearch/showAward?AWD_ID={source_record_id}"
    return None


def matched_path_json(path: FundingPath) -> dict:
    return {
        "path_id": path.path_id,
        "query_family": path.query_family,
        "agency": path.agency,
        "program": path.program,
        "mechanism": path.mechanism,
        "precedent_strength_score": path.precedent_strength_score,
        "supporting_award_ids": list(path.supporting_award_ids_json),
    }


def precedent_links(paths) -> tuple[str, ...]:
    links = []
    for path in paths:
        for award_id in path.supporting_award_ids_json:
            link = official_award_link(path.agency, award_id)
            if link:
                links.append(link)
    return tuple(sorted(set(links)))


def risk_penalty(
    opportunity: LiveOpportunity,
    raw_record: RawRecord,
    matched_paths: tuple[FundingPath, ...],
    eligibility: EligibilityEvaluation,
    negative_matches: tuple[str, ...],
    deadline_score: float,
) -> float:
    penalty = 0.0
    if not opportunity.official_url:
        penalty += 30
    if not raw_record.raw_payload_path:
        penalty += 20
    if opportunity.parse_status == "partial":
        penalty += 8
    if eligibility.caveats:
        penalty += min(20, len(eligibility.caveats) * 5)
    if negative_matches:
        penalty += 20
    if not matched_paths:
        penalty += 10
    if deadline_score == 0:
        penalty += 25
    return round(penalty, 2)


def confidence_score(
    opportunity: LiveOpportunity,
    matched_paths: tuple[FundingPath, ...],
    eligibility: EligibilityEvaluation,
) -> float:
    confidence = 100.0
    if not matched_paths:
        confidence -= 20
    if not opportunity.close_date:
        confidence -= 15
    if not opportunity.mechanism:
        confidence -= 10
    if opportunity.parse_status == "partial":
        confidence -= 10
    if eligibility.caveats:
        confidence -= 20
    return clamp_score(confidence)


def is_closed(opportunity: LiveOpportunity, run_date: str) -> bool:
    if "closed" in opportunity.status.lower():
        return True
    if not opportunity.close_date:
        return False
    return parse_iso_date(opportunity.close_date) < parse_iso_date(run_date)


def recommended_next_action(bucket: str) -> str:
    if bucket == "Apply now":
        return "Apply now: verify source details and start an application plan."
    if bucket == "Watch":
        return "Watch: confirm eligibility, deadline, and reissue status before investing effort."
    return "Ignore: no action unless manual review marks this relevant."


def fit_summary(scientific_score: float, matched_paths: tuple[FundingPath, ...]) -> str:
    has_scientific_fit = scientific_score > 0
    has_historical_precedent = bool(matched_paths)
    if has_scientific_fit and has_historical_precedent:
        return "Matches profile terms and historical precedent."
    if has_scientific_fit:
        return "Matches profile terms; historical precedent is weak or missing."
    if has_historical_precedent:
        return "Historical precedent matched, but no direct profile-term match."
    return "No direct profile-term match; historical precedent is weak or missing."


def build_match_dossier(
    *,
    opportunity_id: int,
    opportunity: LiveOpportunity,
    raw_record: RawRecord,
    profile: ResearchProfile,
    funding_paths: list[FundingPath],
    eligibility_rules: list[EligibilityRule],
    weights: ScoreWeights,
    track: str,
    generated_at: str,
) -> MatchDossier:
    run_date = generated_at[:10]
    scientific, deer_sources, matched_families, negative_matches = scientific_fit_score(
        opportunity, profile
    )
    precedent, matched_paths = historical_precedent_score(opportunity, funding_paths)
    eligibility = evaluate_eligibility(opportunity, track, eligibility_rules)
    strategic = strategic_value_score(opportunity, profile, track, matched_families)
    deadline = deadline_effort_score(opportunity.close_date, opportunity.status, run_date)
    penalty = risk_penalty(
        opportunity,
        raw_record,
        matched_paths,
        eligibility,
        negative_matches,
        deadline,
    )
    confidence = confidence_score(opportunity, matched_paths, eligibility)
    breakdown = ScoreBreakdown(
        scientific_fit_score=scientific,
        historical_precedent_score=precedent,
        eligibility_mechanism_score=eligibility.score,
        strategic_value_score=strategic,
        deadline_effort_score=deadline,
        risk_penalty=penalty,
        confidence_score=confidence,
    )
    closed = is_closed(opportunity, run_date)
    bucket = assign_bucket(
        breakdown,
        weights,
        eligibility.apply_now_allowed,
        closed,
        eligibility,
    )
    if eligibility.caveats:
        deer_sources = tuple(sorted(set((*deer_sources, *profile.eligibility_refs))))
    if not deer_sources:
        deer_sources = tuple(profile.source_refs)
    why_fit = fit_summary(breakdown.scientific_fit_score, matched_paths)
    why_not = "; ".join((*eligibility.caveats, *negative_matches)) or (
        "No deterministic blocker found."
    )
    return MatchDossier(
        opportunity_id=opportunity_id,
        profile_id=profile.profile_id,
        score_weight_version_id=weights.version_id,
        track=track,
        bucket=bucket,
        total_score=breakdown.total_score(weights),
        scientific_fit_score=breakdown.scientific_fit_score,
        historical_precedent_score=breakdown.historical_precedent_score,
        eligibility_mechanism_score=breakdown.eligibility_mechanism_score,
        strategic_value_score=breakdown.strategic_value_score,
        deadline_effort_score=breakdown.deadline_effort_score,
        risk_penalty=breakdown.risk_penalty,
        confidence_score=breakdown.confidence_score,
        matched_funding_paths_json=tuple(matched_path_json(path) for path in matched_paths),
        matched_deer_sources_json=deer_sources,
        precedent_award_links_json=precedent_links(matched_paths),
        official_opportunity_link=opportunity.official_url,
        raw_payload_link=raw_record.raw_payload_path,
        applied_rule_versions_json=eligibility.applied_rule_versions,
        scoring_engine_version=SCORING_ENGINE_VERSION,
        eligibility_caveats_json=eligibility.caveats,
        why_fit_summary=why_fit,
        why_not_summary=why_not,
        recommended_next_action=recommended_next_action(bucket),
        generated_at=generated_at,
    )


def selected_tracks(track: str) -> tuple[str, ...]:
    if track == "all":
        return ("academic", "startup")
    if track in ("academic", "startup"):
        return (track,)
    raise ValueError("track must be academic, startup, or all")


def generated_at_now() -> str:
    return (
        datetime.now(UTC)
        .replace(microsecond=0)
        .isoformat()
        .replace("+00:00", "Z")
    )


def run_match_dossier_scoring(
    paths: AppPaths,
    *,
    track: str = "all",
    generated_at: str | None = None,
    limit: int | None = None,
) -> MatchScoreSummary:
    if limit is not None and limit < 1:
        raise ValueError("limit must be a positive integer")

    run_generated_at = generated_at or generated_at_now()
    validate_utc_timestamp(run_generated_at)
    tracks = selected_tracks(track)
    profile = require_research_profile(paths)
    weights = ScoreWeightRepository(paths).get_active()
    opportunities = LiveOpportunityRepository(paths).list_current_with_ids_and_raw_records()
    if limit is not None:
        opportunities = opportunities[:limit]
    funding_paths = FundingPathRepository(paths).list_all()
    eligibility_rules = EligibilityRuleRepository(paths).list_all()
    repository = MatchDossierRepository(paths)
    bucket_counts = {"Apply now": 0, "Watch": 0, "Ignore": 0}
    dossiers_written = 0

    for opportunity_id, opportunity, raw_record in opportunities:
        if opportunity.parse_status == "parse_error":
            continue
        for selected_track in tracks:
            dossier = build_match_dossier(
                opportunity_id=opportunity_id,
                opportunity=opportunity,
                raw_record=raw_record,
                profile=profile,
                funding_paths=funding_paths,
                eligibility_rules=eligibility_rules,
                weights=weights,
                track=selected_track,
                generated_at=run_generated_at,
            )
            repository.upsert(dossier)
            bucket_counts[dossier.bucket] += 1
            dossiers_written += 1

    return MatchScoreSummary(
        opportunities_seen=len(opportunities),
        tracks_scored=tracks,
        dossiers_written=dossiers_written,
        apply_now=bucket_counts["Apply now"],
        watch=bucket_counts["Watch"],
        ignore=bucket_counts["Ignore"],
    )
