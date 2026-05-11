import json
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from html import escape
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
BUCKET_SORT_RANK: dict[str, int] = {
    "Apply now": 3,
    "Watch": 2,
    "Ignore": 1,
}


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


def funding_path_tuple(
    value: str, field_name: str, dossier_id: int
) -> tuple[dict[str, Any], ...]:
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
    filters.append("md.generated_at = (select max(generated_at) from match_dossiers)")
    if bucket is not None:
        filters.append("md.bucket = ?")
        params.append(bucket)
    if track != "all":
        filters.append("md.track = ?")
        params.append(track)
    where_sql = "where " + " and ".join(filters)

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


def html_text(value: object) -> str:
    if value is None:
        return ""
    return escape(str(value), quote=True)


def score_value(value: float) -> str:
    return f"{value:.2f}".rstrip("0").rstrip(".")


def safe_external_url(url: str) -> bool:
    return url.startswith(("http://", "https://"))


def external_link(url: str, label: str) -> str:
    escaped_url = html_text(url)
    escaped_label = html_text(label)
    if not url:
        return '<span class="missing-link">Missing link</span>'
    if not safe_external_url(url):
        return f'<span class="missing-link">Untrusted link: {escaped_label}</span>'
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
        f"<strong>{score_value(value)}</strong>"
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
        strength_text = (
            f" · precedent {score_value(float(strength))}"
            if isinstance(strength, (int, float))
            else ""
        )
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
    raw_link_status = (
        ""
        if dossier.raw_payload_exists
        else ' <span class="warning">missing on disk</span>'
    )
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
    thead = render_dashboard_thead()
    initial_sort_key = snapshot.sort_by.replace("_", "-")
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
        <div class="table-scroll">
          <table id="dashboardTable" data-initial-sort="{initial_sort_key}">
            {thead}
            <tbody>{rows}</tbody>
          </table>
        </div>
      </section>
      <aside class="dossier-stack" aria-label="Dossier details">{details}</aside>
    </main>
  </div>
  <script>
    function datasetKey(sortKey) {{
      return 'sort' + sortKey.split('-').map(function(p) {{
        return p.charAt(0).toUpperCase() + p.slice(1);
      }}).join('');
    }}
    function compareRows(a, b, attr, type, direction) {{
      var aNull = a.dataset[attr + 'Null'] === '1';
      var bNull = b.dataset[attr + 'Null'] === '1';
      if (aNull && bNull) return 0;
      if (aNull) return 1;
      if (bNull) return -1;
      var av = a.dataset[attr];
      var bv = b.dataset[attr];
      var cmp;
      if (type === 'number') {{
        cmp = parseFloat(av) - parseFloat(bv);
      }} else {{
        cmp = av < bv ? -1 : av > bv ? 1 : 0;
      }}
      return direction === 'descending' ? -cmp : cmp;
    }}
    function applySort(key, direction) {{
      var table = document.getElementById('dashboardTable');
      if (!table) return;
      var headers = table.querySelectorAll('th.sortable-header');
      var activeTh = null;
      headers.forEach(function(th) {{
        var indicator = th.querySelector('.sort-indicator');
        if (th.dataset.sortKey === key) {{
          th.setAttribute('aria-sort', direction);
          if (indicator) indicator.textContent = direction === 'descending' ? '▼' : '▲';
          activeTh = th;
        }} else {{
          th.setAttribute('aria-sort', 'none');
          if (indicator) indicator.textContent = '▾';
        }}
      }});
      if (!activeTh) return;
      var type = activeTh.dataset.sortType;
      var attr = datasetKey(key);
      var tbody = table.querySelector('tbody');
      var rows = Array.prototype.slice.call(tbody.querySelectorAll('tr'));
      rows.sort(function(a, b) {{
        return compareRows(a, b, attr, type, direction);
      }});
      rows.forEach(function(row) {{ tbody.appendChild(row); }});
    }}
    function initDashboardSort() {{
      var table = document.getElementById('dashboardTable');
      if (!table) return;
      var initialKey = table.dataset.initialSort || 'total-score';
      table.querySelectorAll('th.sortable-header').forEach(function(th) {{
        var button = th.querySelector('.sort-button');
        if (!button) return;
        button.addEventListener('click', function() {{
          var current = th.getAttribute('aria-sort');
          var direction = current === 'descending' ? 'ascending' : 'descending';
          applySort(th.dataset.sortKey, direction);
        }});
      }});
      applySort(initialKey, 'descending');
    }}
    function filterDashboard() {{
      var track = document.getElementById('trackFilter').value;
      var bucket = document.getElementById('bucketFilter').value;
      var agency = document.getElementById('agencyFilter').value;
      document.querySelectorAll('#dashboardTable tbody tr').forEach(function(row) {{
        var visible =
          (track === 'all' || row.dataset.track === track) &&
          (bucket === 'all' || row.dataset.bucket === bucket) &&
          (agency === 'all' || row.dataset.agency === agency);
        row.style.display = visible ? '' : 'none';
      }});
    }}
    document.addEventListener('DOMContentLoaded', initDashboardSort);
  </script>
</body>
</html>"""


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
