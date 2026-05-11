# Dashboard Column-Click Sort and Close Date Column Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace the dashboard Sort dropdown with click-to-sort column headers, lift `close_date` into its own column, and expand the compact Module Scores cell into eight individually-sortable score columns.

**Architecture:** A single Python module (`src/grant_radar/dashboard.py`) renders a self-contained static HTML file from a `DashboardSnapshot`. All CSS and JS is inlined. Sort state is driven by client-side JS reading `data-sort-*` attributes on `<tr>` rows; semantic `<button>` inside each sortable `<th>` provides keyboard/screen-reader access; `aria-sort` exposes the active column/direction.

**Tech Stack:** Python 3 stdlib only for rendering. Vanilla JS (no library). Plain CSS, inline in the generated HTML.

**Source spec:** `docs/superpowers/specs/2026-05-10-dashboard-column-sort-design.md`

**Background — files involved:**

- `src/grant_radar/dashboard.py` — single rendering module. The module currently has:
  - `DASHBOARD_SORT_COLUMNS` (set of allowed `--sort-by` keys; **kept unchanged**).
  - `render_dossier_row(dossier, index) -> str` at lines 466–487 (current 8-column row).
  - `render_dashboard_html(snapshot) -> str` at lines 504–706 (full HTML; contains inline CSS lines ~533–606, controls toolbar with `sort_options` lines 627–651, current 8-col `<thead>` lines 656–667, inline JS with `sortDashboard` lines 674–704).
  - `render_score_grid(dossier)` at lines 369–386 (the compact module-score block). **Keep this function** — the right-side dossier detail pane still uses it. Only the table-row use is removed.
  - `html_text`, `score_value`, `external_link` helpers stay as is.
- `tests/test_dashboard.py` — existing tests of view model, renderer, export. We extend with new assertions and update existing assertions that referenced the old structure.
- `tests/test_match_score.py` — provides `live_opportunity`, `match_dossier`, `raw_record`, `insert_live_opportunity`, `initialized_paths` helpers used by dashboard tests. Existing fixture uses `close_date="2026-06-30"`. Do **not** modify this file.
- Project uses `uv` for running Python and tests (per `~/.claude/CLAUDE.md`). Test command: `uv run pytest tests/test_dashboard.py -v`.

**Naming conventions used below:**

- HTML5 dataset attribute names use hyphens only (`data-sort-total-score`, not `data-sort-total_score`).
- `score-column-key` is the Python attribute name (e.g. `total_score`) with underscores replaced by hyphens (e.g. `total-score`). Used in `data-sort-key` on `<th>` and as the suffix of `data-sort-*` on `<tr>`.

---

## File Structure

All changes are in two files:

- **Modify** `src/grant_radar/dashboard.py` — add helpers, replace `<thead>` and row markup, drop dropdown, replace JS, update CSS.
- **Modify** `tests/test_dashboard.py` — add new tests, update obsolete assertions.

No new files. The module stays single-responsibility (dashboard rendering); no need to split it for this change.

---

## Task 1: Add `SCORE_COLUMNS` constant

**Files:**
- Modify: `src/grant_radar/dashboard.py` (add near `DASHBOARD_SORT_COLUMNS` at top of module)
- Test: `tests/test_dashboard.py` (new test in `DashboardReadModelTests`)

A constant tuple describes the eight numeric columns in display order: dossier attribute name, short header label, full code-token label (used for `<th title>` tooltips). Used by both the row renderer and the thead renderer.

- [ ] **Step 1: Write the failing test**

Add to `tests/test_dashboard.py` inside `DashboardReadModelTests`:

