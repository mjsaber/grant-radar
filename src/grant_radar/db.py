import sqlite3
from importlib.resources import files

from grant_radar.config import AppPaths


def connect(paths: AppPaths) -> sqlite3.Connection:
    paths.state_dir.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(paths.database_path)
    connection.execute("pragma foreign_keys = on")
    return connection


def initialize_database(paths: AppPaths) -> None:
    schema = files("grant_radar").joinpath("schema.sql").read_text(encoding="utf-8")
    with connect(paths) as connection:
        connection.executescript(schema)
