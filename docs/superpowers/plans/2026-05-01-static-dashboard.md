# Static Dashboard Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Generate a read-only, self-contained Grant Radar static HTML dashboard from persisted `match_dossiers`.

**Architecture:** Add a focused `grant_radar.dashboard` module that owns the dashboard read model, deterministic HTML renderer, and export runner. Add a `dashboard export` CLI command that reads an existing test database, writes a runtime HTML artifact, and never mutates SQLite.

**Tech Stack:** Python stdlib, `unittest`, SQLite through existing `grant_radar.db.connect`, existing `AppPaths`, existing match dossier/live opportunity/raw record schema, inline HTML/CSS/JavaScript.

---

## File Structure

- Create: `src/grant_radar/dashboard.py`
  - Owns `DashboardDossier`, `DashboardSnapshot`, `DashboardExportSummary`, DB loading, JSON evidence validation, HTML rendering, and export writing.
- Create: `tests/test_dashboard.py`
  - Covers read model, sorting/filtering, malformed evidence, empty state, HTML escaping, and export output.
- Modify: `src/grant_radar/cli.py`
  - Adds `dashboard export` parser and command handling with prod guard and no implicit storage initialization.
- Modify: `tests/test_cli.py`
  - Adds CLI coverage for prod guard, default output path, explicit output path, and missing database behavior.

## Task 1: Dashboard Read Model

**Files:**
- Create: `src/grant_radar/dashboard.py`
- Create: `tests/test_dashboard.py`

- [ ] **Step 1: Write failing read-model tests**

Create `tests/test_dashboard.py` with:

```python
import sqlite3
import tempfile
import unittest
from pathlib import Path

from grant_radar.config import AppPaths
from grant_radar.dashboard import (
    DASHBOARD_SORT_COLUMNS,
    DashboardDataError,
    load_dashboard_snapshot,
)
from grant_radar.db import initialize_database
from grant_radar.eligibility_seed import seed_default_eligibility_rules
from grant_radar.repositories import MatchDossierRepository
from grant_radar.score_weights_seed import seed_default_score_weights
from tests.test_match_score import (
    initialized_paths,
    insert_live_opportunity,
    live_opportunity,
    match_dossier,
    raw_record,
)


def empty_initialized_paths(tmpdir):
    app_paths = AppPaths.from_repo_root(Path(tmpdir))
    initialize_database(app_paths)
    seed_default_score_weights(app_paths)
    seed_default_eligibility_rules(app_paths)
    return app_paths


def insert_dossier(paths, opportunity=None, raw=None, dossier_overrides=None):
    opportunity_id, _opportunity, _raw = insert_live_opportunity(
        paths,
        opportunity=opportunity,
        raw=raw,
    )
    dossier = match_dossier(opportunity_id, **(dossier_overrides or {}))
    MatchDossierRepository(paths).upsert(dossier)
    return opportunity_id, dossier


class DashboardReadModelTests(unittest.TestCase):
    def test_sort_columns_include_total_and_all_module_scores(self):
        self.assertEqual(
            DASHBOARD_SORT_COLUMNS,
            {
                "total_score",
                "scientific_fit_score",
                "historical_precedent_score",
                "eligibility_mechanism_score",
                "strategic_value_score",
                "deadline_effort_score",
                "risk_penalty",
                "confidence_score",
            },
        )

    def test_snapshot_reads_dossier_with_opportunity_and_source_metadata(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = initialized_paths(tmpdir)
            _opportunity_id, dossier = insert_dossier(paths)

            snapshot = load_dashboard_snapshot(
                paths,
                generated_at="2026-05-01T12:00:00Z",
            )

        self.assertEqual(snapshot.env, "test")
        self.assertEqual(snapshot.database_path, paths.database_path)
        self.assertEqual(snapshot.generated_at, "2026-05-01T12:00:00Z")
        self.assertEqual(snapshot.dossier_count, 1)
        self.assertEqual(snapshot.opportunity_count, 1)
        self.assertEqual(snapshot.bucket_counts["Watch"], 1)
        self.assertEqual(snapshot.track_counts["academic"], 1)
        self.assertEqual(snapshot.profile_ids, ("deer-profile-test",))
        self.assertEqual(snapshot.scoring_engine_versions, ("match_score:v1",))
        self.assertEqual(snapshot.raw_fetched_at_min, "2026-04-28T12:00:00Z")
        self.assertEqual(snapshot.raw_fetched_at_max, "2026-04-28T12:00:00Z")
        self.assertEqual(len(snapshot.dossiers), 1)
        loaded = snapshot.dossiers[0]
        self.assertEqual(loaded.title, "NIH protein delivery nanomedicine opportunity")
        self.assertEqual(loaded.agency, "NIH")
        self.assertEqual(loaded.mechanism, "R01")
        self.assertEqual(loaded.total_score, dossier.total_score)
        self.assertEqual(loaded.matched_deer_sources, ("deer-wiki/topics/cns-delivery.md",))
        self.assertEqual(loaded.precedent_award_links, ("https://reporter.nih.gov/search/12345",))
        self.assertEqual(loaded.official_opportunity_link, dossier.official_opportunity_link)
        self.assertEqual(loaded.raw_payload_link, dossier.raw_payload_link)

    def test_snapshot_sorts_and_filters_by_score_bucket_and_track(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = initialized_paths(tmpdir)
            first_id, _first = insert_dossier(
                paths,
                opportunity=live_opportunity(
                    source_record_id="opp-1",
                    parsed_fields_hash="c" * 64,
                    title="Lower scientific fit",
                ),
                raw=raw_record(source_record_id="opp-1"),
                dossier_overrides={
                    "bucket": "Watch",
                    "track": "academic",
                    "total_score": 80.0,
                    "scientific_fit_score": 35.0,
                },
            )
            second_id, _second = insert_dossier(
                paths,
                opportunity=live_opportunity(
                    source_record_id="opp-2",
                    parsed_fields_hash="d" * 64,
                    title="Higher scientific fit",
                ),
                raw=raw_record(source_record_id="opp-2"),
                dossier_overrides={
                    "bucket": "Apply now",
                    "track": "startup",
                    "total_score": 60.0,
                    "scientific_fit_score": 95.0,
                },
            )

            snapshot = load_dashboard_snapshot(
                paths,
                sort_by="scientific_fit_score",
                bucket="Apply now",
                track="startup",
                generated_at="2026-05-01T12:00:00Z",
            )

        self.assertEqual([dossier.opportunity_id for dossier in snapshot.dossiers], [second_id])
        self.assertNotIn(first_id, [dossier.opportunity_id for dossier in snapshot.dossiers])
        self.assertEqual(snapshot.bucket_counts["Apply now"], 1)
        self.assertEqual(snapshot.track_counts["startup"], 1)

    def test_snapshot_rejects_invalid_sort_bucket_and_track(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = initialized_paths(tmpdir)

            with self.assertRaisesRegex(ValueError, "unsupported dashboard sort column"):
                load_dashboard_snapshot(paths, sort_by="title")
            with self.assertRaisesRegex(ValueError, "unsupported dashboard bucket"):
                load_dashboard_snapshot(paths, bucket="Maybe")
            with self.assertRaisesRegex(ValueError, "unsupported dashboard track"):
                load_dashboard_snapshot(paths, track="industry")

    def test_snapshot_empty_initialized_database_succeeds(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = empty_initialized_paths(tmpdir)

            snapshot = load_dashboard_snapshot(
                paths,
                generated_at="2026-05-01T12:00:00Z",
            )

        self.assertEqual(snapshot.dossiers, ())
        self.assertEqual(snapshot.dossier_count, 0)
        self.assertEqual(snapshot.opportunity_count, 0)
        self.assertTrue(snapshot.profile_missing)

    def test_snapshot_rejects_malformed_evidence_json_with_field_name(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = initialized_paths(tmpdir)
            insert_dossier(paths)
            with sqlite3.connect(paths.database_path) as connection:
                connection.execute(
                    "update match_dossiers set precedent_award_links_json = ?",
                    ("not-json",),
                )

            with self.assertRaisesRegex(
                DashboardDataError,
                "precedent_award_links_json",
            ):
                load_dashboard_snapshot(paths)

    def test_snapshot_missing_database_fails_without_creating_database(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = AppPaths.from_repo_root(Path(tmpdir))

            with self.assertRaisesRegex(FileNotFoundError, "Run init-storage"):
                load_dashboard_snapshot(paths)

        self.assertFalse(paths.database_path.exists())
```

