import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS lists (id TEXT PRIMARY KEY, name TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS todos (
    id TEXT PRIMARY KEY,
    list_id TEXT NOT NULL,
    title TEXT NOT NULL,
    priority TEXT NOT NULL,
    due_on TEXT,
    repeat TEXT NOT NULL,
    done INTEGER NOT NULL,
    created_at REAL NOT NULL,
    completed_at REAL,
    seq INTEGER
);
CREATE TABLE IF NOT EXISTS reminders (
    id TEXT PRIMARY KEY,
    todo_id TEXT NOT NULL,
    channel TEXT NOT NULL,
    status TEXT NOT NULL,
    error TEXT,
    sent_at REAL NOT NULL
);
"""


class Database:
    """One short-lived connection per unit of work, so request threads never share one."""

    def __init__(self, path: Path) -> None:
        self._path = path
        with self.connect() as conn:
            conn.executescript(SCHEMA)

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self._path, timeout=10)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def query(self, sql: str, params: tuple = ()) -> list[sqlite3.Row]:
        with self.connect() as conn:
            return conn.execute(sql, params).fetchall()

    def execute(self, sql: str, params: tuple = ()) -> int:
        with self.connect() as conn:
            return conn.execute(sql, params).rowcount