```python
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
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `uv run pytest tests/test_dashboard.py::DashboardReadModelTests::test_score_columns_define_display_order_and_labels -v`
Expected: FAIL with `ImportError: cannot import name 'SCORE_COLUMNS'`.

- [ ] **Step 3: Add the constant**

In `src/grant_radar/dashboard.py`, just below `DASHBOARD_TRACKS`, add:

```python
SCORE_COLUMNS: tuple[tuple[str, str, str], ...] = (
    ("total_score", "Total", "total_score"),
    ("scientific_fit_score", "Sci Fit", "scientific_fit_score"),
    ("historical_precedent_score", "Hist Prec", "historical_precedent_score"),
    ("eligibility_mechanism_score", "Elig Mech", "eligibility_mechanism_score"),
    ("strategic_value_score", "Strat Val", "strategic_value_score"),
    ("deadline_effort_score", "Dead Eff", "deadline_effort_score"),
    ("risk_penalty", "Risk Pen", "risk_penalty"),
    ("confidence_score", "Confidence", "confidence_score"),
)
```

- [ ] **Step 4: Run the test to verify it passes**

Run: `uv run pytest tests/test_dashboard.py::DashboardReadModelTests::test_score_columns_define_display_order_and_labels -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add src/grant_radar/dashboard.py tests/test_dashboard.py
git commit -m "feat(dashboard): add SCORE_COLUMNS constant for sortable score columns"
```

---

## Task 2: Add `BUCKET_SORT_RANK` mapping

**Files:**
- Modify: `src/grant_radar/dashboard.py`
- Test: `tests/test_dashboard.py`

`Apply now` is the most actionable bucket; ranked highest so descending sort surfaces it first.

- [ ] **Step 1: Write the failing test**

Add to `DashboardReadModelTests`:

```python
def test_bucket_sort_rank_orders_apply_now_above_watch_above_ignore(self):
    from grant_radar.dashboard import BUCKET_SORT_RANK
    self.assertEqual(BUCKET_SORT_RANK["Apply now"], 3)
    self.assertEqual(BUCKET_SORT_RANK["Watch"], 2)
    self.assertEqual(BUCKET_SORT_RANK["Ignore"], 1)
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `uv run pytest tests/test_dashboard.py::DashboardReadModelTests::test_bucket_sort_rank_orders_apply_now_above_watch_above_ignore -v`
Expected: FAIL with `ImportError: cannot import name 'BUCKET_SORT_RANK'`.

- [ ] **Step 3: Add the constant**

In `src/grant_radar/dashboard.py`, below `SCORE_COLUMNS`, add:

```python
BUCKET_SORT_RANK: dict[str, int] = {
    "Apply now": 3,
    "Watch": 2,
    "Ignore": 1,
}
```

- [ ] **Step 4: Run the test to verify it passes**

Run: `uv run pytest tests/test_dashboard.py::DashboardReadModelTests::test_bucket_sort_rank_orders_apply_now_above_watch_above_ignore -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add src/grant_radar/dashboard.py tests/test_dashboard.py
git commit -m "feat(dashboard): add bucket sort rank for desc-first column sort"
```

---

## Task 3: Add `format_close_date` and `close_date_sort_key` helpers

**Files:**
- Modify: `src/grant_radar/dashboard.py`
- Test: `tests/test_dashboard.py`

`format_close_date` returns the visible cell text (ISO `YYYY-MM-DD` or `—`). `close_date_sort_key` returns a `(sort_value, null_marker)` tuple where `null_marker` is `"1"` for missing/unparseable and `"0"` otherwise. ISO regex check guarantees `data-sort-close-date` is lexically sortable.

- [ ] **Step 1: Write the failing test**

Add to `DashboardReadModelTests`:

```python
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
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `uv run pytest tests/test_dashboard.py::DashboardReadModelTests::test_format_close_date_returns_dash_for_none_and_iso_slice_otherwise tests/test_dashboard.py::DashboardReadModelTests::test_close_date_sort_key_flags_null_and_unparseable -v`
Expected: FAIL with `ImportError`.

- [ ] **Step 3: Add the helpers**

In `src/grant_radar/dashboard.py`, near the top alongside `utc_now_timestamp`, add:

```python
import re

ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def format_close_date(value: str | None) -> str:
    if not value:
        return "—"
    candidate = value[:10]
    if ISO_DATE_RE.match(candidate):
        return candidate
    return value


def close_date_sort_key(value: str | None) -> tuple[str, str]:
    if not value:
        return ("", "1")
    candidate = value[:10]
    if ISO_DATE_RE.match(candidate):
        return (candidate, "0")
    return ("", "1")
