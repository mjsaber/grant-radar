---
type: design_spec
title: Dashboard Column-Click Sort and Close Date Column
created: 2026-05-10
status: approved_for_review
source_ids: [2026-05-01-static-dashboard-design]
tags: [grant-radar, dashboard, sort, ux]
---

# Dashboard Column-Click Sort and Close Date Column

## Purpose

Replace the static dashboard's Sort dropdown with click-to-sort table headers, and lift `close_date` out of the Opportunity sub-text into its own column. The goal is faster weekly triage: the user can re-rank by any score, by deadline, by bucket, or by title without leaving the table, and can see deadlines at a glance instead of hunting the muted sub-line.

## Confirmed Decisions

- Remove the top-of-page Sort dropdown entirely. Sorting is initiated only by clicking column headers.
- Expand the compact `Module Scores` cell into eight independent columns (`total_score` + seven module scores). Each is individually sortable.
- Add a dedicated `Close` column showing `close_date`. Remove the `close <date>` fragment from the Opportunity row sub-text to avoid duplication.
- Click semantics: first click on a header sorts that column **descending**; a second click on the same column flips to **ascending**. Clicking a different header resets to descending for the new column.
- `close_date` null values always sort last regardless of direction.
- Initial server-side ordering keeps the existing behavior (driven by `--sort-by`, default `total_score`). The page loads pre-sorted so non-JS readers still see a useful order.

## Scope

### In Scope

- New `Close` column in the dashboard table.
- Column-header click sorting for all data columns.
- Sort direction toggle (desc → asc) with visible direction indicator on the active column.
- Replacement of the existing client-side `sortDashboard()` function and dropdown markup.
- Updated dossier table renderer so each row carries machine-readable sort keys.
- Updated tests covering the new column, the new sort interaction, and null `close_date` handling.

### Out of Scope

- Persisting sort state across page reloads.
- Multi-column sort.
- Sort-by-agency-or-mechanism in the table (those remain filter dimensions).
- Removing or renaming the CLI `--sort-by` option (kept for server-side initial ordering).
- Computing "days until close" or any derived deadline label.
- Any changes to filtering (track, bucket, agency) or to the dossier detail pane.

## Table Layout

The opportunity table grows from 8 columns to 14 columns. Order, left to right:

| # | Header | Sortable | Header tooltip | Cell content |
|---|--------|----------|----------------|--------------|
| 1 | Bucket | yes | Bucket | Bucket label chip |
| 2 | Opportunity | yes | Opportunity title | Title (strong) + sub-line `track · agency · mechanism` |
| 3 | Close | yes | Close date | `close_date` string, or `—` when null |
| 4 | total | yes | total_score | Numeric score |
| 5 | sci_fit | yes | scientific_fit_score | Numeric score |
| 6 | hist_prec | yes | historical_precedent_score | Numeric score |
| 7 | elig_mech | yes | eligibility_mechanism_score | Numeric score |
| 8 | strat_val | yes | strategic_value_score | Numeric score |
| 9 | dead_eff | yes | deadline_effort_score | Numeric score |
| 10 | risk_pen | yes | risk_penalty | Numeric score |
| 11 | confidence | yes | confidence_score | Numeric score |
| 12 | Caveat | yes | Eligibility caveat present | `Yes` or `No` |
| 13 | Official | no | — | External link |
| 14 | Detail | no | — | Anchor to dossier `<details>` |

Notes:
- The Opportunity sub-line drops the `· close <date>` segment. Its other facets stay.
- Score cells render the value only; the header carries the name. The existing `score-pill` block per row is removed from the table (the right-side dossier detail pane keeps its score grid).
- Short header labels are shown in the column heading; the full field name lives in `<th title="...">` for hover and assistive tech.
- Official and Detail headers are not sortable. They render as plain `<th>` without click handlers and without sort indicators.

## Sort Interaction

### Click semantics

- A header click sets the active sort column to that header and sets direction to `desc`.
- A click on the already-active column flips direction (`desc` ↔ `asc`).
- Only one column is active at a time. There is no multi-key sort.
- The initial page state matches the server-side ordering: active column = `--sort-by` (default `total_score`), direction = `desc`.

### Visual indicator

- The active sortable header shows a triangle: `▼` for `desc`, `▲` for `asc`.
- Inactive sortable headers reserve space for the indicator so widths do not jump on click (e.g., a faint `▾` placeholder, or fixed-width slot).
- Active header text takes the accent color. Cursor is `pointer` on sortable headers; non-sortable headers keep the default cursor.

### Accessibility

- Each sortable `<th>` becomes a `<button>` inside the header cell, or carries `role="button"` and `tabindex="0"`, so it is keyboard reachable. `Enter` and `Space` trigger sort.
- Active state is exposed via `aria-sort="descending"` or `aria-sort="ascending"` on the `<th>`. Inactive sortable headers use `aria-sort="none"`.

## Data Carrying

To avoid re-parsing text content, each `<tr>` carries explicit sort keys as data attributes:

```
<tr data-track="..." data-bucket="..." data-agency="..."
    data-sort-bucket="2"
    data-sort-opportunity="<lowercased title>"
    data-sort-close="2026-08-15"
    data-sort-close-null="0"
    data-sort-total_score="78.40"
    data-sort-scientific_fit_score="..."
    ... (one per score column) ...
    data-sort-caveat="1">
```

