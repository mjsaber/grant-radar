# Match and Score Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Generate deterministic, dashboard-ready `match_dossiers` from current live opportunities, mined funding paths, eligibility rules, active score weights, and the imported research profile.

**Architecture:** Add a focused `grant_radar.match_score` module for deterministic matching, module scoring, bucket assignment, evidence assembly, and the scoring runner. Add `MatchDossier` model plus repository helpers for active score weights, live opportunity IDs/raw audit links, and dossier persistence. Add a CLI command that scores in test env only and reports bucket counts.

**Tech Stack:** Python stdlib, `unittest`, SQLite via existing `grant_radar.db.connect`, existing `ResearchProfile`, `LiveOpportunity`, `FundingPath`, `EligibilityRule`, `ScoreWeights`, and `ScoreBreakdown` models.

---

## File Structure

- Create: `src/grant_radar/match_score.py`
  - Owns tokenization, deterministic module scoring, eligibility evaluation, evidence JSON assembly, bucket assignment, and the scoring runner.
- Modify: `src/grant_radar/models.py`
  - Add `MatchDossier` dataclass matching the existing `match_dossiers` schema.
- Modify: `src/grant_radar/repositories.py`
  - Add `ScoreWeightRepository.get_active`.
  - Add `LiveOpportunityRepository.list_current_with_ids_and_raw_records`.
  - Add `MatchDossierRepository.upsert`, `list_all`, `count_all`, and sortable listing.
- Modify: `src/grant_radar/cli.py`
  - Add `match-dossiers score` command with prod guard and summary output.
- Create: `tests/test_match_score.py`
  - Covers model/repository, scoring primitives, dossier building, and runner behavior.
- Modify: `tests/test_cli.py`
  - Covers CLI prod guard and empty scoring run.

## Task 1: MatchDossier Model and Repositories

**Files:**
- Modify: `src/grant_radar/models.py`
- Modify: `src/grant_radar/repositories.py`
- Create: `tests/test_match_score.py`

- [ ] **Step 1: Write failing model/repository tests**

Create `tests/test_match_score.py` with:

