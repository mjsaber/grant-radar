---
type: design_spec
title: Static Dashboard Design
created: 2026-05-01
status: approved_for_review
source_ids: [grant-radar-design, match-score-design]
tags: [grant-radar, dashboard, static-export, match-dossiers, evidence-review]
---

# Static Dashboard Design

## Purpose

Build the first Grant Radar dashboard as a static HTML export generated from the local SQLite database. The dashboard lets the user review scored opportunities, compare total and module scores, inspect evidence, and open official/raw source links for manual audit.

This slice is intentionally read-only. It validates the information architecture and data quality before building a richer local web app.

## Confirmed Decisions

- Delivery path: implement `both, static first`; first milestone is a static HTML export.
- Layout: Hybrid Radar Console.
- Visual style: modern warm-light theme, named `Terracotta Calm`.
- Interaction model: read-only in the first version.
- User labels: out of scope for this static milestone.
- Future upgrade path: local web app can reuse the same dashboard view model and scoring data.

## Scope

### In Scope

- Generate a single self-contained HTML file from persisted `match_dossiers`.
- Read only from the selected runtime database.
- Show both primary tracks:
  - `academic`.
  - `startup`.
- Show bucket counts for `Apply now`, `Watch`, and `Ignore`.
- Display every module score:
  - `total_score`.
  - `scientific_fit_score`.
  - `historical_precedent_score`.
  - `eligibility_mechanism_score`.
  - `strategic_value_score`.
  - `deadline_effort_score`.
  - `risk_penalty`.
  - `confidence_score`.
- Support client-side sorting by total score and each module score.
- Support client-side filtering by track, bucket, and agency.
- Render an expandable or side-panel dossier for each row.
- Include official opportunity links, raw payload links, precedent award links, matched `deer-wiki` source refs, funding path evidence, eligibility caveats, and recommended next action.
- Include generation metadata: environment, database path, generated timestamp, scoring engine versions, profile IDs, dossier count, and source freshness summary derived from linked `raw_records.fetched_at` values.

### Out of Scope

- User label persistence.
- Editing buckets or scores.
- Writing to SQLite.
- Background refresh jobs.
- Authentication.
- Cloud deployment.
- LLM-generated narrative.
- Re-running fetch, path mining, or scoring from the dashboard.

## Dashboard Layout

The page uses a two-pane Hybrid Radar Console:

- Left pane: ranked opportunity table/list.
- Right pane: selected dossier detail panel.

### Header

The header shows:

- Dashboard title: `Grant Radar`.
- Generated timestamp.
- Runtime environment.
- Profile ID or IDs represented in the result set.
- Dossier count and opportunity count.
- Track tabs or chips.

### Summary Strip

The summary strip shows:

- Bucket counts:
  - Apply now.
  - Watch.
  - Ignore.
- Track counts.
- Agency counts.
- Active sort key.

### Opportunity List

Each row shows:

- Bucket.
- Track.
- Agency and mechanism.
- Opportunity title.
- Close date and status.
- Total score.
- Compact module-score display.
- Eligibility caveat indicator.
- Confidence score.
- Official source link.

Rows must be dense enough for weekly triage but not hide audit-critical data.

### Dossier Panel

The right-side panel shows the selected opportunity:

- Title.
- Bucket and track.
- Total and module scores.
- Why fit summary.
- Why not summary.
- Eligibility caveats.
- Recommended next action.
- Matched funding paths.
- Precedent award links.
- Matched `deer-wiki` source refs.
- Official opportunity link.
- Raw payload link.

If JavaScript is disabled, the static page should still expose each dossier in the document through expandable `<details>` sections or row-level detail blocks.

## Visual Direction

Use the `Terracotta Calm` theme:

- Background: warm off-white / cream.
- Primary accent: terracotta orange.
- Secondary accent: pale orange / peach.
- Text: dark warm charcoal.
- Muted text: warm brown-gray.
- Cards: white or near-white with warm borders.
- Warnings/caveats: amber/terracotta, not harsh red unless a hard block is shown.

The visual design should prioritize:

- Long-session readability.
- Clear distinction between actionable and non-actionable items.
- Low visual noise around evidence links.
- Professional, modern research-tool feel.

## Data Flow

```text
SQLite runtime DB
  -> dashboard query layer
  -> DashboardSnapshot view model
  -> static HTML renderer
  -> .grant-radar/<env>/dashboard/grant-radar-dashboard.html
```

The renderer should not re-score opportunities. It only reflects persisted `match_dossiers` and linked source data.

## Output Location

Default output path:

```text
.grant-radar/<env>/dashboard/grant-radar-dashboard.html
```