- [ ] **Step 2: Run read-model tests to verify RED**

Run:

```bash
PYTHONPATH=src python3 -m unittest tests.test_dashboard.DashboardReadModelTests -v
```

Expected: import error for `grant_radar.dashboard`.

- [ ] **Step 3: Implement dashboard read model**

Create `src/grant_radar/dashboard.py` with:

```python
import json
import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from grant_radar.config import AppPaths
from grant_radar.db import connect
from grant_radar.time_utils import validate_utc_timestamp


DASHBOARD_SORT_COLUMNS = {
    "total_score",
    "scientific_fit_score",
    "historical_precedent_score",
    "eligibility_mechanism_score",
    "strategic_value_score",
    "deadline_effort_score",
    "risk_penalty",
    "confidence_score",
}
DASHBOARD_BUCKETS = ("Apply now", "Watch", "Ignore")
DASHBOARD_TRACKS = ("academic", "startup")


class DashboardDataError(ValueError):
    pass


@dataclass(frozen=True)
class DashboardDossier:
    dossier_id: int
    opportunity_id: int
    title: str
    agency: str | None
    mechanism: str | None
    status: str
    close_date: str | None
    source_system: str
    source_record_id: str
    raw_fetched_at: str
    profile_id: str
    score_weight_version_id: str
    track: str
    bucket: str
    total_score: float
    scientific_fit_score: float
    historical_precedent_score: float
    eligibility_mechanism_score: float
    strategic_value_score: float
    deadline_effort_score: float
    risk_penalty: float
    confidence_score: float
    matched_funding_paths: tuple[dict[str, Any], ...]
    matched_deer_sources: tuple[str, ...]
    precedent_award_links: tuple[str, ...]
    official_opportunity_link: str
    raw_payload_link: str
    raw_payload_exists: bool
    applied_rule_versions: tuple[str, ...]
    scoring_engine_version: str
    eligibility_caveats: tuple[str, ...]
    why_fit_summary: str
    why_not_summary: str
    recommended_next_action: str
    scored_at: str


@dataclass(frozen=True)
class DashboardSnapshot:
    env: str
    database_path: Path
    generated_at: str
    sort_by: str
    bucket_filter: str | None
    track_filter: str
    dossiers: tuple[DashboardDossier, ...]
    dossier_count: int
    opportunity_count: int
    bucket_counts: dict[str, int]
    track_counts: dict[str, int]
    agency_counts: dict[str, int]
    profile_ids: tuple[str, ...]
    scoring_engine_versions: tuple[str, ...]
    raw_fetched_at_min: str | None
    raw_fetched_at_max: str | None
    profile_missing: bool


def utc_now_timestamp() -> str:
    return (
        datetime.now(UTC)
        .replace(microsecond=0)
        .isoformat()
        .replace("+00:00", "Z")
    )


def validate_sort_by(sort_by: str) -> None:
    if sort_by not in DASHBOARD_SORT_COLUMNS:
        raise ValueError(f"unsupported dashboard sort column: {sort_by}")


def validate_bucket(bucket: str | None) -> None:
    if bucket is not None and bucket not in DASHBOARD_BUCKETS:
        raise ValueError(f"unsupported dashboard bucket: {bucket}")


def validate_track(track: str) -> None:
    if track != "all" and track not in DASHBOARD_TRACKS:
        raise ValueError(f"unsupported dashboard track: {track}")


def parse_json_array(value: str, field_name: str, dossier_id: int) -> tuple[Any, ...]:
    try:
        parsed = json.loads(value)
    except json.JSONDecodeError as error:
        raise DashboardDataError(
            f"invalid JSON in match_dossiers.{field_name} for dossier {dossier_id}"
        ) from error
    if not isinstance(parsed, list):
        raise DashboardDataError(
            f"match_dossiers.{field_name} must be a JSON array for dossier {dossier_id}"
        )
    return tuple(parsed)


def string_tuple(value: str, field_name: str, dossier_id: int) -> tuple[str, ...]:
    parsed = parse_json_array(value, field_name, dossier_id)
    if not all(isinstance(item, str) for item in parsed):
        raise DashboardDataError(
            f"match_dossiers.{field_name} must contain only strings for dossier {dossier_id}"
        )
    return tuple(parsed)


def funding_path_tuple(value: str, field_name: str, dossier_id: int) -> tuple[dict[str, Any], ...]:
    parsed = parse_json_array(value, field_name, dossier_id)
    if not all(isinstance(item, dict) for item in parsed):
        raise DashboardDataError(
            f"match_dossiers.{field_name} must contain only objects for dossier {dossier_id}"
        )
    return tuple(parsed)


def raw_payload_exists(paths: AppPaths, raw_payload_link: str) -> bool:
    payload_path = Path(raw_payload_link)
    if payload_path.is_absolute():
        return payload_path.exists()
    return (paths.repo_root / payload_path).exists()


def profile_missing(paths: AppPaths) -> bool:
    with connect(paths) as connection:
        row = connection.execute("select 1 from research_profiles limit 1").fetchone()
    return row is None


def load_dashboard_snapshot(
    paths: AppPaths,
    *,
    sort_by: str = "total_score",
    bucket: str | None = None,
    track: str = "all",
    generated_at: str | None = None,
) -> DashboardSnapshot:
    if not paths.database_path.exists():
        raise FileNotFoundError(
            f"Grant Radar database not found at {paths.database_path}. Run init-storage first."
        )
    validate_sort_by(sort_by)
    validate_bucket(bucket)
    validate_track(track)
    snapshot_generated_at = generated_at or utc_now_timestamp()
    validate_utc_timestamp(snapshot_generated_at)

    filters = []
    params: list[str] = []
    if bucket is not None:
        filters.append("md.bucket = ?")
        params.append(bucket)
    if track != "all":
        filters.append("md.track = ?")
        params.append(track)
    where_sql = "where " + " and ".join(filters) if filters else ""

    with connect(paths) as connection:
        rows = connection.execute(
            f"""
            select
                md.id,
                md.opportunity_id,
                lo.title,
                lo.agency,
                lo.mechanism,
                lo.status,
                lo.close_date,
                lo.source_system,
                lo.source_record_id,
                rr.fetched_at,
                md.profile_id,
                md.score_weight_version_id,
                md.track,
                md.bucket,
                md.total_score,
                md.scientific_fit_score,
                md.historical_precedent_score,
                md.eligibility_mechanism_score,
                md.strategic_value_score,
                md.deadline_effort_score,
                md.risk_penalty,
                md.confidence_score,
                md.matched_funding_paths_json,
                md.matched_deer_sources_json,
                md.precedent_award_links_json,
                md.official_opportunity_link,
                md.raw_payload_link,
                md.applied_rule_versions_json,
                md.scoring_engine_version,
                md.eligibility_caveats_json,
                md.why_fit_summary,
                md.why_not_summary,
                md.recommended_next_action,
                md.generated_at
            from match_dossiers md
            join live_opportunities lo on lo.id = md.opportunity_id
            join raw_records rr on rr.id = lo.raw_record_id
            {where_sql}
            order by md.{sort_by} desc, md.total_score desc, md.id asc
            """,
            params,
        ).fetchall()

    dossiers = []
    for row in rows:
        dossier_id = int(row[0])
        dossiers.append(
            DashboardDossier(
                dossier_id=dossier_id,
                opportunity_id=int(row[1]),
                title=row[2],
                agency=row[3],
                mechanism=row[4],
                status=row[5],
                close_date=row[6],
                source_system=row[7],
                source_record_id=row[8],
                raw_fetched_at=row[9],
                profile_id=row[10],
                score_weight_version_id=row[11],
                track=row[12],
                bucket=row[13],
                total_score=row[14],
                scientific_fit_score=row[15],
                historical_precedent_score=row[16],
                eligibility_mechanism_score=row[17],
                strategic_value_score=row[18],
                deadline_effort_score=row[19],
                risk_penalty=row[20],
                confidence_score=row[21],
                matched_funding_paths=funding_path_tuple(
                    row[22], "matched_funding_paths_json", dossier_id
                ),
                matched_deer_sources=string_tuple(
                    row[23], "matched_deer_sources_json", dossier_id
                ),
                precedent_award_links=string_tuple(
                    row[24], "precedent_award_links_json", dossier_id
                ),
                official_opportunity_link=row[25],
                raw_payload_link=row[26],
                raw_payload_exists=raw_payload_exists(paths, row[26]),
                applied_rule_versions=string_tuple(
                    row[27], "applied_rule_versions_json", dossier_id
                ),
                scoring_engine_version=row[28],
                eligibility_caveats=string_tuple(
                    row[29], "eligibility_caveats_json", dossier_id
                ),
                why_fit_summary=row[30],
                why_not_summary=row[31],
                recommended_next_action=row[32],
                scored_at=row[33],
            )
        )

    bucket_counts = {name: 0 for name in DASHBOARD_BUCKETS}
    track_counts = {name: 0 for name in DASHBOARD_TRACKS}
    agency_counts: dict[str, int] = {}
    for dossier in dossiers:
        bucket_counts[dossier.bucket] = bucket_counts.get(dossier.bucket, 0) + 1
        track_counts[dossier.track] = track_counts.get(dossier.track, 0) + 1
        agency = dossier.agency or "Unknown"
        agency_counts[agency] = agency_counts.get(agency, 0) + 1

    raw_fetch_times = tuple(dossier.raw_fetched_at for dossier in dossiers)
    return DashboardSnapshot(
        env=paths.env,
        database_path=paths.database_path,
        generated_at=snapshot_generated_at,
        sort_by=sort_by,
        bucket_filter=bucket,
        track_filter=track,
        dossiers=tuple(dossiers),
        dossier_count=len(dossiers),
        opportunity_count=len({dossier.opportunity_id for dossier in dossiers}),
        bucket_counts=bucket_counts,
        track_counts=track_counts,
        agency_counts=dict(sorted(agency_counts.items())),
        profile_ids=tuple(sorted({dossier.profile_id for dossier in dossiers})),
        scoring_engine_versions=tuple(
            sorted({dossier.scoring_engine_version for dossier in dossiers})
        ),
        raw_fetched_at_min=min(raw_fetch_times) if raw_fetch_times else None,
        raw_fetched_at_max=max(raw_fetch_times) if raw_fetch_times else None,
        profile_missing=profile_missing(paths),
    )
```