```python
import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from grant_radar.config import AppPaths
from grant_radar.db import initialize_database
from grant_radar.eligibility_seed import seed_default_eligibility_rules
from grant_radar.models import LiveOpportunity, MatchDossier, RawRecord
from grant_radar.profiles import profile_from_dict
from grant_radar.repositories import (
    LiveOpportunityRepository,
    MatchDossierRepository,
    RawRecordRepository,
    ResearchProfileRepository,
    ScoreWeightRepository,
)
from grant_radar.score_weights_seed import DEFAULT_SCORE_WEIGHTS, seed_default_score_weights


VALID_PROFILE = {
    "profile_id": "deer-profile-test",
    "generated_at": "2026-04-28T12:00:00Z",
    "wiki_commit": "abc123",
    "generator_version": "profile-builder:test",
    "topic_terms": ["nanomedicine", "drug delivery", "protein delivery"],
    "query_families": [
        {
            "name": "cns_delivery",
            "terms": ["blood brain barrier", "protein delivery"],
            "include_terms": ["nanocapsule"],
            "source_refs": ["deer-wiki/topics/cns-delivery.md"],
        }
    ],
    "source_refs": ["deer-wiki/index.md"],
    "embedding_refs": [],
    "academic_track": {"agencies": ["NIH", "NSF"], "pi_eligible": True},
    "startup_track": {"mechanisms": ["SBIR", "STTR"]},
    "eligibility_refs": ["deer-wiki/sources/S15-eligibility-profile.md"],
    "negative_filters": ["NSF CAREER without tenure-track-equivalent documentation"],
}


def initialized_paths(tmpdir):
    paths = AppPaths.from_repo_root(Path(tmpdir))
    initialize_database(paths)
    seed_default_score_weights(paths)
    seed_default_eligibility_rules(paths)
    ResearchProfileRepository(paths).upsert(profile_from_dict(VALID_PROFILE))
    return paths


def stable_hash(payload: dict) -> str:
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(encoded).hexdigest()


def raw_record(**overrides):
    payload = {
        "source_system": "grants_gov",
        "source_record_id": "opp-1",
        "official_url": "https://www.grants.gov/search-results-detail/opp-1",
        "fetched_at": "2026-04-28T12:00:00Z",
        "retrieval_query": json.dumps({"source": "test"}, sort_keys=True),
        "raw_payload_path": ".grant-radar/test/raw/grants_gov/aa/file.json",
        "parsed_fields_hash": "a" * 64,
        "parser_version": "grants_gov:v1",
        "source_status": "parsed",
        "content_sha256": "b" * 64,
    }
    payload.update(overrides)
    return RawRecord(**payload)


def live_opportunity(raw_record_id=1, **overrides):
    payload = {
        "raw_record_id": raw_record_id,
        "source_system": "grants_gov",
        "source_record_id": "opp-1",
        "official_url": "https://www.grants.gov/search-results-detail/opp-1",
        "title": "NIH protein delivery nanomedicine opportunity",
        "synopsis": "Supports blood brain barrier drug delivery and nanocapsule platforms.",
        "agency": "NIH",
        "mechanism": "R01",
        "applicant_types_json": ("Higher Education",),
        "eligibility_text": "Academic institutions may apply.",
        "posted_date": "2026-04-01",
        "close_date": "2026-06-30",
        "status": "posted",
        "parsed_fields_hash": "c" * 64,
        "parser_version": "grants_gov:v1",
        "parse_status": "parsed",
        "parse_notes": None,
    }
    payload.update(overrides)
    return LiveOpportunity(**payload)


def insert_live_opportunity(paths, opportunity=None, raw=None):
    raw = raw or raw_record()
    raw_id = RawRecordRepository(paths).upsert(raw)
    opportunity = opportunity or live_opportunity(raw_record_id=raw_id)
    opportunity = LiveOpportunity(
        raw_record_id=raw_id,
        source_system=opportunity.source_system,
        source_record_id=opportunity.source_record_id,
        official_url=opportunity.official_url,
        title=opportunity.title,
        synopsis=opportunity.synopsis,
        agency=opportunity.agency,
        mechanism=opportunity.mechanism,
        applicant_types_json=opportunity.applicant_types_json,
        eligibility_text=opportunity.eligibility_text,
        posted_date=opportunity.posted_date,
        close_date=opportunity.close_date,
        status=opportunity.status,
        parsed_fields_hash=opportunity.parsed_fields_hash,
        parser_version=opportunity.parser_version,
        parse_status=opportunity.parse_status,
        parse_notes=opportunity.parse_notes,
    )
    opportunity_id = LiveOpportunityRepository(paths).upsert(opportunity)
    return opportunity_id, opportunity, raw


def match_dossier(opportunity_id=1, **overrides):
    payload = {
        "opportunity_id": opportunity_id,
        "profile_id": "deer-profile-test",
        "score_weight_version_id": DEFAULT_SCORE_WEIGHTS.version_id,
        "track": "academic",
        "bucket": "Watch",
        "total_score": 72.5,
        "scientific_fit_score": 80.0,
        "historical_precedent_score": 70.0,
        "eligibility_mechanism_score": 75.0,
        "strategic_value_score": 65.0,
        "deadline_effort_score": 85.0,
        "risk_penalty": 5.0,
        "confidence_score": 80.0,
        "matched_funding_paths_json": ({"path_id": "fp_1"},),
        "matched_deer_sources_json": ("deer-wiki/topics/cns-delivery.md",),
        "precedent_award_links_json": ("https://reporter.nih.gov/search/12345",),
        "official_opportunity_link": "https://www.grants.gov/search-results-detail/opp-1",
        "raw_payload_link": ".grant-radar/test/raw/grants_gov/aa/file.json",
        "applied_rule_versions_json": ("nih_esi_confirm_status@2026-04-26",),
        "scoring_engine_version": "match_score:v1",
        "eligibility_caveats_json": ("Confirm NIH ESI status.",),
        "why_fit_summary": "Matches profile terms and historical NIH precedent.",
        "why_not_summary": "Eligibility requires manual confirmation.",
        "recommended_next_action": "Watch: confirm eligibility and monitor deadline.",
        "generated_at": "2026-04-28T12:00:00Z",
    }
    payload.update(overrides)
    return MatchDossier(**payload)


class MatchDossierRepositoryTests(unittest.TestCase):
    def test_score_weight_repository_reads_active_weights(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = initialized_paths(tmpdir)
            weights = ScoreWeightRepository(paths).get_active()

        self.assertEqual(weights, DEFAULT_SCORE_WEIGHTS)

    def test_live_opportunity_repository_lists_current_with_ids_and_raw(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = initialized_paths(tmpdir)
            opportunity_id, opportunity, raw = insert_live_opportunity(paths)

            loaded = LiveOpportunityRepository(paths).list_current_with_ids_and_raw_records()

        self.assertEqual(len(loaded), 1)
        self.assertEqual(loaded[0][0], opportunity_id)
        self.assertEqual(loaded[0][1], opportunity)
        self.assertEqual(loaded[0][2].raw_payload_path, raw.raw_payload_path)

    def test_match_dossier_repository_upserts_and_sorts_by_module_score(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = initialized_paths(tmpdir)
            first_id, _first, _raw = insert_live_opportunity(paths)
            second_id, _second, _raw2 = insert_live_opportunity(
                paths,
                opportunity=live_opportunity(
                    source_record_id="opp-2",
                    parsed_fields_hash="d" * 64,
                    title="Lower fit opportunity",
                ),
                raw=raw_record(source_record_id="opp-2"),
            )
            repository = MatchDossierRepository(paths)

            repository.upsert(match_dossier(first_id, total_score=60.0, scientific_fit_score=95.0))
            repository.upsert(match_dossier(second_id, total_score=90.0, scientific_fit_score=40.0))
            repository.upsert(match_dossier(first_id, total_score=65.0, scientific_fit_score=98.0))
            by_total = repository.list_all(sort_by="total_score")
            by_fit = repository.list_all(sort_by="scientific_fit_score")

        self.assertEqual(len(by_total), 2)
        self.assertEqual(by_total[0].opportunity_id, second_id)
        self.assertEqual(by_total[1].opportunity_id, first_id)
        self.assertEqual(by_fit[0].opportunity_id, first_id)
        self.assertEqual(by_fit[0].total_score, 65.0)

    def test_match_dossier_rejects_invalid_bucket_and_links(self):
        with self.assertRaises(ValueError):
            match_dossier(bucket="Maybe")
        with self.assertRaises(ValueError):
            match_dossier(official_opportunity_link="not-a-url")
        with self.assertRaises(ValueError):
            match_dossier(generated_at="2026-04-28")
```

- [ ] **Step 2: Run tests to verify RED**

Run:

```bash
PYTHONPATH=src python3 -m unittest tests.test_match_score.MatchDossierRepositoryTests -v
```

Expected: import error for `MatchDossier`, `MatchDossierRepository`, or `ScoreWeightRepository`.

- [ ] **Step 3: Add `MatchDossier` dataclass**

Modify `src/grant_radar/models.py` after `ScoreBreakdown`:

```python
@dataclass(frozen=True)
class MatchDossier:
    opportunity_id: int
    profile_id: str
    score_weight_version_id: str
    track: Track
    bucket: str
    total_score: float
    scientific_fit_score: float
    historical_precedent_score: float
    eligibility_mechanism_score: float
    strategic_value_score: float
    deadline_effort_score: float
    risk_penalty: float
    confidence_score: float
    matched_funding_paths_json: tuple[Any, ...]
    matched_deer_sources_json: tuple[str, ...]
    precedent_award_links_json: tuple[str, ...]
    official_opportunity_link: str
    raw_payload_link: str
    applied_rule_versions_json: tuple[str, ...]
    scoring_engine_version: str
    eligibility_caveats_json: tuple[str, ...]
    why_fit_summary: str
    why_not_summary: str
    recommended_next_action: str
    generated_at: str

    def __post_init__(self) -> None:
        validate_utc_timestamp(self.generated_at)
        if self.opportunity_id < 1:
            raise ValueError("opportunity_id must be positive")
        if not self.profile_id:
            raise ValueError("profile_id is required")
        if not self.score_weight_version_id:
            raise ValueError("score_weight_version_id is required")
        if self.track not in ("academic", "startup"):
            raise ValueError(f"invalid track: {self.track}")
        if self.bucket not in ("Apply now", "Watch", "Ignore"):
            raise ValueError(f"invalid bucket: {self.bucket}")
        for field_name, value in (
            ("total_score", self.total_score),
            ("scientific_fit_score", self.scientific_fit_score),
            ("historical_precedent_score", self.historical_precedent_score),
            ("eligibility_mechanism_score", self.eligibility_mechanism_score),
            ("strategic_value_score", self.strategic_value_score),
            ("deadline_effort_score", self.deadline_effort_score),
            ("confidence_score", self.confidence_score),
        ):
            if value < 0 or value > 100:
                raise ValueError(f"{field_name} must be between 0 and 100")
        if self.risk_penalty < 0:
            raise ValueError("risk_penalty must be non-negative")
        if not self.official_opportunity_link.startswith(("http://", "https://")):
            raise ValueError("official_opportunity_link must be an HTTP URL")
        if not self.raw_payload_link:
            raise ValueError("raw_payload_link is required")
        if not self.scoring_engine_version:
            raise ValueError("scoring_engine_version is required")
        if not self.why_fit_summary:
            raise ValueError("why_fit_summary is required")
        if not self.why_not_summary:
            raise ValueError("why_not_summary is required")
        if not self.recommended_next_action:
            raise ValueError("recommended_next_action is required")
```