```

Note: `import re` may already be present near the top; if not, add it to the import block. Do not duplicate.

- [ ] **Step 4: Run the tests to verify they pass**

Run: `uv run pytest tests/test_dashboard.py::DashboardReadModelTests::test_format_close_date_returns_dash_for_none_and_iso_slice_otherwise tests/test_dashboard.py::DashboardReadModelTests::test_close_date_sort_key_flags_null_and_unparseable -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add src/grant_radar/dashboard.py tests/test_dashboard.py
git commit -m "feat(dashboard): add close_date format and sort-key helpers"
```

---

## Task 4: Add `render_sortable_th` and `render_dashboard_thead`

**Files:**
- Modify: `src/grant_radar/dashboard.py`
- Test: `tests/test_dashboard.py` (new test class `DashboardTheadTests`)

`render_sortable_th` produces a `<th>` containing a `<button type="button">` and an `aria-hidden` indicator span. `render_dashboard_thead` returns the full `<thead>` for the 14-column table.

- [ ] **Step 1: Write the failing tests**

Add to `tests/test_dashboard.py` (place after `DashboardReadModelTests`, before `DashboardRendererTests`):

```python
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
        self.assertEqual(html.count("<th"), 14)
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
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `uv run pytest tests/test_dashboard.py::DashboardTheadTests -v`
Expected: FAIL with `ImportError`.

- [ ] **Step 3: Add the renderers**

In `src/grant_radar/dashboard.py`, add (place near other render helpers, e.g. just above `render_dossier_row`):

```python
def render_sortable_th(
    key: str,
    type_: str,
    short_label: str,
    full_label: str,
    *,
    code_token: bool = False,
) -> str:
    no_translate = ' translate="no"' if code_token else ""
    return (
        f'<th class="sortable-header" data-sort-key="{key}" '
        f'data-sort-type="{type_}" aria-sort="none">'
        f'<button type="button" class="sort-button" '
        f'title="{html_text(full_label)}"{no_translate}>'
        f'<span class="sort-label">{html_text(short_label)}</span>'
        f'<span class="sort-indicator" aria-hidden="true">▾</span>'
        f"</button>"
        f"</th>"
    )


def render_dashboard_thead() -> str:
    parts: list[str] = ["<thead><tr>"]
    parts.append(render_sortable_th("bucket", "string", "Bucket", "Bucket"))
    parts.append(render_sortable_th("opportunity", "string", "Opportunity", "Opportunity title"))
    parts.append(render_sortable_th("close-date", "date", "Close Date", "Close date (YYYY-MM-DD)"))
    for column_name, short_label, full_label in SCORE_COLUMNS:
        key = column_name.replace("_", "-")
        parts.append(
            render_sortable_th(key, "number", short_label, full_label, code_token=True)
        )
    parts.append(render_sortable_th("caveat", "number", "Caveat", "Eligibility caveat present"))
    parts.append("<th>Official</th>")
    parts.append("<th>Detail</th>")
    parts.append("</tr></thead>")
    return "".join(parts)
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `uv run pytest tests/test_dashboard.py::DashboardTheadTests -v`
Expected: PASS for all four tests.

- [ ] **Step 5: Commit**

```bash
git add src/grant_radar/dashboard.py tests/test_dashboard.py
git commit -m "feat(dashboard): render 14-column sortable thead with semantic buttons"
```

---

## Task 5: Add `build_row_sort_attrs` helper

**Files:**
- Modify: `src/grant_radar/dashboard.py`
- Test: `tests/test_dashboard.py`

Builds the space-separated `data-sort-*` attribute string emitted on each `<tr>`. Encapsulates: bucket rank, casefolded title, ISO close date with null marker, fixed-precision score values, caveat 0/1.

- [ ] **Step 1: Write the failing test**

Add to `tests/test_dashboard.py` (still inside `DashboardTheadTests` or a new `DashboardRowSortAttrsTests` — pick the latter for clarity):

```python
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
```

Note: this test uses the existing `insert_dossier`/`live_opportunity`/`raw_record` helpers already imported at top of `tests/test_dashboard.py`. If `live_opportunity` does not accept `close_date=None`, fall back to leaving it out and the database will reflect whatever default the fixture provides — adjust the assertion to match. The plan does not require modifying `tests/test_match_score.py`.

- [ ] **Step 2: Run the tests to verify they fail**

Run: `uv run pytest tests/test_dashboard.py::DashboardRowSortAttrsTests -v`
Expected: FAIL with `ImportError`.

- [ ] **Step 3: Add the helper**

In `src/grant_radar/dashboard.py`, place near `render_sortable_th`:

```python
def format_sort_score(value: float) -> str:
    return f"{value:.4f}"