- [ ] **Step 4: Run read-model tests to verify GREEN**

Run:

```bash
PYTHONPATH=src python3 -m unittest tests.test_dashboard.DashboardReadModelTests -v
```

Expected: all dashboard read-model tests pass.

- [ ] **Step 5: Commit read model**

Run:

```bash
git add src/grant_radar/dashboard.py tests/test_dashboard.py
git commit -m "feat: add dashboard read model"
```

## Task 2: Static HTML Renderer

**Files:**
- Modify: `src/grant_radar/dashboard.py`
- Modify: `tests/test_dashboard.py`

- [ ] **Step 1: Write failing renderer tests**

Append to `tests/test_dashboard.py`:

```python
from grant_radar.dashboard import render_dashboard_html


class DashboardRendererTests(unittest.TestCase):
    def test_render_html_contains_counts_scores_links_and_dossier_content(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = initialized_paths(tmpdir)
            insert_dossier(paths)
            snapshot = load_dashboard_snapshot(
                paths,
                generated_at="2026-05-01T12:00:00Z",
            )

        html = render_dashboard_html(snapshot)

        self.assertIn("Grant Radar", html)
        self.assertIn("Terracotta Calm", html)
        self.assertIn("Bucket Summary", html)
        self.assertIn("Watch", html)
        self.assertIn("total_score", html)
        self.assertIn("scientific_fit_score", html)
        self.assertIn("historical_precedent_score", html)
        self.assertIn("eligibility_mechanism_score", html)
        self.assertIn("strategic_value_score", html)
        self.assertIn("deadline_effort_score", html)
        self.assertIn("risk_penalty", html)
        self.assertIn("confidence_score", html)
        self.assertIn("https://www.grants.gov/search-results-detail/opp-1", html)
        self.assertIn(".grant-radar/test/raw/grants_gov/aa/file.json", html)
        self.assertIn("https://reporter.nih.gov/search/12345", html)
        self.assertIn("deer-wiki/topics/cns-delivery.md", html)
        self.assertIn("Watch: confirm eligibility and monitor deadline.", html)
        self.assertIn("function sortDashboard", html)
        self.assertIn("function filterDashboard", html)

    def test_render_html_escapes_database_text_and_does_not_inline_raw_html(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = initialized_paths(tmpdir)
            insert_dossier(
                paths,
                opportunity=live_opportunity(
                    title="<script>alert('bad')</script> Nanomedicine",
                    source_record_id="opp-xss",
                    parsed_fields_hash="e" * 64,
                ),
                raw=raw_record(source_record_id="opp-xss"),
                dossier_overrides={
                    "why_fit_summary": "<b>not trusted</b>",
                    "why_not_summary": "<img src=x onerror=alert(1)>",
                },
            )
            snapshot = load_dashboard_snapshot(paths)

        html = render_dashboard_html(snapshot)

        self.assertIn("&lt;script&gt;alert(&#x27;bad&#x27;)&lt;/script&gt;", html)
        self.assertIn("&lt;b&gt;not trusted&lt;/b&gt;", html)
        self.assertIn("&lt;img src=x onerror=alert(1)&gt;", html)
        self.assertNotIn("<script>alert('bad')</script>", html)
        self.assertNotIn("<b>not trusted</b>", html)
        self.assertNotIn("<img src=x onerror=alert(1)>", html)

    def test_render_html_empty_state_mentions_scoring_and_profile_when_missing(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = empty_initialized_paths(tmpdir)
            snapshot = load_dashboard_snapshot(paths)

        html = render_dashboard_html(snapshot)

        self.assertIn("No scored dossiers found", html)
        self.assertIn("match-dossiers score", html)
        self.assertIn("profile import", html)
```