- [ ] **Step 4: Add repository helpers**

Modify model imports in `src/grant_radar/repositories.py`:

```python
    MatchDossier,
    ScoreWeights,
```

Add `ScoreWeightRepository` near other repository classes:

```python
class ScoreWeightRepository:
    def __init__(self, paths: AppPaths):
        self.paths = paths

    def get_active(self) -> ScoreWeights:
        with connect(self.paths) as connection:
            row = connection.execute(
                """
                select
                    version_id,
                    scientific_fit_weight,
                    historical_precedent_weight,
                    eligibility_mechanism_weight,
                    strategic_value_weight,
                    deadline_effort_weight
                from score_weight_versions
                where is_active = 1
                """
            ).fetchone()
        if row is None:
            raise ValueError("No active score weight version found. Run init-storage first.")
        return ScoreWeights(*row)
```

Add to `LiveOpportunityRepository`:

```python
    def list_current_with_ids_and_raw_records(self) -> list[tuple[int, LiveOpportunity, RawRecord]]:
        with connect(self.paths) as connection:
            rows = connection.execute(
                """
                select
                    lo.id,
                    lo.raw_record_id,
                    lo.source_system,
                    lo.source_record_id,
                    lo.official_url,
                    lo.title,
                    lo.synopsis,
                    lo.agency,
                    lo.mechanism,
                    lo.applicant_types_json,
                    lo.eligibility_text,
                    lo.posted_date,
                    lo.close_date,
                    lo.status,
                    lo.parsed_fields_hash,
                    lo.parser_version,
                    lo.parse_status,
                    lo.parse_notes,
                    rr.source_system,
                    rr.source_record_id,
                    rr.official_url,
                    rr.fetched_at,
                    rr.retrieval_query,
                    rr.raw_payload_path,
                    rr.parsed_fields_hash,
                    rr.parser_version,
                    rr.source_status,
                    rr.content_sha256
                from live_opportunities lo
                join raw_records rr on rr.id = lo.raw_record_id
                where lo.is_current = 1
                order by lo.source_system, lo.source_record_id
                """
            ).fetchall()
        return [
            (int(row[0]), live_opportunity_from_row(row[1:18]), RawRecord(*row[18:]))
            for row in rows
        ]
```

Add dossier row conversion and repository after `LiveOpportunityRepository`:

