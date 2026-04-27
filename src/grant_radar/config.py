from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class AppPaths:
    repo_root: Path
    state_dir: Path
    database_path: Path
    raw_dir: Path

    @classmethod
    def from_repo_root(cls, repo_root: Path) -> "AppPaths":
        resolved_root = repo_root.expanduser()
        state_dir = resolved_root / ".grant-radar"
        return cls(
            repo_root=resolved_root,
            state_dir=state_dir,
            database_path=state_dir / "grant-radar.sqlite3",
            raw_dir=state_dir / "raw",
        )
