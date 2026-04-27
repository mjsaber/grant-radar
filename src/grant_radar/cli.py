import argparse
from pathlib import Path

from grant_radar.config import AppPaths
from grant_radar.db import initialize_database
from grant_radar.eligibility_seed import seed_default_eligibility_rules
from grant_radar.score_weights_seed import seed_default_score_weights


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="grant-radar")
    subparsers = parser.add_subparsers(dest="command", required=True)

    init_storage = subparsers.add_parser("init-storage")
    init_storage.add_argument("--repo-root", required=True)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command == "init-storage":
        paths = AppPaths.from_repo_root(Path(args.repo_root))
        initialize_database(paths)
        seed_default_score_weights(paths)
        seed_default_eligibility_rules(paths)
        print(f"initialized {paths.database_path}")
        return 0

    parser.error(f"unknown command: {args.command}")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