def build_row_sort_attrs(dossier: DashboardDossier) -> str:
    bucket_rank = BUCKET_SORT_RANK.get(dossier.bucket, 0)
    title_key = dossier.title.casefold()
    close_value, close_null = close_date_sort_key(dossier.close_date)
    caveat_flag = "1" if dossier.eligibility_caveats else "0"
    parts: list[str] = [
        f'data-sort-bucket="{bucket_rank}"',
        f'data-sort-opportunity="{html_text(title_key)}"',
        f'data-sort-close-date="{html_text(close_value)}"',
        f'data-sort-close-date-null="{close_null}"',
    ]
    for column_name, _, _ in SCORE_COLUMNS:
        key = column_name.replace("_", "-")
        value = format_sort_score(getattr(dossier, column_name))
        parts.append(f'data-sort-{key}="{value}"')
    parts.append(f'data-sort-caveat="{caveat_flag}"')
    return " ".join(parts)
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `uv run pytest tests/test_dashboard.py::DashboardRowSortAttrsTests -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add src/grant_radar/dashboard.py tests/test_dashboard.py
git commit -m "feat(dashboard): emit per-row data-sort attributes for client sort"
```

---

## Task 6: Rewrite `render_dossier_row` for the 14-column layout

**Files:**
- Modify: `src/grant_radar/dashboard.py` (lines 466–487 currently)
- Test: `tests/test_dashboard.py` (new test class `DashboardRowRenderTests`)

The row gains a Close Date `<td>`, eight score `<td>`s (one per column in `SCORE_COLUMNS`), and `data-sort-*` attributes. The compact `score-grid` block leaves the table rows but stays in the dossier detail pane. The Opportunity sub-line drops `· close <date>`.

- [ ] **Step 1: Write the failing tests**

Add a new test class to `tests/test_dashboard.py`:

```python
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
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `uv run pytest tests/test_dashboard.py::DashboardRowRenderTests -v`
Expected: FAIL (the new assertions don't yet match the existing row markup).

- [ ] **Step 3: Replace `render_dossier_row`**

In `src/grant_radar/dashboard.py`, replace the existing `render_dossier_row` (current lines ~466–487) with:

```python
def render_dossier_row(dossier: DashboardDossier, index: int) -> str:
    agency = dossier.agency or "Unknown"
    mechanism = dossier.mechanism or "Unknown mechanism"
    caveat = "Yes" if dossier.eligibility_caveats else "No"
    close_display = format_close_date(dossier.close_date)
    sort_attrs = build_row_sort_attrs(dossier)
    score_cells = "".join(
        f'<td class="score-cell">{score_value(getattr(dossier, name))}</td>'
        for name, _, _ in SCORE_COLUMNS
    )
    return f"""
    <tr data-track="{html_text(dossier.track)}"
        data-bucket="{html_text(dossier.bucket)}"
        data-agency="{html_text(agency)}"
        {sort_attrs}>
      <td><span class="bucket-label">{html_text(dossier.bucket)}</span></td>
      <td class="opportunity-cell">
        <strong>{html_text(dossier.title)}</strong>
        <div class="muted">{html_text(dossier.track)} · {html_text(agency)} · {html_text(mechanism)}</div>
      </td>
      <td class="close-date-cell">{html_text(close_display)}</td>
      {score_cells}
      <td>{html_text(caveat)}</td>
      <td>{external_link(dossier.official_opportunity_link, "Open")}</td>
      <td><a href="#dossier-{index}">Dossier</a></td>
    </tr>
    """
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `uv run pytest tests/test_dashboard.py::DashboardRowRenderTests -v`
Expected: PASS for all six tests.