```python
MATCH_DOSSIER_SORT_COLUMNS = {
    "total_score",
    "scientific_fit_score",
    "historical_precedent_score",
    "eligibility_mechanism_score",
    "strategic_value_score",
    "deadline_effort_score",
    "confidence_score",
}


def match_dossier_from_row(row) -> MatchDossier:
    return MatchDossier(
        opportunity_id=row[0],
        profile_id=row[1],
        score_weight_version_id=row[2],
        track=row[3],
        bucket=row[4],
        total_score=row[5],
        scientific_fit_score=row[6],
        historical_precedent_score=row[7],
        eligibility_mechanism_score=row[8],
        strategic_value_score=row[9],
        deadline_effort_score=row[10],
        risk_penalty=row[11],
        confidence_score=row[12],
        matched_funding_paths_json=tuple(json.loads(row[13])),
        matched_deer_sources_json=tuple(json.loads(row[14])),
        precedent_award_links_json=tuple(json.loads(row[15])),
        official_opportunity_link=row[16],
        raw_payload_link=row[17],
        applied_rule_versions_json=tuple(json.loads(row[18])),
        scoring_engine_version=row[19],
        eligibility_caveats_json=tuple(json.loads(row[20])),
        why_fit_summary=row[21],
        why_not_summary=row[22],
        recommended_next_action=row[23],
        generated_at=row[24],
    )


class MatchDossierRepository:
    def __init__(self, paths: AppPaths):
        self.paths = paths

    def upsert(self, dossier: MatchDossier) -> int:
        with connect(self.paths) as connection:
            connection.execute(
                """
                insert into match_dossiers (
                    opportunity_id,
                    profile_id,
                    score_weight_version_id,
                    track,
                    bucket,
                    total_score,
                    scientific_fit_score,
                    historical_precedent_score,
                    eligibility_mechanism_score,
                    strategic_value_score,
                    deadline_effort_score,
                    risk_penalty,
                    confidence_score,
                    matched_funding_paths_json,
                    matched_deer_sources_json,
                    precedent_award_links_json,
                    official_opportunity_link,
                    raw_payload_link,
                    applied_rule_versions_json,
                    scoring_engine_version,
                    eligibility_caveats_json,
                    why_fit_summary,
                    why_not_summary,
                    recommended_next_action,
                    generated_at
                ) values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                on conflict(
                    opportunity_id,
                    track,
                    profile_id,
                    score_weight_version_id,
                    scoring_engine_version,
                    generated_at
                ) do update set
                    bucket = excluded.bucket,
                    total_score = excluded.total_score,
                    scientific_fit_score = excluded.scientific_fit_score,
                    historical_precedent_score = excluded.historical_precedent_score,
                    eligibility_mechanism_score = excluded.eligibility_mechanism_score,
                    strategic_value_score = excluded.strategic_value_score,
                    deadline_effort_score = excluded.deadline_effort_score,
                    risk_penalty = excluded.risk_penalty,
                    confidence_score = excluded.confidence_score,
                    matched_funding_paths_json = excluded.matched_funding_paths_json,
                    matched_deer_sources_json = excluded.matched_deer_sources_json,
                    precedent_award_links_json = excluded.precedent_award_links_json,
                    official_opportunity_link = excluded.official_opportunity_link,
                    raw_payload_link = excluded.raw_payload_link,
                    applied_rule_versions_json = excluded.applied_rule_versions_json,
                    eligibility_caveats_json = excluded.eligibility_caveats_json,
                    why_fit_summary = excluded.why_fit_summary,
                    why_not_summary = excluded.why_not_summary,
                    recommended_next_action = excluded.recommended_next_action
                """,
                (
                    dossier.opportunity_id,
                    dossier.profile_id,
                    dossier.score_weight_version_id,
                    dossier.track,
                    dossier.bucket,
                    dossier.total_score,
                    dossier.scientific_fit_score,
                    dossier.historical_precedent_score,
                    dossier.eligibility_mechanism_score,
                    dossier.strategic_value_score,
                    dossier.deadline_effort_score,
                    dossier.risk_penalty,
                    dossier.confidence_score,
                    json.dumps(list(dossier.matched_funding_paths_json), sort_keys=True),
                    json.dumps(list(dossier.matched_deer_sources_json), sort_keys=True),
                    json.dumps(list(dossier.precedent_award_links_json), sort_keys=True),
                    dossier.official_opportunity_link,
                    dossier.raw_payload_link,
                    json.dumps(list(dossier.applied_rule_versions_json), sort_keys=True),
                    dossier.scoring_engine_version,
                    json.dumps(list(dossier.eligibility_caveats_json), sort_keys=True),
                    dossier.why_fit_summary,
                    dossier.why_not_summary,
                    dossier.recommended_next_action,
                    dossier.generated_at,
                ),
            )
            row = connection.execute(
                """
                select id from match_dossiers
                where opportunity_id = ?
                  and track = ?
                  and profile_id = ?
                  and score_weight_version_id = ?
                  and scoring_engine_version = ?
                  and generated_at = ?
                """,
                (
                    dossier.opportunity_id,
                    dossier.track,
                    dossier.profile_id,
                    dossier.score_weight_version_id,
                    dossier.scoring_engine_version,
                    dossier.generated_at,
                ),
            ).fetchone()
        return int(row[0])

    def list_all(self, sort_by: str = "total_score") -> list[MatchDossier]:
        if sort_by not in MATCH_DOSSIER_SORT_COLUMNS:
            raise ValueError(f"unsupported dossier sort column: {sort_by}")
        with connect(self.paths) as connection:
            rows = connection.execute(
                f"""
                select
                    opportunity_id,
                    profile_id,
                    score_weight_version_id,
                    track,
                    bucket,
                    total_score,
                    scientific_fit_score,
                    historical_precedent_score,
                    eligibility_mechanism_score,
                    strategic_value_score,
                    deadline_effort_score,
                    risk_penalty,
                    confidence_score,
                    matched_funding_paths_json,
                    matched_deer_sources_json,
                    precedent_award_links_json,
                    official_opportunity_link,
                    raw_payload_link,
                    applied_rule_versions_json,
                    scoring_engine_version,
                    eligibility_caveats_json,
                    why_fit_summary,
                    why_not_summary,
                    recommended_next_action,
                    generated_at
                from match_dossiers
                order by {sort_by} desc, total_score desc, opportunity_id asc, track asc
                """
            ).fetchall()
        return [match_dossier_from_row(row) for row in rows]

    def count_all(self) -> int:
        with connect(self.paths) as connection:
            row = connection.execute("select count(*) from match_dossiers").fetchone()
        return int(row[0])
```

- [ ] **Step 5: Run tests to verify GREEN**

Run:

```bash
PYTHONPATH=src python3 -m unittest tests.test_match_score.MatchDossierRepositoryTests -v
```

Expected: all model/repository tests pass.

- [ ] **Step 6: Commit**

```bash
git add src/grant_radar/models.py src/grant_radar/repositories.py tests/test_match_score.py
git commit -m "feat: add match dossier repository"
```

## Task 2: Deterministic Scoring Primitives

**Files:**
- Create: `src/grant_radar/match_score.py`
- Modify: `tests/test_match_score.py`

- [ ] **Step 1: Add failing scoring primitive tests**

Append to `tests/test_match_score.py`:

```python
from grant_radar.funding_paths import PATH_MINER_VERSION
from grant_radar.models import EligibilityRule, FundingPath, ScoreBreakdown
from grant_radar.match_score import (
    SCORING_ENGINE_VERSION,
    EligibilityEvaluation,
    assign_bucket,
    deadline_effort_score,
    evaluate_eligibility,
    funding_path_matches_opportunity,
    historical_precedent_score,
    normalize_tokens,
    scientific_fit_score,
    strategic_value_score,
)


def funding_path(**overrides):
    payload = {
        "path_id": "fp_cns",
        "query_family": "cns_delivery",
        "agency": "NIH",
        "institute_or_division": "NINDS",
        "program": None,
        "mechanism": "R01",
        "opportunity_numbers_json": ("PA-24-001",),
        "study_sections_json": ("BTSS",),
        "program_officers_json": ("Program Officer <po@nih.gov>",),
        "keywords_json": ("nanocapsule", "protein", "delivery", "barrier"),
        "supporting_award_ids_json": ("12345", "67890"),
        "precedent_strength_score": 78.0,
        "path_miner_version": PATH_MINER_VERSION,
        "generated_at": "2026-04-28T12:00:00Z",
    }
    payload.update(overrides)
    return FundingPath(**payload)


class MatchScorePrimitiveTests(unittest.TestCase):
    def test_normalize_tokens_preserves_acronyms_and_removes_stopwords(self):
        tokens = normalize_tokens("NIH R01 protein delivery and the nanocapsule platform")

        self.assertIn("nih", tokens)
        self.assertIn("r01", tokens)
        self.assertIn("protein", tokens)
        self.assertNotIn("the", tokens)

    def test_scientific_fit_scores_profile_overlap(self):
        profile = profile_from_dict(VALID_PROFILE)
        opportunity = live_opportunity(
            title="Protein delivery nanocapsule opportunity",
            synopsis="Blood brain barrier drug delivery for nanomedicine.",
        )

        score, matched_sources, matched_families, negative_matches = scientific_fit_score(
            opportunity, profile
        )

        self.assertGreaterEqual(score, 70.0)
        self.assertIn("deer-wiki/topics/cns-delivery.md", matched_sources)
        self.assertIn("cns_delivery", matched_families)
        self.assertEqual(negative_matches, ())

    def test_funding_path_matching_and_historical_precedent_score(self):
        opportunity = live_opportunity(mechanism="R01")
        paths = [
            funding_path(),
            funding_path(path_id="fp_other", agency="NSF", mechanism="Standard Grant"),
        ]

        self.assertTrue(funding_path_matches_opportunity(paths[0], opportunity))
        self.assertFalse(funding_path_matches_opportunity(paths[1], opportunity))
        score, matched = historical_precedent_score(opportunity, paths)

        self.assertGreaterEqual(score, 70.0)
        self.assertEqual(tuple(path.path_id for path in matched), ("fp_cns",))

    def test_eligibility_evaluation_blocks_apply_now_for_nsf_career(self):
        opportunity = live_opportunity(
            agency="NSF",
            mechanism="CAREER",
            title="NSF CAREER nanomedicine opportunity",
        )
        rule = EligibilityRule(
            rule_id="nsf_career_adjunct_caveat",
            rule_version="2026-04-26",
            track="academic",
            agencies=("NSF",),
            mechanisms=("CAREER",),
            condition="Adjunct appointment.",
            outcome="Block Apply now.",
            severity="block_apply_now",
            official_policy_url="https://www.nsf.gov/funding/early-career-researchers",
            manual_confirmation_required=True,
        )

        evaluation = evaluate_eligibility(opportunity, "academic", [rule])

        self.assertIsInstance(evaluation, EligibilityEvaluation)
        self.assertFalse(evaluation.apply_now_allowed)
        self.assertFalse(evaluation.hard_block)
        self.assertIn("nsf_career_adjunct_caveat@2026-04-26", evaluation.applied_rule_versions)
        self.assertGreater(len(evaluation.caveats), 0)

    def test_deadline_effort_scores_closed_and_actionable_windows(self):
        self.assertEqual(deadline_effort_score("2026-04-01", "posted", "2026-04-28"), 0.0)
        self.assertEqual(deadline_effort_score("2026-06-30", "posted", "2026-04-28"), 85.0)
        self.assertEqual(deadline_effort_score(None, "forecasted", "2026-04-28"), 70.0)

    def test_bucket_assignment_respects_blocks_and_thresholds(self):
        weights = DEFAULT_SCORE_WEIGHTS
        strong = ScoreBreakdown(
            scientific_fit_score=90.0,
            historical_precedent_score=80.0,
            eligibility_mechanism_score=85.0,
            strategic_value_score=75.0,
            deadline_effort_score=85.0,
            risk_penalty=0.0,
            confidence_score=85.0,
        )
        blocked = EligibilityEvaluation(
            score=0.0,
            apply_now_allowed=False,
            hard_block=False,
            caveats=("Needs confirmation",),
            applied_rule_versions=("rule@v1",),
        )

        self.assertEqual(assign_bucket(strong, weights, True, False), "Apply now")
        self.assertEqual(assign_bucket(strong, weights, False, False, blocked), "Watch")
        self.assertEqual(assign_bucket(strong, weights, True, True), "Ignore")

    def test_strategic_value_favors_startup_for_sbir_language(self):
        profile = profile_from_dict(VALID_PROFILE)
        opportunity = live_opportunity(
            title="SBIR drug delivery commercialization opportunity",
            synopsis="Small business translational therapeutic platform funding.",
            mechanism="SBIR",
        )

        startup = strategic_value_score(opportunity, profile, "startup", ("cns_delivery",))
        academic = strategic_value_score(opportunity, profile, "academic", ("cns_delivery",))

        self.assertGreater(startup, academic)
        self.assertGreaterEqual(startup, 70.0)
```

- [ ] **Step 2: Run tests to verify RED**

Run:

```bash
PYTHONPATH=src python3 -m unittest tests.test_match_score.MatchScorePrimitiveTests -v
```

Expected: import error for `grant_radar.match_score`.

- [ ] **Step 3: Implement scoring primitives**

Create `src/grant_radar/match_score.py` with:

```python
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Iterable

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
    "and", "are", "for", "from", "may", "the", "this", "that", "with", "will",
    "your", "into", "through", "using", "supports", "opportunity", "funding",
}
ACADEMIC_AGENCIES = {"nih", "nsf"}
STARTUP_TERMS = {"sbir", "sttr", "seed", "startup", "small", "business", "commercialization", "translational"}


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
    import re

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
    for term in terms:
        if term_matches_text(term, title_text, normalize_tokens(title_text)):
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
    count_points = 20.0 if len(matched) >= 4 else 15.0 if len(matched) >= 2 else 8.0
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
    agency_match = any(rule_agency.lower() in agency for rule_agency in rule.agencies)
    mechanism_match = any(
        rule_mechanism.lower() in mechanism or rule_mechanism.lower() in opportunity_text(opportunity).lower()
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
    if track == "academic" and agency in {item.lower() for item in profile.academic_track.get("agencies", [])}:
        score += 20
    if track == "startup" and any(item.lower() in mechanism or item.lower() in text for item in profile.startup_track.get("mechanisms", [])):
        score += 20
    if any(term in text for term in ("commercialization", "platform", "translational", "clinical", "therapeutic", "startup", "small business")):
        score += 20
    return clamp_score(score)


def parse_iso_date(value: str) -> date:
    return date.fromisoformat(value)


def deadline_effort_score(close_date: str | None, status: str, run_date: str | None = None) -> float:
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
```

- [ ] **Step 4: Run tests to verify GREEN**

Run:

```bash
PYTHONPATH=src python3 -m unittest tests.test_match_score.MatchScorePrimitiveTests tests.test_match_score.MatchDossierRepositoryTests -v
```

