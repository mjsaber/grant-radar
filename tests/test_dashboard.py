import sqlite3
import tempfile
import unittest
from pathlib import Path

from grant_radar.config import AppPaths
from grant_radar.dashboard import (
    DASHBOARD_SORT_COLUMNS,
    DashboardDataError,
    dashboard_default_output_path,
    export_dashboard,
    load_dashboard_snapshot,
    render_dashboard_html,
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

    def test_score_columns_define_display_order_and_labels(self):
        from grant_radar.dashboard import SCORE_COLUMNS
        self.assertEqual(
            SCORE_COLUMNS,
            (
                ("total_score", "Total", "total_score"),
                ("scientific_fit_score", "Sci Fit", "scientific_fit_score"),
                ("historical_precedent_score", "Hist Prec", "historical_precedent_score"),
                ("eligibility_mechanism_score", "Elig Mech", "eligibility_mechanism_score"),
                ("strategic_value_score", "Strat Val", "strategic_value_score"),
                ("deadline_effort_score", "Dead Eff", "deadline_effort_score"),
                ("risk_penalty", "Risk Pen", "risk_penalty"),
                ("confidence_score", "Confidence", "confidence_score"),
            ),
        )

    def test_bucket_sort_rank_orders_apply_now_above_watch_above_ignore(self):
        from grant_radar.dashboard import BUCKET_SORT_RANK
        self.assertEqual(BUCKET_SORT_RANK["Apply now"], 3)
        self.assertEqual(BUCKET_SORT_RANK["Watch"], 2)
        self.assertEqual(BUCKET_SORT_RANK["Ignore"], 1)

    def test_format_close_date_returns_dash_for_none_and_iso_slice_otherwise(self):
        from grant_radar.dashboard import format_close_date
        self.assertEqual(format_close_date(None), "—")
        self.assertEqual(format_close_date(""), "—")
        self.assertEqual(format_close_date("2026-08-15"), "2026-08-15")
        self.assertEqual(format_close_date("2026-08-15T00:00:00Z"), "2026-08-15")

    def test_close_date_sort_key_flags_null_and_unparseable(self):
        from grant_radar.dashboard import close_date_sort_key
        self.assertEqual(close_date_sort_key(None), ("", "1"))
        self.assertEqual(close_date_sort_key(""), ("", "1"))
        self.assertEqual(close_date_sort_key("not-a-date"), ("", "1"))
        self.assertEqual(close_date_sort_key("2026-08-15"), ("2026-08-15", "0"))
        self.assertEqual(close_date_sort_key("2026-08-15T00:00:00Z"), ("2026-08-15", "0"))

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
        self.assertEqual(
            loaded.matched_deer_sources, ("deer-wiki/topics/cns-delivery.md",)
        )
        self.assertEqual(
            loaded.precedent_award_links, ("https://reporter.nih.gov/search/12345",)
        )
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

    def test_snapshot_uses_latest_scoring_snapshot_by_default(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = initialized_paths(tmpdir)
            opportunity_id, _opportunity, _raw = insert_live_opportunity(paths)
            repository = MatchDossierRepository(paths)
            repository.upsert(
                match_dossier(
                    opportunity_id,
                    total_score=40.0,
                    generated_at="2026-04-28T12:00:00Z",
                )
            )
            repository.upsert(
                match_dossier(
                    opportunity_id,
                    total_score=90.0,
                    generated_at="2026-05-01T12:00:00Z",
                )
            )

            snapshot = load_dashboard_snapshot(paths)

        self.assertEqual(snapshot.dossier_count, 1)
        self.assertEqual(snapshot.dossiers[0].total_score, 90.0)
        self.assertEqual(snapshot.dossiers[0].scored_at, "2026-05-01T12:00:00Z")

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


class DashboardTheadTests(unittest.TestCase):
    def test_sortable_th_contains_button_and_aria_sort_none_by_default(self):
        from grant_radar.dashboard import render_sortable_th
        html = render_sortable_th("total-score", "number", "Total", "total_score", code_token=True)
        self.assertIn('<th', html)
        self.assertIn('data-sort-key="total-score"', html)
        self.assertIn('data-sort-type="number"', html)
        self.assertIn('aria-sort="none"', html)
        self.assertIn('<button type="button"', html)
        self.assertIn('title="total_score"', html)
        self.assertIn('translate="no"', html)
        self.assertIn('<span class="sort-label"', html)
        self.assertIn('Total', html)
        self.assertIn('<span class="sort-indicator" aria-hidden="true"', html)

    def test_sortable_th_omits_translate_no_for_non_code_token_headers(self):
        from grant_radar.dashboard import render_sortable_th
        html = render_sortable_th("bucket", "string", "Bucket", "Bucket")
        self.assertNotIn('translate="no"', html)

    def test_render_dashboard_thead_emits_14_columns_in_documented_order(self):
        from grant_radar.dashboard import render_dashboard_thead
        html = render_dashboard_thead()
        # Sortable column labels appear in order
        ordered_labels = [
            "Bucket", "Opportunity", "Close Date",
            "Total", "Sci Fit", "Hist Prec", "Elig Mech",
            "Strat Val", "Dead Eff", "Risk Pen", "Confidence",
            "Caveat", "Official", "Detail",
        ]
        last_index = -1
        for label in ordered_labels:
            index = html.find(f">{label}<")
            self.assertGreater(
                index, last_index,
                f"label {label!r} missing or out of order in <thead>",
            )
            last_index = index
        # Exactly 14 <th> cells
        self.assertEqual(html.count("<th>") + html.count("<th "), 14)
        # Wrapped in <thead>...</thead>
        self.assertTrue(html.startswith("<thead>") and html.endswith("</thead>"))
        # 12 sortable, 2 non-sortable
        self.assertEqual(html.count("data-sort-key="), 12)
        self.assertEqual(html.count('<button type="button"'), 12)
        # Close Date is a date type
        self.assertIn('data-sort-key="close-date"', html)
        self.assertIn('data-sort-type="date"', html)
        # Official and Detail are non-sortable
        self.assertNotIn('data-sort-key="official"', html)
        self.assertNotIn('data-sort-key="detail"', html)

    def test_render_dashboard_thead_score_headers_have_translate_no(self):
        from grant_radar.dashboard import render_dashboard_thead
        html = render_dashboard_thead()
        # Each score-column button is translate="no". Check one representative score header.
        # The Confidence button must be translate="no" (code-token tooltip).
        confidence_th_start = html.find('data-sort-key="confidence-score"')
        confidence_th_end = html.find("</th>", confidence_th_start)
        confidence_th_html = html[confidence_th_start:confidence_th_end]
        self.assertIn('translate="no"', confidence_th_html)
        # The Opportunity button is NOT translate="no"
        opportunity_th_start = html.find('data-sort-key="opportunity"')
        opportunity_th_end = html.find("</th>", opportunity_th_start)
        opportunity_th_html = html[opportunity_th_start:opportunity_th_end]
        self.assertNotIn('translate="no"', opportunity_th_html)


class DashboardRowSortAttrsTests(unittest.TestCase):
    def _dossier(self, **overrides):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = initialized_paths(tmpdir)
            insert_dossier(
                paths,
                opportunity=live_opportunity(
                    title="Sample title for sort",
                    close_date=overrides.get("close_date", "2026-08-15"),
                    source_record_id=overrides.get("source_record_id", "opp-sort"),
                    parsed_fields_hash=overrides.get("parsed_fields_hash", "f" * 64),
                ),
                raw=raw_record(source_record_id=overrides.get("source_record_id", "opp-sort")),
                dossier_overrides={k: v for k, v in overrides.items() if k in {
                    "bucket", "total_score", "scientific_fit_score",
                    "historical_precedent_score", "eligibility_mechanism_score",
                    "strategic_value_score", "deadline_effort_score",
                    "risk_penalty", "confidence_score",
                    "eligibility_caveats_json",
                }},
            )
            snapshot = load_dashboard_snapshot(paths)
        return snapshot.dossiers[0]

    def test_build_row_sort_attrs_includes_all_sortable_dimensions(self):
        from grant_radar.dashboard import build_row_sort_attrs
        dossier = self._dossier(bucket="Apply now", close_date="2026-08-15")
        attrs = build_row_sort_attrs(dossier)
        self.assertIn('data-sort-bucket="3"', attrs)
        self.assertIn('data-sort-opportunity="sample title for sort"', attrs)
        self.assertIn('data-sort-close-date="2026-08-15"', attrs)
        self.assertIn('data-sort-close-date-null="0"', attrs)
        self.assertIn('data-sort-total-score=', attrs)
        self.assertIn('data-sort-scientific-fit-score=', attrs)
        self.assertIn('data-sort-historical-precedent-score=', attrs)
        self.assertIn('data-sort-eligibility-mechanism-score=', attrs)
        self.assertIn('data-sort-strategic-value-score=', attrs)
        self.assertIn('data-sort-deadline-effort-score=', attrs)
        self.assertIn('data-sort-risk-penalty=', attrs)
        self.assertIn('data-sort-confidence-score=', attrs)
        self.assertIn('data-sort-caveat=', attrs)

    def test_build_row_sort_attrs_marks_null_close_date(self):
        from grant_radar.dashboard import build_row_sort_attrs
        dossier = self._dossier(close_date=None)
        attrs = build_row_sort_attrs(dossier)
        self.assertIn('data-sort-close-date=""', attrs)
        self.assertIn('data-sort-close-date-null="1"', attrs)


class DashboardRowRenderTests(unittest.TestCase):
    def _snapshot_with_dossier(self, **overrides):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = initialized_paths(tmpdir)
            insert_dossier(
                paths,
                opportunity=live_opportunity(
                    title="Very Long Opportunity Title For Wrapping",
                    close_date=overrides.get("close_date", "2026-08-15"),
                    source_record_id="opp-row",
                    parsed_fields_hash="a" * 64,
                ),
                raw=raw_record(source_record_id="opp-row"),
            )
            return load_dashboard_snapshot(paths, generated_at="2026-05-01T12:00:00Z")

    def test_row_emits_close_date_cell_with_iso_format(self):
        from grant_radar.dashboard import render_dossier_row
        snapshot = self._snapshot_with_dossier(close_date="2026-08-15")
        html = render_dossier_row(snapshot.dossiers[0], 0)
        self.assertIn('<td class="close-date-cell">2026-08-15</td>', html)

    def test_row_close_date_cell_shows_dash_when_null(self):
        from grant_radar.dashboard import render_dossier_row
        snapshot = self._snapshot_with_dossier(close_date=None)
        html = render_dossier_row(snapshot.dossiers[0], 0)
        self.assertIn('<td class="close-date-cell">—</td>', html)
        self.assertIn('data-sort-close-date-null="1"', html)

    def test_row_emits_eight_score_cells_with_score_cell_class(self):
        from grant_radar.dashboard import render_dossier_row
        snapshot = self._snapshot_with_dossier()
        html = render_dossier_row(snapshot.dossiers[0], 0)
        self.assertEqual(html.count('class="score-cell"'), 8)

    def test_row_drops_score_grid_block_from_tbody(self):
        from grant_radar.dashboard import render_dossier_row
        snapshot = self._snapshot_with_dossier()
        html = render_dossier_row(snapshot.dossiers[0], 0)
        self.assertNotIn('class="compact-scores"', html)
        self.assertNotIn('class="score-grid"', html)

    def test_row_opportunity_subline_does_not_mention_close(self):
        from grant_radar.dashboard import render_dossier_row
        snapshot = self._snapshot_with_dossier()
        html = render_dossier_row(snapshot.dossiers[0], 0)
        # The sub-line is the muted div inside the opportunity cell.
        muted_start = html.find('<div class="muted">')
        muted_end = html.find('</div>', muted_start)
        muted = html[muted_start:muted_end]
        self.assertNotIn("close", muted)

    def test_row_carries_data_sort_attributes(self):
        from grant_radar.dashboard import render_dossier_row
        snapshot = self._snapshot_with_dossier()
        html = render_dossier_row(snapshot.dossiers[0], 0)
        for key in (
            "data-sort-bucket",
            "data-sort-opportunity",
            "data-sort-close-date",
            "data-sort-close-date-null",
            "data-sort-total-score",
            "data-sort-scientific-fit-score",
            "data-sort-historical-precedent-score",
            "data-sort-eligibility-mechanism-score",
            "data-sort-strategic-value-score",
            "data-sort-deadline-effort-score",
            "data-sort-risk-penalty",
            "data-sort-confidence-score",
            "data-sort-caveat",
        ):
            self.assertIn(key, html)


class DashboardHtmlWiringTests(unittest.TestCase):
    def _snapshot(self, sort_by="total_score"):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = initialized_paths(tmpdir)
            insert_dossier(paths)
            return load_dashboard_snapshot(
                paths,
                sort_by=sort_by,
                generated_at="2026-05-01T12:00:00Z",
            )

    def test_html_uses_render_dashboard_thead(self):
        snapshot = self._snapshot()
        html = render_dashboard_html(snapshot)
        self.assertIn('data-sort-key="close-date"', html)
        self.assertIn('data-sort-key="total-score"', html)
        self.assertIn('data-sort-key="bucket"', html)

    def test_html_drops_sort_dropdown_markup(self):
        snapshot = self._snapshot()
        html = render_dashboard_html(snapshot)
        self.assertNotIn('id="sortBy"', html)
        self.assertNotIn('<label>Sort', html)
        self.assertNotIn('onchange="sortDashboard()"', html)

    def test_html_sets_data_initial_sort_on_table_from_snapshot_sort_by(self):
        snapshot = self._snapshot(sort_by="scientific_fit_score")
        html = render_dashboard_html(snapshot)
        self.assertIn('id="dashboardTable"', html)
        self.assertIn('data-initial-sort="scientific-fit-score"', html)


class DashboardSortJsTests(unittest.TestCase):
    def _html(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = initialized_paths(tmpdir)
            insert_dossier(paths)
            snapshot = load_dashboard_snapshot(paths, generated_at="2026-05-01T12:00:00Z")
        return render_dashboard_html(snapshot)

    def test_html_contains_new_sort_js_functions(self):
        html = self._html()
        self.assertIn("function initDashboardSort", html)
        self.assertIn("function applySort", html)

    def test_html_drops_old_sort_js(self):
        html = self._html()
        self.assertNotIn("function sortDashboard", html)
        self.assertNotIn("function scoreFromRow", html)

    def test_html_keeps_filter_js(self):
        html = self._html()
        self.assertIn("function filterDashboard", html)

    def test_html_registers_init_on_dom_ready(self):
        html = self._html()
        self.assertIn("DOMContentLoaded", html)
        self.assertIn("initDashboardSort", html)


class DashboardCssTests(unittest.TestCase):
    def _html(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = initialized_paths(tmpdir)
            insert_dossier(paths)
            snapshot = load_dashboard_snapshot(paths, generated_at="2026-05-01T12:00:00Z")
        return render_dashboard_html(snapshot)

    def test_score_cells_use_tabular_numerals(self):
        html = self._html()
        self.assertIn(".score-cell", html)
        self.assertIn("font-variant-numeric: tabular-nums", html)

    def test_sort_button_has_hover_focus_visible_and_touch_action(self):
        html = self._html()
        self.assertIn(".sort-button:hover", html)
        self.assertIn(".sort-button:focus-visible", html)
        self.assertIn("touch-action: manipulation", html)

    def test_opportunity_column_is_sticky(self):
        html = self._html()
        self.assertIn("position: sticky", html)
        # Sticky applied to the opportunity th and td. We check the selectors are present.
        self.assertIn(".opportunity-cell", html)

    def test_opportunity_title_wraps_long_tokens(self):
        html = self._html()
        self.assertIn("overflow-wrap", html)

    def test_sort_indicator_has_fixed_width(self):
        html = self._html()
        self.assertIn(".sort-indicator", html)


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
        self.assertIn("function initDashboardSort", html)
        self.assertIn("function applySort", html)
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

    def test_render_html_does_not_link_non_http_external_urls(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = initialized_paths(tmpdir)
            insert_dossier(
                paths,
                dossier_overrides={
                    "precedent_award_links_json": ("javascript:alert(1)",),
                },
            )
            snapshot = load_dashboard_snapshot(paths)

        html = render_dashboard_html(snapshot)

        self.assertNotIn('href="javascript:alert(1)"', html)
        self.assertIn("Untrusted link", html)
        self.assertIn("javascript:alert(1)", html)

    def test_render_html_empty_state_mentions_scoring_and_profile_when_missing(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = empty_initialized_paths(tmpdir)
            snapshot = load_dashboard_snapshot(paths)

        html = render_dashboard_html(snapshot)

        self.assertIn("No scored dossiers found", html)
        self.assertIn("match-dossiers score", html)
        self.assertIn("profile import", html)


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