- [ ] **Step 2: Run renderer tests to verify RED**

Run:

```bash
PYTHONPATH=src python3 -m unittest tests.test_dashboard.DashboardRendererTests -v
```

Expected: import error for `render_dashboard_html`.

- [ ] **Step 3: Implement renderer helpers and HTML template**

Append to `src/grant_radar/dashboard.py`:

```python
from html import escape


def html_text(value: object) -> str:
    if value is None:
        return ""
    return escape(str(value), quote=True)


def score_value(value: float) -> str:
    return f"{value:.2f}".rstrip("0").rstrip(".")


def external_link(url: str, label: str) -> str:
    escaped_url = html_text(url)
    escaped_label = html_text(label)
    if not url:
        return '<span class="missing-link">Missing link</span>'
    return (
        f'<a href="{escaped_url}" target="_blank" '
        f'rel="noopener noreferrer">{escaped_label}</a>'
    )


def local_ref_link(paths_or_ref: str, label: str | None = None) -> str:
    escaped_path = html_text(paths_or_ref)
    escaped_label = html_text(label or paths_or_ref)
    return f'<span class="local-ref" title="{escaped_path}">{escaped_label}</span>'


def render_count_chips(snapshot: DashboardSnapshot) -> str:
    chips = []
    for bucket in DASHBOARD_BUCKETS:
        css_bucket = bucket.lower().replace(" ", "-")
        chips.append(
            f'<span class="chip bucket-{css_bucket}">'
            f"{html_text(bucket)} {snapshot.bucket_counts.get(bucket, 0)}"
            "</span>"
        )
    return "".join(chips)


def render_score_grid(dossier: DashboardDossier) -> str:
    score_pairs = (
        ("total_score", dossier.total_score),
        ("scientific_fit_score", dossier.scientific_fit_score),
        ("historical_precedent_score", dossier.historical_precedent_score),
        ("eligibility_mechanism_score", dossier.eligibility_mechanism_score),
        ("strategic_value_score", dossier.strategic_value_score),
        ("deadline_effort_score", dossier.deadline_effort_score),
        ("risk_penalty", dossier.risk_penalty),
        ("confidence_score", dossier.confidence_score),
    )
    return "".join(
        '<div class="score-pill">'
        f'<span class="score-label">{html_text(name)}</span>'
        f'<strong>{score_value(value)}</strong>'
        "</div>"
        for name, value in score_pairs
    )


def render_link_list(items: tuple[str, ...], empty_text: str, external: bool) -> str:
    if not items:
        return f'<p class="muted">{html_text(empty_text)}</p>'
    rendered_items = []
    for item in items:
        body = external_link(item, item) if external else local_ref_link(item)
        rendered_items.append(f"<li>{body}</li>")
    return "<ul>" + "".join(rendered_items) + "</ul>"


def render_funding_paths(paths: tuple[dict[str, Any], ...]) -> str:
    if not paths:
        return '<p class="muted">No matched funding paths.</p>'
    items = []
    for path in paths:
        title = path.get("path_id", "funding path")
        detail = " · ".join(
            html_text(value)
            for value in (
                path.get("agency"),
                path.get("mechanism"),
                path.get("query_family"),
            )
            if value
        )
        strength = path.get("precedent_strength_score")
        strength_text = f" · precedent {score_value(float(strength))}" if isinstance(strength, (int, float)) else ""
        items.append(
            "<li>"
            f"<strong>{html_text(title)}</strong>"
            f'<div class="muted">{detail}{html_text(strength_text)}</div>'
            "</li>"
        )
    return "<ul>" + "".join(items) + "</ul>"


def render_dossier_detail(dossier: DashboardDossier, index: int) -> str:
    caveats = (
        render_link_list(dossier.eligibility_caveats, "No eligibility caveats.", False)
        if dossier.eligibility_caveats
        else '<p class="muted">No eligibility caveats.</p>'
    )
    raw_link_status = "" if dossier.raw_payload_exists else " <span class=\"warning\">missing on disk</span>"
    return f"""
    <details class="dossier-detail" id="dossier-{index}" {'open' if index == 0 else ''}>
      <summary>{html_text(dossier.title)} dossier</summary>
      <div class="dossier-panel">
        <div class="dossier-header">
          <h3>{html_text(dossier.title)}</h3>
          <span class="chip">{html_text(dossier.bucket)}</span>
          <span class="chip">{html_text(dossier.track)}</span>
        </div>
        <div class="score-grid">{render_score_grid(dossier)}</div>
        <section><h4>Why Fit</h4><p>{html_text(dossier.why_fit_summary)}</p></section>
        <section><h4>Why Not</h4><p>{html_text(dossier.why_not_summary)}</p></section>
        <section><h4>Next Action</h4><p>{html_text(dossier.recommended_next_action)}</p></section>
        <section><h4>Eligibility Caveats</h4>{caveats}</section>
        <section><h4>Funding Paths</h4>{render_funding_paths(dossier.matched_funding_paths)}</section>
        <section><h4>Precedent Awards</h4>{render_link_list(dossier.precedent_award_links, "No precedent award links.", True)}</section>
        <section><h4>Deer Sources</h4>{render_link_list(dossier.matched_deer_sources, "No matched deer sources.", False)}</section>
        <section class="links">
          {external_link(dossier.official_opportunity_link, "Official source")}
          <span>{local_ref_link(dossier.raw_payload_link, "Raw payload")}{raw_link_status}</span>
        </section>
      </div>
    </details>
    """


def render_dossier_row(dossier: DashboardDossier, index: int) -> str:
    agency = dossier.agency or "Unknown"
    mechanism = dossier.mechanism or "Unknown mechanism"
    caveat = "Yes" if dossier.eligibility_caveats else "No"
    return f"""
    <tr data-track="{html_text(dossier.track)}"
        data-bucket="{html_text(dossier.bucket)}"
        data-agency="{html_text(agency)}">
      <td><span class="bucket-label">{html_text(dossier.bucket)}</span></td>
      <td>
        <strong>{html_text(dossier.title)}</strong>
        <div class="muted">{html_text(dossier.track)} · {html_text(agency)} · {html_text(mechanism)} · close {html_text(dossier.close_date or "unknown")}</div>
      </td>
      <td data-score="total_score">{score_value(dossier.total_score)}</td>
      <td class="compact-scores">{render_score_grid(dossier)}</td>
      <td>{html_text(caveat)}</td>
      <td>{score_value(dossier.confidence_score)}</td>
      <td>{external_link(dossier.official_opportunity_link, "Open")}</td>
      <td><a href="#dossier-{index}">Dossier</a></td>
    </tr>
    """


def render_empty_state(snapshot: DashboardSnapshot) -> str:
    profile_text = (
        " Import a profile with profile import before scoring."
        if snapshot.profile_missing
        else ""
    )
    return (
        '<div class="empty-state">'
        "<h2>No scored dossiers found</h2>"
        "<p>Run grant-radar match-dossiers score before exporting the dashboard."
        f"{profile_text}</p>"
        "</div>"
    )


def render_dashboard_html(snapshot: DashboardSnapshot) -> str:
    rows = "\n".join(
        render_dossier_row(dossier, index)
        for index, dossier in enumerate(snapshot.dossiers)
    )
    details = "\n".join(
        render_dossier_detail(dossier, index)
        for index, dossier in enumerate(snapshot.dossiers)
    )
    empty_state = render_empty_state(snapshot) if not snapshot.dossiers else ""
    bucket_options = "".join(
        f'<option value="{html_text(bucket)}">{html_text(bucket)}</option>'
        for bucket in DASHBOARD_BUCKETS
    )
    agency_options = "".join(
        f'<option value="{html_text(agency)}">{html_text(agency)} ({count})</option>'
        for agency, count in snapshot.agency_counts.items()
    )
    return f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Grant Radar Dashboard</title>
  <style>
    :root {{
      --bg: #fff7ed;
      --card: #ffffff;
      --card-soft: #fffaf6;
      --border: #f0d2bf;
      --accent: #ea580c;
      --accent-soft: #fed7aa;
      --text: #29201c;
      --muted: #8b6f62;
      --warning: #9a3412;
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      font-family: Inter, ui-sans-serif, system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
      background: var(--bg);
      color: var(--text);
    }}
    a {{ color: var(--accent); }}
    a:focus, button:focus, select:focus {{ outline: 3px solid var(--accent-soft); outline-offset: 2px; }}
    .shell {{ max-width: 1480px; margin: 0 auto; padding: 24px; }}
    header, .summary, .card {{
      background: var(--card);
      border: 1px solid var(--border);
      border-radius: 18px;
      box-shadow: 0 16px 50px rgba(154, 52, 18, 0.08);
    }}
    header {{ padding: 20px; margin-bottom: 16px; display: flex; justify-content: space-between; gap: 16px; }}
    .subtitle, .muted {{ color: var(--muted); }}
    .theme-name {{ color: var(--warning); font-weight: 700; }}
    .summary {{ padding: 14px; margin-bottom: 16px; display: flex; justify-content: space-between; gap: 12px; flex-wrap: wrap; }}
    .chip, .bucket-label {{
      display: inline-flex;
      align-items: center;
      border-radius: 999px;
      background: var(--accent-soft);
      color: var(--warning);
      padding: 5px 9px;
      font-size: 12px;
      font-weight: 700;
      margin-right: 6px;
    }}
    .bucket-apply-now {{ background: var(--accent); color: white; }}
    .bucket-watch {{ background: var(--accent-soft); color: var(--warning); }}
    .bucket-ignore {{ background: #f5e7dc; color: #6b5b50; }}
    .controls {{ display: flex; gap: 10px; flex-wrap: wrap; margin-bottom: 12px; }}
    .controls select, .controls button {{
      border: 1px solid var(--border);
      background: var(--card-soft);
      border-radius: 10px;
      padding: 8px 10px;
      color: var(--text);
    }}
    .layout {{ display: grid; grid-template-columns: minmax(0, 1.25fr) minmax(360px, .85fr); gap: 16px; }}
    table {{ width: 100%; border-collapse: collapse; }}
    th, td {{ border-bottom: 1px solid #f7e3d7; padding: 10px; text-align: left; vertical-align: top; }}
    th {{ color: var(--muted); font-size: 12px; text-transform: uppercase; }}
    .score-grid {{ display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 6px; }}
    .compact-scores .score-grid {{ grid-template-columns: repeat(2, minmax(0, 1fr)); font-size: 11px; }}
    .score-pill {{ border: 1px solid #f7e3d7; border-radius: 10px; padding: 5px; background: var(--card-soft); }}
    .score-label {{ display: block; color: var(--muted); font-size: 10px; }}
    .dossier-stack {{ display: grid; gap: 10px; }}
    details {{ background: var(--card-soft); border: 1px solid var(--border); border-radius: 14px; padding: 10px; }}
    summary {{ cursor: pointer; font-weight: 700; }}
    .dossier-panel section {{ border-top: 1px solid #f7e3d7; padding-top: 10px; margin-top: 10px; }}
    .links {{ display: flex; gap: 12px; flex-wrap: wrap; }}
    .warning, .missing-link {{ color: var(--warning); font-weight: 700; }}
    .empty-state {{ background: var(--card); border: 1px solid var(--border); border-radius: 18px; padding: 24px; }}
    @media (max-width: 980px) {{
      .layout {{ grid-template-columns: 1fr; }}
      header {{ flex-direction: column; }}
    }}
  </style>
</head>
<body>
  <div class="shell">
    <header>
      <div>
        <h1>Grant Radar</h1>
        <p class="subtitle">Static dashboard · <span class="theme-name">Terracotta Calm</span></p>
        <p class="subtitle">Generated {html_text(snapshot.generated_at)} · env {html_text(snapshot.env)} · database {html_text(snapshot.database_path)}</p>
      </div>
      <div>
        <p><strong>{snapshot.dossier_count}</strong> dossiers · <strong>{snapshot.opportunity_count}</strong> opportunities</p>
        <p class="subtitle">Profiles: {html_text(", ".join(snapshot.profile_ids) or "none")}</p>
        <p class="subtitle">Scoring: {html_text(", ".join(snapshot.scoring_engine_versions) or "none")}</p>
      </div>
    </header>
    <section class="summary" aria-label="Bucket Summary">
      <div><strong>Bucket Summary</strong> {render_count_chips(snapshot)}</div>
      <div class="subtitle">Raw fetched {html_text(snapshot.raw_fetched_at_min or "n/a")} to {html_text(snapshot.raw_fetched_at_max or "n/a")}</div>
    </section>
    {empty_state}
    <div class="controls" aria-label="Dashboard controls">
      <label>Sort
        <select id="sortBy" onchange="sortDashboard()">
          {''.join(f'<option value="{html_text(column)}" {"selected" if column == snapshot.sort_by else ""}>{html_text(column)}</option>' for column in sorted(DASHBOARD_SORT_COLUMNS))}
        </select>
      </label>
      <label>Track
        <select id="trackFilter" onchange="filterDashboard()">
          <option value="all">all</option>
          <option value="academic">academic</option>
          <option value="startup">startup</option>
        </select>
      </label>
      <label>Bucket
        <select id="bucketFilter" onchange="filterDashboard()">
          <option value="all">all</option>
          {bucket_options}
        </select>
      </label>
      <label>Agency
        <select id="agencyFilter" onchange="filterDashboard()">
          <option value="all">all</option>
          {agency_options}
        </select>
      </label>
    </div>
    <main class="layout">
      <section class="card" aria-label="Opportunity list">
        <table id="dashboardTable">
          <thead>
            <tr>
              <th>Bucket</th>
              <th>Opportunity</th>
              <th>total_score</th>
              <th>Module Scores</th>
              <th>Caveat</th>
              <th>confidence_score</th>
              <th>Official</th>
              <th>Detail</th>
            </tr>
          </thead>
          <tbody>{rows}</tbody>
        </table>
      </section>
      <aside class="dossier-stack" aria-label="Dossier details">{details}</aside>
    </main>
  </div>
  <script>
    function scoreFromRow(row, key) {{
      if (key === 'total_score') {{
        return Number(row.children[2].textContent) || 0;
      }}
      const label = Array.from(row.querySelectorAll('.score-pill')).find(function(node) {{
        return node.textContent.indexOf(key) !== -1;
      }});
      if (!label) return 0;
      return Number(label.querySelector('strong').textContent) || 0;
    }}
    function sortDashboard() {{
      const key = document.getElementById('sortBy').value;
      const tbody = document.querySelector('#dashboardTable tbody');
      const rows = Array.from(tbody.querySelectorAll('tr'));
      rows.sort(function(a, b) {{ return scoreFromRow(b, key) - scoreFromRow(a, key); }});
      rows.forEach(function(row) {{ tbody.appendChild(row); }});
    }}
    function filterDashboard() {{
      const track = document.getElementById('trackFilter').value;
      const bucket = document.getElementById('bucketFilter').value;
      const agency = document.getElementById('agencyFilter').value;
      document.querySelectorAll('#dashboardTable tbody tr').forEach(function(row) {{
        const visible =
          (track === 'all' || row.dataset.track === track) &&
          (bucket === 'all' || row.dataset.bucket === bucket) &&
          (agency === 'all' || row.dataset.agency === agency);
        row.style.display = visible ? '' : 'none';
      }});
    }}
  </script>
</body>
</html>"""
```

