import shutil
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class MigrationResult:
    moved_count: int
    moved_paths: tuple[tuple[Path, Path], ...]


def migrate_legacy_runtime_to_test(repo_root: Path) -> MigrationResult:
    resolved_root = repo_root.expanduser()
    runtime_dir = resolved_root / ".grant-radar"
    test_dir = runtime_dir / "test"
    moves = tuple(
        (source, test_dir / destination_name)
        for source, destination_name in (
            (runtime_dir / "grant-radar.sqlite3", "grant-radar.sqlite3"),
            (runtime_dir / "raw", "raw"),
            (runtime_dir / "profile-builds", "profile-builds"),
        )
        if source.exists()
    )

    conflicts = [destination for _, destination in moves if destination.exists()]
    if conflicts:
        conflict_list = ", ".join(path.as_posix() for path in conflicts)
        raise RuntimeError(f"migration destination already exists: {conflict_list}")

    test_dir.mkdir(parents=True, exist_ok=True)
    moved_paths = []
    for source, destination in moves:
        shutil.move(source.as_posix(), destination.as_posix())
        moved_paths.append((source, destination))

    return MigrationResult(
        moved_count=len(moved_paths),
        moved_paths=tuple(moved_paths),
    )
