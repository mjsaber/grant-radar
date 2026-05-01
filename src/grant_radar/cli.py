import argparse
import sys
from pathlib import Path

from grant_radar.config import AppPaths
from grant_radar.dashboard import (
    DASHBOARD_SORT_COLUMNS,
    DashboardDataError,
    export_dashboard,
)
from grant_radar.db import initialize_database
from grant_radar.eligibility_seed import seed_default_eligibility_rules
from grant_radar.funding_paths import run_funding_path_mine
from grant_radar.live_opportunities import DEFAULT_LIVE_SOURCES, run_live_opportunity_fetch
from grant_radar.match_score import run_match_dossier_scoring
from grant_radar.nih_reporter import DEFAULT_FISCAL_YEARS, run_nih_reporter_fetch
from grant_radar.nsf_awards import (
    DEFAULT_DATE_START as DEFAULT_NSF_DATE_START,
    DEFAULT_PAGE_SIZE as DEFAULT_NSF_PAGE_SIZE,
    run_nsf_awards_fetch,
)
from grant_radar.profiles import ProfileNotFoundError, load_research_profile_json
from grant_radar.repositories import ResearchProfileRepository
from grant_radar.runtime_migration import migrate_legacy_runtime_to_test
from grant_radar.score_weights_seed import seed_default_score_weights


def initialize_storage(paths: AppPaths) -> None:
    initialize_database(paths)
    seed_default_score_weights(paths)
    seed_default_eligibility_rules(paths)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="grant-radar")
    subparsers = parser.add_subparsers(dest="command", required=True)

    init_storage = subparsers.add_parser("init-storage")
    init_storage.add_argument("--repo-root", required=True)
    init_storage.add_argument("--env", choices=("test", "prod"), default="test")

    migrate_runtime = subparsers.add_parser("migrate-legacy-runtime")
    migrate_runtime.add_argument("--repo-root", required=True)

    profile = subparsers.add_parser("profile")
    profile_subparsers = profile.add_subparsers(dest="profile_command", required=True)

    import_profile = profile_subparsers.add_parser("import")
    import_profile.add_argument("--repo-root", required=True)
    import_profile.add_argument("--env", choices=("test", "prod"), default="test")
    import_profile.add_argument("--profile-json", required=True)

    check_profile = profile_subparsers.add_parser("check")
    check_profile.add_argument("--repo-root", required=True)
    check_profile.add_argument("--env", choices=("test", "prod"), default="test")

    historical_awards = subparsers.add_parser("historical-awards")
    historical_subparsers = historical_awards.add_subparsers(
        dest="historical_awards_command", required=True
    )

    fetch_nih = historical_subparsers.add_parser("fetch-nih")
    fetch_nih.add_argument("--repo-root", required=True)
    fetch_nih.add_argument("--env", choices=("test", "prod"), default="test")
    fetch_nih.add_argument(
        "--fiscal-years",
        default=",".join(str(year) for year in DEFAULT_FISCAL_YEARS),
    )
    fetch_nih.add_argument("--max-pages", type=int, default=None)
    fetch_nih.add_argument("--page-size", type=int, default=500)
    fetch_nih.add_argument("--dry-run", action="store_true")

    fetch_nsf = historical_subparsers.add_parser("fetch-nsf")
    fetch_nsf.add_argument("--repo-root", required=True)
    fetch_nsf.add_argument("--env", choices=("test", "prod"), default="test")
    fetch_nsf.add_argument("--date-start", default=DEFAULT_NSF_DATE_START)
    fetch_nsf.add_argument("--date-end", default=None)
    fetch_nsf.add_argument("--max-pages", type=int, default=None)
    fetch_nsf.add_argument("--page-size", type=int, default=DEFAULT_NSF_PAGE_SIZE)
    fetch_nsf.add_argument("--dry-run", action="store_true")

    funding_paths = subparsers.add_parser("funding-paths")
    funding_subparsers = funding_paths.add_subparsers(
        dest="funding_paths_command", required=True
    )

    funding_mine = funding_subparsers.add_parser("mine")
    funding_mine.add_argument("--repo-root", required=True)
    funding_mine.add_argument("--env", choices=("test", "prod"), default="test")
    funding_mine.add_argument("--min-awards", type=int, default=1)
    funding_mine.add_argument("--generated-at", default=None)

    match_dossiers = subparsers.add_parser("match-dossiers")
    match_subparsers = match_dossiers.add_subparsers(
        dest="match_dossiers_command", required=True
    )

    match_score = match_subparsers.add_parser("score")
    match_score.add_argument("--repo-root", required=True)
    match_score.add_argument("--env", choices=("test", "prod"), default="test")
    match_score.add_argument(
        "--track", choices=("academic", "startup", "all"), default="all"
    )
    match_score.add_argument("--generated-at", default=None)
    match_score.add_argument("--limit", type=int, default=None)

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

    live_opportunities = subparsers.add_parser("live-opportunities")
    live_subparsers = live_opportunities.add_subparsers(
        dest="live_opportunities_command", required=True
    )

    live_fetch = live_subparsers.add_parser("fetch")
    live_fetch.add_argument("--repo-root", required=True)
    live_fetch.add_argument("--env", choices=("test", "prod"), default="test")
    live_fetch.add_argument("--sources", default=",".join(DEFAULT_LIVE_SOURCES))
    live_fetch.add_argument("--max-pages", type=int, default=1)
    live_fetch.add_argument("--page-size", type=int, default=25)
    live_fetch.add_argument("--dry-run", action="store_true")

    return parser