The CLI should also support an explicit output path:

```bash
grant-radar dashboard export \
  --repo-root . \
  --env test \
  --output /path/to/dashboard.html
```

The generated dashboard is a runtime artifact and should remain ignored by git through `.grant-radar/`.

## CLI

Add:

```bash
grant-radar dashboard export \
  --repo-root . \
  --env test
```

Options:

- `--repo-root`: repository root.
- `--env test|prod`: default `test`.
- `--output`: optional HTML output path.
- `--sort-by`: default `total_score`; accepts total and module score names.
- `--bucket`: optional initial filter for `Apply now`, `Watch`, or `Ignore`.
- `--track`: optional initial filter for `academic`, `startup`, or `all`.

During the test phase, `--env prod` should fail before reading data. This keeps the project consistent with current test/prod isolation rules.

Expected summary output:

```text
Dashboard export: dossiers=<n> opportunities=<n> output=<path>
```

## Query Requirements

The export should read:

- `match_dossiers` for scores, buckets, evidence, and summaries.
- `live_opportunities` for title, agency, mechanism, status, close date, and source identity.
- `raw_records` only through linked live opportunities for raw audit path confirmation.

The query must not read `deer-wiki/` directly. Matched wiki references are already persisted in `matched_deer_sources_json`.

## Sorting and Filtering

Client-side JavaScript should support:

- Sort by:
  - total score.
  - scientific fit.
  - historical precedent.
  - eligibility mechanism.
  - strategic value.
  - deadline effort.
  - confidence.
  - risk penalty.
- Filter by:
  - track.
  - bucket.
  - agency.

The initial server-side ordering should match `--sort-by` so the HTML remains useful even before JavaScript runs.

## Link Handling

Official links:

- Use `official_opportunity_link`.
- Render as external links with `target="_blank"` and `rel="noopener noreferrer"`.

Raw payload links:

- Use `raw_payload_link`.
- Prefer relative local paths when possible.
- If the path does not exist, still render it as text and mark it as missing.

Precedent award links:

- Render every URL from `precedent_award_links_json`.
- If no precedent links exist but historical precedent score is nonzero, show an evidence caveat.

`deer-wiki` refs:

- Render matched refs as local path text or links when the path exists.
- Do not copy wiki content into the dashboard.

## Empty and Error States

No dossiers:

- Export succeeds.
- The dashboard shows a clear empty state:
  - no scored dossiers found.
  - run `match-dossiers score` first.

Missing database:

- CLI exits nonzero with guidance to run `init-storage`.
- The export command does not call `initialize_storage` implicitly because this dashboard is a read-only view over existing runtime data.

Missing profile:

- The dashboard export itself does not require a profile if dossiers already exist.
- If no dossiers exist and no profile exists, the empty state should mention `profile import` before scoring.

Malformed JSON evidence fields:

- CLI exits nonzero for the first implementation, naming the affected dossier and field.
- Silent skipping is not allowed because evidence fields are audit-critical.

Missing official opportunity link:

- Render a clear missing-link warning.
- Do not fabricate an official link.

## Accessibility

The static dashboard should include:

- Semantic headings.
- Table headers or ARIA labels for sortable columns.
- Keyboard-accessible controls.
- Sufficient color contrast.
- Visible focus states.
- Text labels in addition to color-coded buckets.

## Security and Privacy

- Escape all database-derived text before inserting into HTML.
- Do not inline raw payload content.
- Do not execute or render HTML from source systems.
- External links must use `rel="noopener noreferrer"`.
- The generated file may contain sensitive strategy data, so it should stay inside ignored runtime output unless the user explicitly exports it elsewhere.

## Testing Criteria

- Unit tests verify dashboard view model creation from seeded dossiers.
- Unit tests verify empty dashboard export succeeds.
- Unit tests verify malformed JSON evidence causes a clear error.
- Unit tests verify generated HTML contains:
  - bucket counts.
  - total and module scores.
  - official source links.
  - raw payload links.
  - precedent award links.
  - matched `deer-wiki` refs.
  - recommended next action.
- CLI tests verify:
  - prod guard.
  - default output path.
  - explicit output path.
  - empty database behavior.
- Security tests verify HTML escaping for opportunity title and synopsis.

## Implementation Notes

- Add a focused dashboard module rather than expanding `cli.py` with rendering logic.
- Keep renderer deterministic and stdlib-only.
- Prefer a small inline CSS/JS bundle inside the generated file for portability.
- Reuse existing repositories where possible, but add a dashboard-specific read model if joining `match_dossiers`, `live_opportunities`, and `raw_records` is clearer.
- Do not touch `deer-wiki/`.