- [ ] **Step 5: Commit**

```bash
git add src/grant_radar/dashboard.py tests/test_dashboard.py
git commit -m "feat(dashboard): rewrite dossier row for 14-column sortable layout"
```

---

## Task 7: Wire `<thead>`, drop Sort dropdown, set `data-initial-sort`

**Files:**
- Modify: `src/grant_radar/dashboard.py` (`render_dashboard_html`, currently lines 504–706)
- Test: `tests/test_dashboard.py`

Replace the inline 8-column `<thead>` with a call to `render_dashboard_thead()`. Remove the `<label>Sort` block and the `sort_options` variable. Wrap the `<table>` in a scrollable container and add `id="dashboardTable"` plus `data-initial-sort` (hyphenated form of `snapshot.sort_by`).

- [ ] **Step 1: Write the failing tests**

Add a new test class:

```python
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
        self.assertNotIn('sortDashboard()', html)

    def test_html_sets_data_initial_sort_on_table_from_snapshot_sort_by(self):
        snapshot = self._snapshot(sort_by="scientific_fit_score")
        html = render_dashboard_html(snapshot)
        self.assertIn('id="dashboardTable"', html)
        self.assertIn('data-initial-sort="scientific-fit-score"', html)
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `uv run pytest tests/test_dashboard.py::DashboardHtmlWiringTests -v`
Expected: FAIL (table still has old `<thead>` and dropdown markup).

- [ ] **Step 3: Update `render_dashboard_html`**

In `src/grant_radar/dashboard.py`:

a) Find and **remove** the `sort_options = "".join(...)` block (currently lines ~522–526).

b) In the f-string that builds the page, find the controls toolbar (currently around lines 627–651) and remove the `<label>Sort ...</label>` block:

```python
    <div class="controls" aria-label="Dashboard controls">
      <label>Sort
        <select id="sortBy" onchange="sortDashboard()">
          {sort_options}
        </select>
      </label>
      <label>Track
```

The replacement begins the controls bar at the `<label>Track` block:

```python
    <div class="controls" aria-label="Dashboard controls">
      <label>Track
```

c) Find the table block (currently around lines 654–669):

```python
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
```

Replace with:

```python
      <section class="card" aria-label="Opportunity list">
        <div class="table-scroll">
          <table id="dashboardTable" data-initial-sort="{initial_sort_key}">
            {thead}
            <tbody>{rows}</tbody>
          </table>
        </div>
      </section>
```

d) Just above the return statement in `render_dashboard_html`, compute the new variables:

```python
    thead = render_dashboard_thead()
    initial_sort_key = snapshot.sort_by.replace("_", "-")
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `uv run pytest tests/test_dashboard.py::DashboardHtmlWiringTests -v`
Expected: PASS for all three tests.

- [ ] **Step 5: Commit**

```bash
git add src/grant_radar/dashboard.py tests/test_dashboard.py
git commit -m "feat(dashboard): wire 14-col thead and drop sort dropdown"
```

---

## Task 8: Replace inline sort JS with `initDashboardSort` + `applySort`

**Files:**
- Modify: `src/grant_radar/dashboard.py` (inline JS block currently lines ~674–704)
- Test: `tests/test_dashboard.py`

Replace `scoreFromRow` and `sortDashboard` with `initDashboardSort` (called on `DOMContentLoaded`) and `applySort` (the core sort+update routine). `filterDashboard` stays.

- [ ] **Step 1: Write the failing tests**

Add a new test class:

```python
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
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `uv run pytest tests/test_dashboard.py::DashboardSortJsTests -v`
Expected: FAIL (`initDashboardSort` not yet in HTML).

- [ ] **Step 3: Replace the inline `<script>` block**

In `src/grant_radar/dashboard.py`, find the existing `<script>...</script>` block in `render_dashboard_html` (currently ~lines 674–704) and replace its body so the script tag content becomes:

```js
    function datasetKey(sortKey) {
      return 'sort' + sortKey.split('-').map(function(p) {
        return p.charAt(0).toUpperCase() + p.slice(1);
      }).join('');
    }
    function compareRows(a, b, attr, type, direction) {
      var aNull = a.dataset[attr + 'Null'] === '1';
      var bNull = b.dataset[attr + 'Null'] === '1';
      if (aNull && bNull) return 0;
      if (aNull) return 1;
      if (bNull) return -1;
      var av = a.dataset[attr];
      var bv = b.dataset[attr];
      var cmp;
      if (type === 'number') {
        cmp = parseFloat(av) - parseFloat(bv);
      } else {
        cmp = av < bv ? -1 : av > bv ? 1 : 0;
      }
      return direction === 'descending' ? -cmp : cmp;
    }
    function applySort(key, direction) {
      var table = document.getElementById('dashboardTable');
      if (!table) return;
      var headers = table.querySelectorAll('th.sortable-header');
      var activeTh = null;
      headers.forEach(function(th) {
        var indicator = th.querySelector('.sort-indicator');
        if (th.dataset.sortKey === key) {
          th.setAttribute('aria-sort', direction);
          if (indicator) indicator.textContent = direction === 'descending' ? '▼' : '▲';
          activeTh = th;
        } else {
          th.setAttribute('aria-sort', 'none');
          if (indicator) indicator.textContent = '▾';
        }
      });
      if (!activeTh) return;
      var type = activeTh.dataset.sortType;
      var attr = datasetKey(key);
      var tbody = table.querySelector('tbody');
      var rows = Array.prototype.slice.call(tbody.querySelectorAll('tr'));
      rows.sort(function(a, b) {
        return compareRows(a, b, attr, type, direction);
      });
      rows.forEach(function(row) { tbody.appendChild(row); });
    }
    function initDashboardSort() {
      var table = document.getElementById('dashboardTable');
      if (!table) return;
      var initialKey = table.dataset.initialSort || 'total-score';
      table.querySelectorAll('th.sortable-header').forEach(function(th) {
        var button = th.querySelector('.sort-button');
        if (!button) return;
        button.addEventListener('click', function() {
          var current = th.getAttribute('aria-sort');
          var direction = current === 'descending' ? 'ascending' : 'descending';
          applySort(th.dataset.sortKey, direction);
        });
      });
      applySort(initialKey, 'descending');
    }
    function filterDashboard() {
      var track = document.getElementById('trackFilter').value;
      var bucket = document.getElementById('bucketFilter').value;
      var agency = document.getElementById('agencyFilter').value;
      document.querySelectorAll('#dashboardTable tbody tr').forEach(function(row) {
        var visible =
          (track === 'all' || row.dataset.track === track) &&
          (bucket === 'all' || row.dataset.bucket === bucket) &&
          (agency === 'all' || row.dataset.agency === agency);
        row.style.display = visible ? '' : 'none';
      });
    }
    document.addEventListener('DOMContentLoaded', initDashboardSort);
```

The surrounding `<script>` open/close tags stay. Note: this content is inside a Python f-string, so curly braces in JS object literals (none above) would need doubling, but the JS above uses none, so it pastes as-is.

- [ ] **Step 4: Run the tests to verify they pass**

Run: `uv run pytest tests/test_dashboard.py::DashboardSortJsTests -v`
Expected: PASS for all four tests.

- [ ] **Step 5: Commit**

```bash
git add src/grant_radar/dashboard.py tests/test_dashboard.py
git commit -m "feat(dashboard): replace inline sort JS with header-click handler"
```

---

## Task 9: Add inline CSS for sortable headers, sticky title column, score alignment

**Files:**
- Modify: `src/grant_radar/dashboard.py` (CSS block currently ~lines 533–606)
- Test: `tests/test_dashboard.py`

Add: `.sortable-header`, `.sort-button`, `.sort-button:hover`, `.sort-button:focus` (suppress), `.sort-button:focus-visible`, `.sort-indicator`, active-state accent colors, `.score-cell`, `.opportunity-cell`, sticky on Opportunity th/td, `.table-scroll`. Set `touch-action: manipulation`.

- [ ] **Step 1: Write the failing tests**

Add a new test class:

```python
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
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `uv run pytest tests/test_dashboard.py::DashboardCssTests -v`
Expected: FAIL (new selectors not yet in CSS).