- [ ] **Step 4: Run renderer tests to verify GREEN**

Run:

```bash
PYTHONPATH=src python3 -m unittest tests.test_dashboard.DashboardRendererTests -v
```

Expected: all renderer tests pass.

- [ ] **Step 5: Run dashboard test file**

Run:

```bash
PYTHONPATH=src python3 -m unittest tests.test_dashboard -v
```

Expected: all dashboard tests pass.

- [ ] **Step 6: Commit renderer**

Run:

```bash
git add src/grant_radar/dashboard.py tests/test_dashboard.py
git commit -m "feat: render static dashboard html"
```

## Task 3: Dashboard Export Runner

**Files:**
- Modify: `src/grant_radar/dashboard.py`
- Modify: `tests/test_dashboard.py`

- [ ] **Step 1: Write failing export tests**

Append to `tests/test_dashboard.py`:

```python
from grant_radar.dashboard import (
    dashboard_default_output_path,
    export_dashboard,
)


class DashboardExportTests(unittest.TestCase):
    def test_default_output_path_uses_runtime_dashboard_directory(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = initialized_paths(tmpdir)

            output = dashboard_default_output_path(paths)

        self.assertEqual(
            output,
            Path(tmpdir) / ".grant-radar" / "test" / "dashboard" / "grant-radar-dashboard.html",
        )

    def test_export_dashboard_writes_default_output_file(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = initialized_paths(tmpdir)
            insert_dossier(paths)

            summary = export_dashboard(
                paths,
                generated_at="2026-05-01T12:00:00Z",
            )

        self.assertEqual(summary.dossiers, 1)
        self.assertEqual(summary.opportunities, 1)
        self.assertEqual(summary.output_path, dashboard_default_output_path(paths))
        self.assertTrue(summary.output_path.exists())
        self.assertIn("Grant Radar", summary.output_path.read_text(encoding="utf-8"))

    def test_export_dashboard_writes_explicit_output_file(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = initialized_paths(tmpdir)
            insert_dossier(paths)
            output_path = Path(tmpdir) / "exports" / "dashboard.html"

            summary = export_dashboard(
                paths,
                output_path=output_path,
                generated_at="2026-05-01T12:00:00Z",
            )

        self.assertEqual(summary.output_path, output_path)
        self.assertTrue(output_path.exists())
        self.assertIn("NIH protein delivery", output_path.read_text(encoding="utf-8"))

    def test_export_dashboard_succeeds_for_empty_initialized_database(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = empty_initialized_paths(tmpdir)

            summary = export_dashboard(
                paths,
                generated_at="2026-05-01T12:00:00Z",
            )

        self.assertEqual(summary.dossiers, 0)
        self.assertTrue(summary.output_path.exists())
        self.assertIn("No scored dossiers found", summary.output_path.read_text(encoding="utf-8"))

    def test_export_dashboard_missing_database_does_not_create_database(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = AppPaths.from_repo_root(Path(tmpdir))

            with self.assertRaisesRegex(FileNotFoundError, "Run init-storage"):
                export_dashboard(paths)

        self.assertFalse(paths.database_path.exists())
```

