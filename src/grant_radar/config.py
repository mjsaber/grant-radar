from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class AppPaths:
    repo_root: Path
    env: str
    state_dir: Path
    database_path: Path
    raw_dir: Path

    @classmethod
    def from_repo_root(cls, repo_root: Path, env: str = "test") -> "AppPaths":
        if env not in ("test", "prod"):
            raise ValueError(f"invalid Grant Radar environment: {env}")
        resolved_root = repo_root.expanduser()
        state_dir = resolved_root / ".grant-radar" / env
        return cls(
            repo_root=resolved_root,
            env=env,
            state_dir=state_dir,
            database_path=state_dir / "grant-radar.sqlite3",
            raw_dir=state_dir / "raw",
        )