- [ ] **Step 3: Add the CSS**

In `src/grant_radar/dashboard.py`, inside the `<style>` block in `render_dashboard_html`, append these rules just before the closing `</style>` (which is just after the `@media (max-width: 980px)` block):

```css
    .table-scroll {{ overflow-x: auto; }}
    .sortable-header {{ padding: 0; }}
    .sort-button {{
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 6px;
      width: 100%;
      padding: 14px 10px;
      background: transparent;
      border: 0;
      color: inherit;
      font: inherit;
      text-transform: uppercase;
      letter-spacing: 0.02em;
      text-align: left;
      cursor: pointer;
      touch-action: manipulation;
    }}
    .sort-button:hover {{ background: rgba(254, 215, 170, 0.45); }}
    .sort-button:focus {{ outline: none; }}
    .sort-button:focus-visible {{
      outline: 3px solid var(--accent-soft);
      outline-offset: -3px;
    }}
    .sortable-header[aria-sort="descending"] .sort-label,
    .sortable-header[aria-sort="ascending"] .sort-label {{ color: var(--accent); }}
    .sort-indicator {{
      display: inline-block;
      width: 1em;
      text-align: center;
      color: var(--muted);
      flex-shrink: 0;
    }}
    .sortable-header[aria-sort="descending"] .sort-indicator,
    .sortable-header[aria-sort="ascending"] .sort-indicator {{ color: var(--accent); }}
    .score-cell {{
      text-align: right;
      font-variant-numeric: tabular-nums;
    }}
    .opportunity-cell {{
      overflow-wrap: anywhere;
      max-width: 320px;
    }}
    th[data-sort-key="opportunity"], td.opportunity-cell {{
      position: sticky;
      left: 0;
      background: var(--card);
      z-index: 1;
    }}
```

Note: the surrounding `<style>` block is inside a Python f-string, so all literal `{` and `}` characters in CSS must be **doubled** (`{{` / `}}`). The block above already follows that convention. If the existing CSS in the file is also already double-braced, keep the same style. If not, adapt to match the file's existing escaping (the existing CSS in `render_dashboard_html` already uses `{{` / `}}`).

- [ ] **Step 4: Run the tests to verify they pass**

Run: `uv run pytest tests/test_dashboard.py::DashboardCssTests -v`
Expected: PASS for all five tests.

- [ ] **Step 5: Commit**

```bash
git add src/grant_radar/dashboard.py tests/test_dashboard.py
git commit -m "feat(dashboard): style sortable headers, sticky title, tabular score cells"
```

---

## Task 10: Update existing tests that referenced the old structure

**Files:**
- Modify: `tests/test_dashboard.py`

The existing test `test_render_html_contains_counts_scores_links_and_dossier_content` asserts:

```python
self.assertIn("function sortDashboard", html)
self.assertIn("function filterDashboard", html)
```

The `sortDashboard` assertion is no longer valid; replace it. Score-module-name assertions (`total_score`, `scientific_fit_score`, ...) still pass because the names appear in `<th title>` tooltips and in the dossier detail score grid.

- [ ] **Step 1: Run the full dashboard suite to see what now fails**

Run: `uv run pytest tests/test_dashboard.py -v`
Expected: One or more existing tests fail because they assert the absent `function sortDashboard` string.

- [ ] **Step 2: Update the obsolete assertions**

In `tests/test_dashboard.py`, find the test `test_render_html_contains_counts_scores_links_and_dossier_content` (around line 224) and update the JS assertions:

```python
        self.assertIn("function sortDashboard", html)
        self.assertIn("function filterDashboard", html)
```

Replace with:

```python
        self.assertIn("function initDashboardSort", html)
        self.assertIn("function applySort", html)
        self.assertIn("function filterDashboard", html)
```

- [ ] **Step 3: Run the full dashboard suite**

Run: `uv run pytest tests/test_dashboard.py -v`
Expected: PASS for all tests.

- [ ] **Step 4: Run the full project test suite to catch any other regressions**

Run: `uv run pytest -v`
Expected: PASS overall.

- [ ] **Step 5: Commit**