- [ ] **Step 2: Run export tests to verify RED**

Run:

```bash
PYTHONPATH=src python3 -m unittest tests.test_dashboard.DashboardExportTests -v
```

Expected: import error for `dashboard_default_output_path` or `export_dashboard`.

- [ ] **Step 3: Implement export runner**

Append to `src/grant_radar/dashboard.py`:

```python
@dataclass(frozen=True)
class DashboardExportSummary:
    dossiers: int
    opportunities: int
    output_path: Path


def dashboard_default_output_path(paths: AppPaths) -> Path:
    return paths.state_dir / "dashboard" / "grant-radar-dashboard.html"


def export_dashboard(
    paths: AppPaths,
    *,
    output_path: Path | None = None,
    sort_by: str = "total_score",
    bucket: str | None = None,
    track: str = "all",
    generated_at: str | None = None,
) -> DashboardExportSummary:
    snapshot = load_dashboard_snapshot(
        paths,
        sort_by=sort_by,
        bucket=bucket,
        track=track,
        generated_at=generated_at,
    )
    html = render_dashboard_html(snapshot)
    destination = output_path or dashboard_default_output_path(paths)
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(html, encoding="utf-8")
    return DashboardExportSummary(
        dossiers=snapshot.dossier_count,
        opportunities=snapshot.opportunity_count,
        output_path=destination,
    )
```