- Numeric columns carry the raw number (string-encoded to a fixed format) so JS can `parseFloat` cleanly.
- `data-sort-bucket` uses an integer rank so the natural `desc` order is meaningful: `Apply now=3`, `Watch=2`, `Ignore=1`.
- `data-sort-opportunity` is the title lowercased via `str.casefold()` so sort is locale-insensitive and deterministic.
- `data-sort-close` is the raw `close_date` string. `data-sort-close-null="1"` for null/missing values; the JS comparator places nulls last in both directions.
- `data-sort-caveat` is `1` for present, `0` for absent.

`<th>` carries the matching key, e.g. `data-sort-key="total_score"` and `data-sort-type="number"` (one of `number`, `string`, `date`).

## Client-Side JS

The existing `sortDashboard()` is replaced by:

- `initDashboardSort()` runs at page load: attaches click handlers to sortable headers; initializes the active header from a `data-initial-sort` attribute on the table; updates indicators.
- `applySort(key, direction)`: reads `data-sort-<key>` from every visible row, comparator chosen by `data-sort-type` on the header, reorders `<tr>`s, updates `aria-sort` and indicator glyphs.
- Null-aware comparator for the `date` type and explicit null marker (`data-sort-<key>-null="1"`): nulls sink to the bottom regardless of direction.

The existing `filterDashboard()` keeps its current behavior. Filter and sort are independent; sorting operates on all rows and filtering hides via `display: none`.

## Server-Side

`load_dashboard_snapshot` and the SQL stay materially the same. One small thing: the SQL must still tie-break on `total_score desc, id asc` to keep the no-JS initial order stable. The current query already does this.

`DASHBOARD_SORT_COLUMNS` keeps its existing eight score columns for the CLI `--sort-by` flag and SQL `ORDER BY`. The new sortable dimensions (`bucket`, `opportunity`, `close`, `caveat`) are client-side only and not exposed through `--sort-by`. This keeps the CLI surface unchanged.

## Renderer Changes

`src/grant_radar/dashboard.py`:

- `render_dossier_row`:
  - Drop the compact `score-grid` cell.
  - Emit eight separate `<td>`s for `total_score`, `scientific_fit_score`, `historical_precedent_score`, `eligibility_mechanism_score`, `strategic_value_score`, `deadline_effort_score`, `risk_penalty`, `confidence_score`.
  - Emit a new Close `<td>` between Opportunity and the score columns; show `—` when `close_date` is null.
  - Remove `· close ...` from the Opportunity sub-line.
  - Add `data-sort-*` attributes per the data-carrying table.
- `render_dashboard_html`:
  - Remove the Sort `<label>`/`<select>` block from the controls toolbar.
  - Replace the `<thead>` with the new 14-column header. Sortable headers are clickable, carry `data-sort-key`, `data-sort-type`, and `aria-sort`.
  - Inline a new `initDashboardSort` / `applySort` JS implementation.
- The dossier detail pane (right-side `<details>` panels) keeps its full module-score grid. No changes there.

## CSS

- Score column `<td>`s render numbers right-aligned for easier scanning.
- Sortable `<th>`s get `cursor: pointer` and reserve a fixed slot for the sort indicator.
- Active header uses the existing accent color (`--accent`); inactive sortable headers stay in the existing muted gray.
- Table layout switches to `table-layout: auto` and gets `overflow-x: auto` on its container so the wider 14-column table can scroll horizontally on narrow viewports without breaking the two-pane layout.
- At narrow breakpoints (existing `@media (max-width: 980px)`) the table simply scrolls; we do not attempt to hide columns.

## Empty State

The empty-state behavior is unchanged. The empty `<table>` still renders the new `<thead>` for consistency.

## Backwards Compatibility

- The CLI `--sort-by` flag and its accepted values remain unchanged.
- The `DASHBOARD_SORT_COLUMNS` constant remains unchanged.
- `DashboardSnapshot.sort_by` remains unchanged.
- The CLI summary line is unchanged.
- Any external automation that opens the generated HTML and reads cell text will need to adjust because the Opportunity sub-line no longer contains `close <date>` and the Module Scores composite cell no longer exists. This is acceptable; no such automation is in scope.

## Testing Criteria

Unit tests in `tests/test_dashboard.py`:

- `<thead>` contains 14 columns in the documented order with the documented headers.
- Sortable `<th>`s carry `data-sort-key`, `data-sort-type`, `tabindex`, and `aria-sort`. Non-sortable headers carry none of these.
- Each `<tr>` carries `data-sort-*` for every sortable column.
- The Close cell shows the dossier's `close_date`; when null, it shows `—` and the row carries `data-sort-close-null="1"`.
- The Opportunity sub-line no longer contains `close `.
- The composite `score-grid` cell is gone from `<tbody>` rows (the dossier detail pane still has its score grid).
- The Sort `<select>` and the `<label>Sort</label>` are gone.
- The generated HTML contains the new JS function names (`initDashboardSort`, `applySort`) and no longer contains the old `sortDashboard`.
- Existing tests that assert presence of module score names in the HTML still pass (the names now appear in headers and tooltips).
- The XSS escaping test still passes (title escaping unchanged).
- The CLI tests are unchanged and still pass.

No additional CLI test is needed because the CLI surface is unchanged.

## Implementation Notes

- Keep the renderer deterministic and stdlib-only, consistent with the existing dashboard module.
- Avoid introducing a CSS framework or a sort library. The JS for click-sort is small (one comparator dispatch by type, plus null handling).
- Keep all CSS and JS inline in the generated HTML; the dashboard remains a single self-contained file.
- Do not change the dossier detail pane or any filter logic in this change.