Expected: all primitive and repository tests pass.

- [ ] **Step 5: Commit**

```bash
git add src/grant_radar/match_score.py tests/test_match_score.py
git commit -m "feat: add deterministic match scoring primitives"
```

## Task 3: Dossier Builder and Evidence Assembly

**Files:**
- Modify: `src/grant_radar/match_score.py`
- Modify: `tests/test_match_score.py`

- [ ] **Step 1: Add failing dossier builder tests**

Append to `tests/test_match_score.py`:

```python
from grant_radar.match_score import build_match_dossier, official_award_link


class MatchDossierBuilderTests(unittest.TestCase):
    def test_official_award_link_reconstructs_nih_and_nsf_links(self):
        self.assertEqual(
            official_award_link("NIH", "12345"),
            "https://reporter.nih.gov/search/12345",
        )
        self.assertEqual(
            official_award_link("NSF", "2544091"),
            "https://www.nsf.gov/awardsearch/showAward?AWD_ID=2544091",
        )

    def test_build_match_dossier_creates_apply_now_with_evidence_links(self):
        profile = profile_from_dict(VALID_PROFILE)
        opportunity = live_opportunity()
        raw = raw_record()
        weights = DEFAULT_SCORE_WEIGHTS
        path = funding_path()

        dossier = build_match_dossier(
            opportunity_id=1,
            opportunity=opportunity,
            raw_record=raw,
            profile=profile,
            funding_paths=[path],
            eligibility_rules=[],
            weights=weights,
            track="academic",
            generated_at="2026-04-28T12:00:00Z",
        )

        self.assertEqual(dossier.track, "academic")
        self.assertEqual(dossier.bucket, "Apply now")
        self.assertGreaterEqual(dossier.total_score, 75.0)
        self.assertGreaterEqual(dossier.scientific_fit_score, 65.0)
        self.assertEqual(dossier.official_opportunity_link, opportunity.official_url)
        self.assertEqual(dossier.raw_payload_link, raw.raw_payload_path)
        self.assertEqual(dossier.matched_deer_sources_json, ("deer-wiki/topics/cns-delivery.md",))
        self.assertEqual(dossier.precedent_award_links_json[0], "https://reporter.nih.gov/search/12345")
        self.assertEqual(dossier.matched_funding_paths_json[0]["path_id"], "fp_cns")

    def test_build_match_dossier_blocks_nsf_career_from_apply_now(self):
        profile = profile_from_dict(VALID_PROFILE)
        opportunity = live_opportunity(
            agency="NSF",
            mechanism="CAREER",
            title="NSF CAREER protein delivery nanomedicine opportunity",
            synopsis="Blood brain barrier drug delivery platform.",
        )
        rule = EligibilityRule(
            rule_id="nsf_career_adjunct_caveat",
            rule_version="2026-04-26",
            track="academic",
            agencies=("NSF",),
            mechanisms=("CAREER",),
            condition="Adjunct appointment.",
            outcome="Block Apply now unless eligibility is documented.",
            severity="block_apply_now",
            official_policy_url="https://www.nsf.gov/funding/early-career-researchers",
            manual_confirmation_required=True,
        )

        dossier = build_match_dossier(
            opportunity_id=1,
            opportunity=opportunity,
            raw_record=raw_record(),
            profile=profile,
            funding_paths=[funding_path(agency="NSF", mechanism="CAREER")],
            eligibility_rules=[rule],
            weights=DEFAULT_SCORE_WEIGHTS,
            track="academic",
            generated_at="2026-04-28T12:00:00Z",
        )

        self.assertEqual(dossier.bucket, "Watch")
        self.assertIn("nsf_career_adjunct_caveat@2026-04-26", dossier.applied_rule_versions_json)
        self.assertGreater(len(dossier.eligibility_caveats_json), 0)

    def test_build_match_dossier_scores_closed_opportunity_ignore(self):
        profile = profile_from_dict(VALID_PROFILE)
        opportunity = live_opportunity(close_date="2026-04-01", status="posted")

        dossier = build_match_dossier(
            opportunity_id=1,
            opportunity=opportunity,
            raw_record=raw_record(),
            profile=profile,
            funding_paths=[funding_path()],
            eligibility_rules=[],
            weights=DEFAULT_SCORE_WEIGHTS,
            track="academic",
            generated_at="2026-04-28T12:00:00Z",
        )

        self.assertEqual(dossier.deadline_effort_score, 0.0)
        self.assertEqual(dossier.bucket, "Ignore")
```

- [ ] **Step 2: Run tests to verify RED**

Run:

```bash
PYTHONPATH=src python3 -m unittest tests.test_match_score.MatchDossierBuilderTests -v
```

Expected: import error for `build_match_dossier` or `official_award_link`.

- [ ] **Step 3: Implement evidence and dossier builder**

Append to `src/grant_radar/match_score.py`:

```python
from grant_radar.models import MatchDossier, RawRecord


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


def precedent_links(paths: Iterable[FundingPath]) -> tuple[str, ...]:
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
        opportunity, raw_record, matched_paths, eligibility, negative_matches, deadline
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
    why_fit = "Matches profile terms and historical precedent." if matched_paths else "Matches profile terms; historical precedent is weak or missing."
    why_not = "; ".join((*eligibility.caveats, *negative_matches)) or "No deterministic blocker found."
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
```

- [ ] **Step 4: Run tests to verify GREEN**

Run:

```bash
PYTHONPATH=src python3 -m unittest tests.test_match_score.MatchDossierBuilderTests tests.test_match_score.MatchScorePrimitiveTests -v
```

Expected: builder and primitive tests pass.

- [ ] **Step 5: Commit**

```bash
git add src/grant_radar/match_score.py tests/test_match_score.py
git commit -m "feat: build deterministic match dossiers"
```

## Task 4: Scoring Runner

**Files:**
- Modify: `src/grant_radar/match_score.py`
- Modify: `tests/test_match_score.py`

- [ ] **Step 1: Add failing runner tests**

Append to `tests/test_match_score.py`:

```python
from grant_radar.funding_paths import PATH_MINER_VERSION
from grant_radar.repositories import FundingPathRepository
from grant_radar.match_score import run_match_dossier_scoring


class MatchScoreRunnerTests(unittest.TestCase):
    def test_runner_requires_profile_before_scoring(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = AppPaths.from_repo_root(Path(tmpdir))
            initialize_database(paths)
            seed_default_score_weights(paths)
            seed_default_eligibility_rules(paths)

            with self.assertRaisesRegex(RuntimeError, "Run profile import"):
                run_match_dossier_scoring(
                    paths,
                    generated_at="2026-04-28T12:00:00Z",
                )

    def test_runner_returns_zero_when_no_live_opportunities_exist(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = initialized_paths(tmpdir)
            summary = run_match_dossier_scoring(
                paths,
                generated_at="2026-04-28T12:00:00Z",
            )

        self.assertEqual(summary.opportunities_seen, 0)
        self.assertEqual(summary.dossiers_written, 0)

    def test_runner_scores_live_opportunity_for_both_tracks(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = initialized_paths(tmpdir)
            insert_live_opportunity(paths)
            FundingPathRepository(paths).upsert(funding_path())

            summary = run_match_dossier_scoring(
                paths,
                generated_at="2026-04-28T12:00:00Z",
            )
            dossiers = MatchDossierRepository(paths).list_all()

        self.assertEqual(summary.opportunities_seen, 1)
        self.assertEqual(summary.tracks_scored, ("academic", "startup"))
        self.assertEqual(summary.dossiers_written, 2)
        self.assertEqual(len(dossiers), 2)
        self.assertEqual({dossier.track for dossier in dossiers}, {"academic", "startup"})

    def test_runner_track_filter_scores_only_requested_track(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = initialized_paths(tmpdir)
            insert_live_opportunity(paths)
            FundingPathRepository(paths).upsert(funding_path())

            summary = run_match_dossier_scoring(
                paths,
                track="academic",
                generated_at="2026-04-28T12:00:00Z",
            )
            dossiers = MatchDossierRepository(paths).list_all()

        self.assertEqual(summary.tracks_scored, ("academic",))
        self.assertEqual(summary.dossiers_written, 1)
        self.assertEqual(dossiers[0].track, "academic")
```

- [ ] **Step 2: Run tests to verify RED**

Run:

```bash
PYTHONPATH=src python3 -m unittest tests.test_match_score.MatchScoreRunnerTests -v
```

Expected: import error for `run_match_dossier_scoring`.

- [ ] **Step 3: Implement runner**

Append to `src/grant_radar/match_score.py`:

```python
from grant_radar.config import AppPaths
from grant_radar.profiles import require_research_profile
from grant_radar.repositories import (
    EligibilityRuleRepository,
    FundingPathRepository,
    LiveOpportunityRepository,
    MatchDossierRepository,
    ScoreWeightRepository,
)


@dataclass(frozen=True)
class MatchScoreSummary:
    opportunities_seen: int
    tracks_scored: tuple[str, ...]
    dossiers_written: int
    apply_now: int = 0
    watch: int = 0
    ignore: int = 0


def selected_tracks(track: str) -> tuple[str, ...]:
    if track == "all":
        return ("academic", "startup")
    if track not in ("academic", "startup"):
        raise ValueError("track must be academic, startup, or all")
    return (track,)


def run_match_dossier_scoring(
    paths: AppPaths,
    *,
    track: str = "all",
    generated_at: str | None = None,
    limit: int | None = None,
) -> MatchScoreSummary:
    if limit is not None and limit < 1:
        raise ValueError("limit must be positive when provided")
    generated_at = generated_at or datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    profile = require_research_profile(paths)
    weights = ScoreWeightRepository(paths).get_active()
    opportunities = LiveOpportunityRepository(paths).list_current_with_ids_and_raw_records()
    if limit is not None:
        opportunities = opportunities[:limit]
    funding_paths = FundingPathRepository(paths).list_all()
    rules = EligibilityRuleRepository(paths).list_all()
    tracks = selected_tracks(track)
    repository = MatchDossierRepository(paths)

    written = 0
    bucket_counts = {"Apply now": 0, "Watch": 0, "Ignore": 0}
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
                eligibility_rules=rules,
                weights=weights,
                track=selected_track,
                generated_at=generated_at,
            )
            repository.upsert(dossier)
            written += 1
            bucket_counts[dossier.bucket] += 1
    return MatchScoreSummary(
        opportunities_seen=len(opportunities),
        tracks_scored=tracks,
        dossiers_written=written,
        apply_now=bucket_counts["Apply now"],
        watch=bucket_counts["Watch"],
        ignore=bucket_counts["Ignore"],
    )
```

- [ ] **Step 4: Run tests to verify GREEN**

Run:

```bash
PYTHONPATH=src python3 -m unittest tests.test_match_score -v
```

Expected: all match score tests pass.

- [ ] **Step 5: Commit**

```bash
git add src/grant_radar/match_score.py tests/test_match_score.py
git commit -m "feat: add match dossier scoring runner"
```

## Task 5: CLI Command

**Files:**
- Modify: `src/grant_radar/cli.py`
- Modify: `tests/test_cli.py`

- [ ] **Step 1: Add failing CLI tests**

Append to `tests/test_cli.py`:

```python
    def test_match_dossiers_score_rejects_prod_environment_before_profile(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            result = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "grant_radar.cli",
                    "match-dossiers",
                    "score",
                    "--repo-root",
                    tmpdir,
                    "--env",
                    "prod",
                ],
                check=False,
                capture_output=True,
                text=True,
                env={**os.environ, "PYTHONPATH": "src"},
            )

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("production match dossier scoring is disabled", result.stderr)
        self.assertNotIn("Run profile import", result.stderr)

    def test_match_dossiers_score_empty_database_reports_zero_after_profile_import(self):
        profile_payload = {
            "profile_id": "deer-profile-2026-04-28",
            "generated_at": "2026-04-28T12:00:00Z",
            "wiki_commit": "abc123",
            "generator_version": "profile-builder:v1",
            "topic_terms": ["nanomedicine"],
            "query_families": [],
            "source_refs": ["deer-wiki/index.md"],
            "embedding_refs": [],
            "academic_track": {"agencies": ["NIH", "NSF"]},
            "startup_track": {"mechanisms": ["SBIR", "STTR"]},
            "eligibility_refs": ["deer-wiki/sources/S15-eligibility-profile.md"],
            "negative_filters": [],
        }
        with tempfile.TemporaryDirectory() as tmpdir:
            profile_path = Path(tmpdir) / "profile.json"
            profile_path.write_text(json.dumps(profile_payload), encoding="utf-8")
            import_result = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "grant_radar.cli",
                    "profile",
                    "import",
                    "--repo-root",
                    tmpdir,
                    "--env",
                    "test",
                    "--profile-json",
                    str(profile_path),
                ],
                check=False,
                capture_output=True,
                text=True,
                env={**os.environ, "PYTHONPATH": "src"},
            )
            result = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "grant_radar.cli",
                    "match-dossiers",
                    "score",
                    "--repo-root",
                    tmpdir,
                    "--env",
                    "test",
                    "--generated-at",
                    "2026-04-28T12:00:00Z",
                ],
                check=False,
                capture_output=True,
                text=True,
                env={**os.environ, "PYTHONPATH": "src"},
            )

        self.assertEqual(import_result.returncode, 0, import_result.stderr)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Match dossiers score", result.stdout)
        self.assertIn("opportunities=0", result.stdout)
        self.assertIn("dossiers=0", result.stdout)
```