def parse_fiscal_years(value: str) -> tuple[int, ...]:
    try:
        years = tuple(int(part.strip()) for part in value.split(",") if part.strip())
    except ValueError as error:
        raise ValueError(f"invalid fiscal years: {value}") from error
    if not years:
        raise ValueError("at least one fiscal year is required")
    return years


def parse_sources(value: str) -> tuple[str, ...]:
    sources = tuple(part.strip() for part in value.split(",") if part.strip())
    if not sources:
        raise ValueError("at least one source is required")
    return sources


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command == "init-storage":
        paths = AppPaths.from_repo_root(Path(args.repo_root), env=args.env)
        initialize_storage(paths)
        print(f"initialized {paths.database_path}")
        return 0

    if args.command == "migrate-legacy-runtime":
        try:
            result = migrate_legacy_runtime_to_test(Path(args.repo_root))
        except RuntimeError as error:
            print(str(error), file=sys.stderr)
            return 1
        print(f"moved {result.moved_count} legacy runtime paths")
        for source, destination in result.moved_paths:
            print(f"{source} -> {destination}")
        return 0

    if args.command == "profile":
        paths = AppPaths.from_repo_root(Path(args.repo_root), env=args.env)
        initialize_storage(paths)
        repository = ResearchProfileRepository(paths)

        if args.profile_command == "import":
            try:
                profile = load_research_profile_json(Path(args.profile_json))
                profile_id = repository.upsert(profile)
            except ValueError as error:
                print(str(error), file=sys.stderr)
                return 1
            print(f"imported {profile_id}")
            return 0

        if args.profile_command == "check":
            try:
                profile = repository.get_latest()
            except ProfileNotFoundError:
                print(
                    "No research profile found. Run profile import with a generated "
                    "profile JSON before running Grant Radar workflow.",
                    file=sys.stderr,
                )
                return 1
            print(profile.profile_id)
            return 0

    if args.command == "historical-awards":
        paths = AppPaths.from_repo_root(Path(args.repo_root), env=args.env)
        initialize_storage(paths)

        if args.historical_awards_command == "fetch-nih":
            if args.env == "prod":
                print(
                    "production fetches are disabled during test phase",
                    file=sys.stderr,
                )
                return 1
            try:
                fiscal_years = parse_fiscal_years(args.fiscal_years)
                summary = run_nih_reporter_fetch(
                    paths,
                    fiscal_years=fiscal_years,
                    max_pages=args.max_pages,
                    page_size=args.page_size,
                    dry_run=args.dry_run,
                )
            except (ValueError, ProfileNotFoundError) as error:
                print(str(error), file=sys.stderr)
                return 1

            mode = "dry run" if args.dry_run else "fetch"
            print(
                f"NIH RePORTER {mode}: profile={summary.profile_id} "
                f"queries={summary.queries_planned} "
                f"skipped={len(summary.query_families_skipped)} "
                f"pages={summary.pages_fetched} "
                f"projects={summary.projects_seen} "
                f"raw_records={summary.raw_records_written} "
                f"awards_parsed={summary.awards_parsed} "
                f"awards_partial={summary.awards_partial} "
                f"parse_errors={summary.awards_parse_errors}"
            )
            if summary.query_family_names:
                print("planned query families: " + ", ".join(summary.query_family_names))
            if summary.query_families_skipped:
                print("skipped query families: " + ", ".join(summary.query_families_skipped))
            if summary.errors:
                for error in summary.errors:
                    print(error, file=sys.stderr)
                return 1
            return 0

        if args.historical_awards_command == "fetch-nsf":
            if args.env == "prod":
                print(
                    "production NSF Awards fetches are disabled during test phase",
                    file=sys.stderr,
                )
                return 1
            try:
                summary = run_nsf_awards_fetch(
                    paths,
                    date_start=args.date_start,
                    date_end=args.date_end,
                    max_pages=args.max_pages,
                    page_size=args.page_size,
                    dry_run=args.dry_run,
                )
            except (ValueError, ProfileNotFoundError) as error:
                print(str(error), file=sys.stderr)
                return 1

            mode = "dry run" if args.dry_run else "fetch"
            print(
                f"NSF Awards {mode}: profile={summary.profile_id} "
                f"queries={summary.queries_planned} "
                f"skipped={len(summary.query_families_skipped)} "
                f"pages={summary.pages_fetched} "
                f"awards={summary.awards_seen} "
                f"excluded={summary.awards_excluded} "
                f"raw_records={summary.raw_records_written} "
                f"awards_parsed={summary.awards_parsed} "
                f"awards_partial={summary.awards_partial} "
                f"parse_errors={summary.awards_parse_errors}"
            )
            if summary.query_family_names:
                print("planned query families: " + ", ".join(summary.query_family_names))
            if summary.query_families_skipped:
                print("skipped query families: " + ", ".join(summary.query_families_skipped))
            if summary.errors:
                for error in summary.errors:
                    print(error, file=sys.stderr)
                return 1
            return 0

    if args.command == "funding-paths":
        if args.env == "prod":
            print(
                "production funding path mining is disabled during test phase",
                file=sys.stderr,
            )
            return 1
        paths = AppPaths.from_repo_root(Path(args.repo_root), env=args.env)
        initialize_storage(paths)

        if args.funding_paths_command == "mine":
            try:
                summary = run_funding_path_mine(
                    paths,
                    min_awards=args.min_awards,
                    generated_at=args.generated_at,
                )
            except ValueError as error:
                print(str(error), file=sys.stderr)
                return 1
            print(
                f"Funding paths mine: awards={summary.awards_seen} "
                f"paths={summary.paths_built} "
                f"written={summary.paths_written} "
                f"skipped={summary.awards_skipped}"
            )
            return 0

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

    if args.command == "live-opportunities":
        paths = AppPaths.from_repo_root(Path(args.repo_root), env=args.env)
        initialize_storage(paths)

        if args.live_opportunities_command == "fetch":
            if args.env == "prod":
                print(
                    "production live opportunity fetches are disabled during test phase",
                    file=sys.stderr,
                )
                return 1
            try:
                sources = parse_sources(args.sources)
                summary = run_live_opportunity_fetch(
                    paths,
                    sources=sources,
                    max_pages=args.max_pages,
                    page_size=args.page_size,
                    dry_run=args.dry_run,
                )
            except (ValueError, ProfileNotFoundError) as error:
                print(str(error), file=sys.stderr)
                return 1

            mode = "dry run" if args.dry_run else "fetch"
            print(
                f"Live opportunities {mode}: profile={summary.profile_id} "
                f"sources={','.join(summary.sources_planned)} "
                f"sources_fetched={summary.sources_fetched} "
                f"items={summary.items_seen} "
                f"raw_records={summary.raw_records_written} "
                f"parsed={summary.opportunities_parsed} "
                f"partial={summary.opportunities_partial} "
                f"parse_errors={summary.parse_errors} "
                f"groups={summary.groups_assigned}"
            )
            if summary.errors:
                for error in summary.errors:
                    print(error, file=sys.stderr)
                return 1
            return 0

    parser.error(f"unknown command: {args.command}")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
