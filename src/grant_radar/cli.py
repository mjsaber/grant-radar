import argparse
import sys
from pathlib import Path

from grant_radar.config import AppPaths
from grant_radar.db import initialize_database
from grant_radar.eligibility_seed import seed_default_eligibility_rules
from grant_radar.profiles import ProfileNotFoundError, load_research_profile_json
from grant_radar.repositories import ResearchProfileRepository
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

    profile = subparsers.add_parser("profile")
    profile_subparsers = profile.add_subparsers(dest="profile_command", required=True)

    import_profile = profile_subparsers.add_parser("import")
    import_profile.add_argument("--repo-root", required=True)
    import_profile.add_argument("--profile-json", required=True)

    check_profile = profile_subparsers.add_parser("check")
    check_profile.add_argument("--repo-root", required=True)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command == "init-storage":
        paths = AppPaths.from_repo_root(Path(args.repo_root))
        initialize_storage(paths)
        print(f"initialized {paths.database_path}")
        return 0

    if args.command == "profile":
        paths = AppPaths.from_repo_root(Path(args.repo_root))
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

    parser.error(f"unknown command: {args.command}")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