- [ ] **Step 2: Run CLI tests to verify RED**

Run:

```bash
PYTHONPATH=src python3 -m unittest tests.test_cli.CliTests.test_match_dossiers_score_rejects_prod_environment_before_profile tests.test_cli.CliTests.test_match_dossiers_score_empty_database_reports_zero_after_profile_import -v
```

Expected: argparse invalid choice for `match-dossiers`.

- [ ] **Step 3: Add CLI command**

Modify imports in `src/grant_radar/cli.py`:

```python
from grant_radar.match_score import run_match_dossier_scoring
```

Add parser setup in `build_parser()` before `live_opportunities`:

```python
    match_dossiers = subparsers.add_parser("match-dossiers")
    match_subparsers = match_dossiers.add_subparsers(
        dest="match_dossiers_command", required=True
    )

    match_score = match_subparsers.add_parser("score")
    match_score.add_argument("--repo-root", required=True)
    match_score.add_argument("--env", choices=("test", "prod"), default="test")
    match_score.add_argument("--track", choices=("academic", "startup", "all"), default="all")
    match_score.add_argument("--generated-at", default=None)
    match_score.add_argument("--limit", type=int, default=None)
```

Add command branch in `main()` before `live-opportunities` branch:

```python
    if args.command == "match-dossiers":
        if args.env == "prod":
            print(
                "production match dossier scoring is disabled during test phase",
                file=sys.stderr,
            )
            return 1
        paths = AppPaths.from_repo_root(Path(args.repo_root), env=args.env)
        initialize_storage(paths)

        if args.match_dossiers_command == "score":
            try:
                summary = run_match_dossier_scoring(
                    paths,
                    track=args.track,
                    generated_at=args.generated_at,
                    limit=args.limit,
                )
            except (ValueError, ProfileNotFoundError) as error:
                print(str(error), file=sys.stderr)
                return 1
            print(
                f"Match dossiers score: opportunities={summary.opportunities_seen} "
                f"tracks={','.join(summary.tracks_scored)} "
                f"dossiers={summary.dossiers_written} "
                f"apply_now={summary.apply_now} "
                f"watch={summary.watch} "
                f"ignore={summary.ignore}"
            )
            return 0
```

- [ ] **Step 4: Run CLI tests to verify GREEN**

Run:

```bash
PYTHONPATH=src python3 -m unittest tests.test_cli.CliTests.test_match_dossiers_score_rejects_prod_environment_before_profile tests.test_cli.CliTests.test_match_dossiers_score_empty_database_reports_zero_after_profile_import -v
```

Expected: both tests pass.

- [ ] **Step 5: Commit**

```bash
git add src/grant_radar/cli.py tests/test_cli.py
git commit -m "feat: add match dossier scoring cli"
```

## Task 6: Verification and Real Test DB Scoring

**Files:**
- No code changes unless verification exposes a defect.

- [ ] **Step 1: Run full unit tests**

Run:

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v
```

Expected: all tests pass.

- [ ] **Step 2: Ensure prerequisite data exists in current test DB**

Run:

```bash
PYTHONPATH=src python3 -m grant_radar.cli profile check --repo-root . --env test
PYTHONPATH=src python3 -m grant_radar.cli funding-paths mine \
  --repo-root . \
  --env test \
  --generated-at 2026-04-28T12:00:00Z
```

Expected: profile ID printed; funding paths mine exits 0.

- [ ] **Step 3: Score current live opportunities**

Run:

```bash
PYTHONPATH=src python3 -m grant_radar.cli match-dossiers score \
  --repo-root . \
  --env test \
  --generated-at 2026-04-28T12:00:00Z
```

Expected: command exits 0 and reports opportunity/dossier/bucket counts. If no live opportunities exist, first run:

```bash
PYTHONPATH=src python3 -m grant_radar.cli live-opportunities fetch \
  --repo-root . \
  --env test \
  --sources grants_gov,nih_guide,nsf_funding,nsf_due_dates \
  --max-pages 1
```

Then rerun scoring.

- [ ] **Step 4: Inspect persisted dossiers and sortable module scores**

Run:

```bash
python3 - <<'PY'
import sqlite3
from pathlib import Path
path = Path('.grant-radar/test/grant-radar.sqlite3')
with sqlite3.connect(path) as connection:
    count = connection.execute('select count(*) from match_dossiers').fetchone()[0]
    print('match_dossiers=', count)
    rows = connection.execute('''
        select bucket, track, total_score, scientific_fit_score,
               historical_precedent_score, eligibility_mechanism_score,
               strategic_value_score, deadline_effort_score,
               official_opportunity_link
        from match_dossiers
        order by total_score desc
        limit 5
    ''').fetchall()
    for row in rows:
        print(row)
PY
```

Expected: rows include total score, module scores, bucket, track, and official link.

- [ ] **Step 5: Verify prod guard**

Run:

```bash
PYTHONPATH=src python3 -m grant_radar.cli match-dossiers score --repo-root . --env prod
```

Expected: exit 1 and `production match dossier scoring is disabled during test phase`.

- [ ] **Step 6: Check git status**

Run:

```bash
git status --short
```

Expected: clean working tree.
