import json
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