- [ ] **Step 4: Run export tests to verify GREEN**

Run:

```bash
PYTHONPATH=src python3 -m unittest tests.test_dashboard.DashboardExportTests -v
```

Expected: all export tests pass.

- [ ] **Step 5: Run dashboard test file**

Run:

```bash
PYTHONPATH=src python3 -m unittest tests.test_dashboard -v
```

Expected: all dashboard tests pass.

- [ ] **Step 6: Commit export runner**

Run:

```bash
git add src/grant_radar/dashboard.py tests/test_dashboard.py
git commit -m "feat: export static dashboard"
```

## Task 4: Dashboard CLI

**Files:**
- Modify: `src/grant_radar/cli.py`
- Modify: `tests/test_cli.py`

- [ ] **Step 1: Write failing CLI tests**

Add these imports near the top of `tests/test_cli.py`:

```python
from grant_radar.config import AppPaths
from grant_radar.db import initialize_database
from grant_radar.eligibility_seed import seed_default_eligibility_rules
from grant_radar.repositories import MatchDossierRepository, ResearchProfileRepository
from grant_radar.score_weights_seed import seed_default_score_weights
from tests.test_match_score import (
    VALID_PROFILE,
    insert_live_opportunity,
    match_dossier,
)
from grant_radar.profiles import profile_from_dict
```

Append to `tests/test_cli.py`:

```python
def create_dashboard_cli_fixture(tmpdir):
    paths = AppPaths.from_repo_root(Path(tmpdir))
    initialize_database(paths)
    seed_default_score_weights(paths)
    seed_default_eligibility_rules(paths)
    ResearchProfileRepository(paths).upsert(profile_from_dict(VALID_PROFILE))
    opportunity_id, _opportunity, _raw = insert_live_opportunity(paths)
    MatchDossierRepository(paths).upsert(match_dossier(opportunity_id))
    return paths
```

Append these methods to `CliTests`:

```python
    def test_dashboard_export_rejects_prod_environment_before_db_access(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            result = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "grant_radar.cli",
                    "dashboard",
                    "export",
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
        self.assertIn("production dashboard exports are disabled", result.stderr)
        self.assertFalse(
            (Path(tmpdir) / ".grant-radar" / "prod" / "grant-radar.sqlite3").exists()
        )

    def test_dashboard_export_default_path_writes_html(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            create_dashboard_cli_fixture(tmpdir)

            result = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "grant_radar.cli",
                    "dashboard",
                    "export",
                    "--repo-root",
                    tmpdir,
                    "--env",
                    "test",
                ],
                check=False,
                capture_output=True,
                text=True,
                env={**os.environ, "PYTHONPATH": "src"},
            )

            output_path = (
                Path(tmpdir)
                / ".grant-radar"
                / "test"
                / "dashboard"
                / "grant-radar-dashboard.html"
            )

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Dashboard export", result.stdout)
        self.assertIn("dossiers=1", result.stdout)
        self.assertIn(str(output_path), result.stdout)
        self.assertTrue(output_path.exists())

    def test_dashboard_export_explicit_output_path_writes_html(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            create_dashboard_cli_fixture(tmpdir)
            output_path = Path(tmpdir) / "dashboard.html"

            result = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "grant_radar.cli",
                    "dashboard",
                    "export",
                    "--repo-root",
                    tmpdir,
                    "--env",
                    "test",
                    "--output",
                    str(output_path),
                    "--sort-by",
                    "scientific_fit_score",
                    "--bucket",
                    "Watch",
                    "--track",
                    "academic",
                ],
                check=False,
                capture_output=True,
                text=True,
                env={**os.environ, "PYTHONPATH": "src"},
            )

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Dashboard export", result.stdout)
        self.assertTrue(output_path.exists())
        self.assertIn("scientific_fit_score", output_path.read_text(encoding="utf-8"))

    def test_dashboard_export_missing_database_does_not_create_database(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            result = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "grant_radar.cli",
                    "dashboard",
                    "export",
                    "--repo-root",
                    tmpdir,
                    "--env",
                    "test",
                ],
                check=False,
                capture_output=True,
                text=True,
                env={**os.environ, "PYTHONPATH": "src"},
            )

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Run init-storage", result.stderr)
        self.assertFalse(
            (Path(tmpdir) / ".grant-radar" / "test" / "grant-radar.sqlite3").exists()
        )
```