```bash
git add tests/test_dashboard.py
git commit -m "test(dashboard): update obsolete sort JS assertions for new function names"
```

---

## Task 11: Manual smoke test by exporting the dashboard

**Files:**
- Run: existing CLI export

This step verifies the generated HTML renders in a real browser and the interaction works end-to-end. If you cannot test the UI in a browser, say so explicitly in the final report rather than claiming success (per project guideline).

- [ ] **Step 1: Set up a temporary repo root with seeded data**

If the project provides a quick way to seed dossiers in a sandbox env (check `tests/test_match_score.py` for fixture insertion patterns and the existing `grant-radar` CLI), use it. Otherwise, use any existing `.grant-radar/test/` data already present in this repo's working tree.

- [ ] **Step 2: Run the export**

Run from repo root:

```bash
uv run grant-radar dashboard export --repo-root . --env test
```

Expected: the command prints a one-line summary `Dashboard export: dossiers=<n> opportunities=<n> output=...` and writes the HTML.

- [ ] **Step 3: Open the generated file in a browser**

```bash
open .grant-radar/test/dashboard/grant-radar-dashboard.html
```

Verify in the browser:

- The Sort dropdown is gone from the controls bar.
- A new Close Date column appears between Opportunity and Total.
- Score columns appear as eight separate columns with right-aligned numbers.
- Clicking any sortable header sorts the table; clicking the same header again flips the direction; the active header shows a colored ▼ or ▲.
- Tab-focusing a sortable header shows a focus ring; clicking it does not leave a visible focus ring (focus-visible suppression).
- On narrow viewport, the table scrolls horizontally and the Opportunity column stays anchored on the left.
- Rows with a null close date show `—` in the Close Date column and sink to the bottom when sorting by close date in either direction.

- [ ] **Step 4: Report results**

If everything works, report the smoke test as passing. If any item fails, file the gap and fix it in a follow-up commit (test-first). If you cannot run a browser, state that explicitly in the completion report and skip Step 3's interactive checks — but still run Steps 1–2 and report the HTML file size and first 100 bytes as a basic sanity check.

- [ ] **Step 5: Commit any follow-up fixes**

If a browser-only issue was found and fixed:

```bash
git add <files>
git commit -m "fix(dashboard): <specific issue>"
```

---

## Self-Review Notes

**Spec coverage check:**

- Remove Sort dropdown → Task 7.
- 8 separate score columns → Tasks 1, 4, 6.
- New Close Date column → Tasks 3, 4, 6, 7, 9.
- Sort interaction (click toggle desc/asc) → Task 8.
- `data-initial-sort` on table → Task 7.
- `aria-sort` and aria-hidden indicator → Tasks 4, 8.
- `<button type="button">` inside `<th>` (no role=button fallback) → Task 4.
- `translate="no"` on score headers → Task 4.
- `font-variant-numeric: tabular-nums` → Task 9.
- `:hover`, `:focus-visible`, `touch-action: manipulation`, ≥44px target → Task 9.
- `position: sticky` on Opportunity column → Task 9.
- `overflow-wrap` on long titles → Task 9.
- ISO YYYY-MM-DD close date display → Tasks 3, 6.
- `data-sort-*` hyphenated names → Tasks 5, 6.
- Null close date sinks last → Tasks 3, 5, 8.
- `filterDashboard` unchanged → preserved in Task 8.
- CLI surface unchanged → no CLI changes anywhere.
- Update obsolete tests → Task 10.

All spec items mapped.

**Placeholder scan:** None. Every step shows the actual code or command.

**Type consistency:**
- `SCORE_COLUMNS` is `tuple[tuple[str, str, str], ...]` — used identically in Tasks 4 and 6.
- `render_sortable_th(key, type_, short_label, full_label, *, code_token=False)` signature defined in Task 4, called consistently in Task 4's `render_dashboard_thead`.
- `close_date_sort_key(value)` returns `tuple[str, str]` — used in Task 5.
- `build_row_sort_attrs(dossier)` returns `str` — used in Task 6.
- JS `applySort(key, direction)` and `initDashboardSort()` signatures consistent across Task 8 and the indicator/state updates in Task 9.

No drift identified.
