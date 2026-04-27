from collections.abc import Iterator
from contextlib import contextmanager
import sqlite3
from importlib.resources import files

from grant_radar.config import AppPaths


@contextmanager
def connect(paths: AppPaths) -> Iterator[sqlite3.Connection]:
    paths.state_dir.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(paths.database_path)
    connection.execute("pragma foreign_keys = on")
    try:
        yield connection
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def initialize_database(paths: AppPaths) -> None:
    schema = files("grant_radar").joinpath("schema.sql").read_text(encoding="utf-8")
    with connect(paths) as connection:
        connection.executescript(schema)