- [ ] **Step 2: Run CLI tests to verify RED**

Run:

```bash
PYTHONPATH=src python3 -m unittest \
  tests.test_cli.CliTests.test_dashboard_export_rejects_prod_environment_before_db_access \
  tests.test_cli.CliTests.test_dashboard_export_default_path_writes_html \
  tests.test_cli.CliTests.test_dashboard_export_explicit_output_path_writes_html \
  tests.test_cli.CliTests.test_dashboard_export_missing_database_does_not_create_database \
  -v
```

Expected: argparse invalid choice for `dashboard`.

- [ ] **Step 3: Add CLI parser**

Modify `src/grant_radar/cli.py` imports:

```python
from grant_radar.dashboard import (
    DASHBOARD_SORT_COLUMNS,
    DashboardDataError,
    export_dashboard,
)
```

Add parser definitions in `build_parser()` after `match-dossiers`:

```python
    dashboard = subparsers.add_parser("dashboard")
    dashboard_subparsers = dashboard.add_subparsers(
        dest="dashboard_command", required=True
    )

    dashboard_export = dashboard_subparsers.add_parser("export")
    dashboard_export.add_argument("--repo-root", required=True)
    dashboard_export.add_argument("--env", choices=("test", "prod"), default="test")
    dashboard_export.add_argument("--output", default=None)
    dashboard_export.add_argument(
        "--sort-by",
        choices=tuple(sorted(DASHBOARD_SORT_COLUMNS)),
        default="total_score",
    )
    dashboard_export.add_argument(
        "--bucket",
        choices=("Apply now", "Watch", "Ignore"),
        default=None,
    )
    dashboard_export.add_argument(
        "--track",
        choices=("academic", "startup", "all"),
        default="all",
    )
```

- [ ] **Step 4: Add CLI command handling**

Add this branch in `main()` after the `match-dossiers` branch and before `live-opportunities`:

```python
    if args.command == "dashboard":
        if args.env == "prod":
            print(
                "production dashboard exports are disabled during test phase",
                file=sys.stderr,
            )
            return 1
        paths = AppPaths.from_repo_root(Path(args.repo_root), env=args.env)

        if args.dashboard_command == "export":
            try:
                summary = export_dashboard(
                    paths,
                    output_path=Path(args.output) if args.output else None,
                    sort_by=args.sort_by,
                    bucket=args.bucket,
                    track=args.track,
                )
            except (ValueError, FileNotFoundError, DashboardDataError) as error:
                print(str(error), file=sys.stderr)
                return 1
            print(
                f"Dashboard export: dossiers={summary.dossiers} "
                f"opportunities={summary.opportunities} "
                f"output={summary.output_path}"
            )
            return 0
```

Do not call `initialize_storage(paths)` in this branch.

- [ ] **Step 5: Run CLI tests to verify GREEN**

Run:

```bash
PYTHONPATH=src python3 -m unittest \
  tests.test_cli.CliTests.test_dashboard_export_rejects_prod_environment_before_db_access \
  tests.test_cli.CliTests.test_dashboard_export_default_path_writes_html \
  tests.test_cli.CliTests.test_dashboard_export_explicit_output_path_writes_html \
  tests.test_cli.CliTests.test_dashboard_export_missing_database_does_not_create_database \
  -v
```

Expected: all four dashboard CLI tests pass.

- [ ] **Step 6: Run related tests**

Run:

```bash
PYTHONPATH=src python3 -m unittest tests.test_dashboard tests.test_cli -v
```

Expected: dashboard and CLI tests pass.

- [ ] **Step 7: Commit CLI**

Run:

```bash
git add src/grant_radar/cli.py tests/test_cli.py
git commit -m "feat: add dashboard export cli"
```

## Task 5: Full Verification and Current Test DB Export

**Files:**
- No source edits expected.

- [ ] **Step 1: Run full unit tests**

Run:

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v
```

Expected: all tests pass.

- [ ] **Step 2: Ensure current test database has scored dossiers**

Run:

```bash
PYTHONPATH=src python3 -m grant_radar.cli profile check --repo-root . --env test
PYTHONPATH=src python3 -m grant_radar.cli funding-paths mine --repo-root . --env test --generated-at 2026-05-01T12:00:00Z
PYTHONPATH=src python3 -m grant_radar.cli match-dossiers score --repo-root . --env test --generated-at 2026-05-01T12:00:00Z
```

Expected: profile check exits 0; funding path mining exits 0; match dossier scoring exits 0 and reports dossier counts.

- [ ] **Step 3: Export dashboard from current test DB**

Run:

```bash
PYTHONPATH=src python3 -m grant_radar.cli dashboard export --repo-root . --env test --sort-by total_score
```

Expected: command exits 0 and writes `.grant-radar/test/dashboard/grant-radar-dashboard.html`.

- [ ] **Step 4: Inspect generated dashboard artifact**

Run:

```bash
test -f .grant-radar/test/dashboard/grant-radar-dashboard.html
rg -n "Grant Radar|Terracotta Calm|Bucket Summary|total_score|scientific_fit_score|Official source|Raw payload" .grant-radar/test/dashboard/grant-radar-dashboard.html
```

Expected: every searched term is present.

- [ ] **Step 5: Verify prod guard**

Run:

```bash
set +e
PYTHONPATH=src python3 -m grant_radar.cli dashboard export --repo-root . --env prod >/tmp/grant_radar_dashboard_prod.out 2>/tmp/grant_radar_dashboard_prod.err
guard_status=$?
set -e
printf 'prod_guard_status=%s\n' "$guard_status"
cat /tmp/grant_radar_dashboard_prod.err
```

Expected: `prod_guard_status=1` and stderr contains `production dashboard exports are disabled during test phase`.

- [ ] **Step 6: Check git status**

Run:

```bash
git status --short
```

Expected: clean working tree. Runtime output under `.grant-radar/` remains ignored.
