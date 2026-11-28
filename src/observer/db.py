"""The code graph dataset: one SQLite file that every producer writes a layer
into and every consumer (UI, MCP server, CLI checks) reads.

Node ids are fully qualified Python names (``relay.services.ingest.IngestService.ingest``),
the same string OpenTelemetry carries as ``code.function.name`` and that
``module + "." + code.co_qualname`` gives at runtime, so static edges, test
traces and live spans all join on it.
"""

import sqlite3
import subprocess
from datetime import UTC, datetime
from pathlib import Path

STATIC = "static"
SYNTHETIC = "synthetic"
LIVE = "live"

SCHEMA = """
CREATE TABLE IF NOT EXISTS nodes (
    id TEXT PRIMARY KEY,
    kind TEXT NOT NULL,            -- group | package | module | class | function | route
    name TEXT NOT NULL,
    parent TEXT,
    path TEXT,
    line_start INTEGER,
    line_end INTEGER,
    layer TEXT,                    -- import-linter layer the node falls under
    is_protocol INTEGER NOT NULL DEFAULT 0,
    is_wrapper INTEGER NOT NULL DEFAULT 0,   -- nested function under functools.wraps
    content_hash TEXT
);
CREATE TABLE IF NOT EXISTS edges (
    src TEXT NOT NULL,
    dst TEXT NOT NULL,
    kind TEXT NOT NULL,            -- import | call | route | framework | implements
    source TEXT NOT NULL,          -- producer: static | synthetic | live
    route TEXT NOT NULL DEFAULT '',-- request key ("POST /ingest/{source_id}") for runtime producers
    count INTEGER NOT NULL DEFAULT 1,
    errors INTEGER NOT NULL DEFAULT 0,
    p95_ms REAL,
    violation TEXT,                -- name of the broken layer contract, if any
    line INTEGER,
    PRIMARY KEY (src, dst, kind, source, route)
);
CREATE TABLE IF NOT EXISTS producers (
    source TEXT PRIMARY KEY,
    commit_sha TEXT NOT NULL,
    produced_at TEXT NOT NULL,
    info TEXT
);
CREATE TABLE IF NOT EXISTS contract_layers (
    contract TEXT NOT NULL,
    rank INTEGER NOT NULL,         -- 0 is the top layer
    module TEXT NOT NULL,
    PRIMARY KEY (contract, module)
);
CREATE TABLE IF NOT EXISTS labels (
    node_id TEXT PRIMARY KEY,
    content_hash TEXT NOT NULL,
    title TEXT NOT NULL,
    summary TEXT NOT NULL,
    model TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS spans (
    trace_id TEXT NOT NULL,
    span_id TEXT NOT NULL,
    parent_id TEXT,
    node_id TEXT,                  -- code.function.name
    route TEXT,                    -- set on server spans
    duration_ms REAL NOT NULL,
    error INTEGER NOT NULL,
    commit_sha TEXT,
    PRIMARY KEY (trace_id, span_id)
);
CREATE TABLE IF NOT EXISTS node_stats (
    node_id TEXT NOT NULL,
    source TEXT NOT NULL,
    route TEXT NOT NULL DEFAULT '',
    calls INTEGER NOT NULL,
    errors INTEGER NOT NULL DEFAULT 0,
    p95_ms REAL,
    PRIMARY KEY (node_id, source, route)
);
CREATE INDEX IF NOT EXISTS edges_src ON edges (src);
CREATE INDEX IF NOT EXISTS edges_dst ON edges (dst);
"""


def connect(path: Path | str) -> sqlite3.Connection:
    conn = sqlite3.connect(path, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    return conn


def git_revision(cwd: Path | None = None) -> str:
    try:
        result = subprocess.run(
            ["git", "rev-parse", "HEAD"], capture_output=True, text=True, check=True, cwd=cwd
        )
    except (OSError, subprocess.CalledProcessError):
        return "uncommitted"
    return result.stdout.strip()


def record_producer(conn: sqlite3.Connection, source: str, commit_sha: str, info: str = "") -> None:
    conn.execute(
        "INSERT OR REPLACE INTO producers VALUES (?, ?, ?, ?)",
        (source, commit_sha, datetime.now(UTC).isoformat(timespec="seconds"), info),
    )


def clear_source(conn: sqlite3.Connection, source: str) -> None:
    conn.execute("DELETE FROM edges WHERE source = ?", (source,))
    conn.execute("DELETE FROM node_stats WHERE source = ?", (source,))


def wrapper_names(conn: sqlite3.Connection) -> list[str]:
    return [row["id"] for row in conn.execute("SELECT id FROM nodes WHERE is_wrapper = 1")]


def node_ids(conn: sqlite3.Connection) -> set[str]:
    return {row["id"] for row in conn.execute("SELECT id FROM nodes")}


def resolve_node(known: set[str], qualified_name: str) -> str | None:
    """Map a runtime name onto the nearest node: lambdas, comprehensions and
    other code objects without a node of their own fold into their parent."""
    name = qualified_name
    while name:
        if name in known:
            return name
        name = name.rpartition(".")[0]
    return None
