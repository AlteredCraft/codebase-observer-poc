import sqlite3
import sys
from pathlib import Path

import pytest

from observer import db
from observer.static_pass import run_static_pass

FIXTURE = Path(__file__).parent / "fixture"

if str(FIXTURE) not in sys.path:
    sys.path.insert(0, str(FIXTURE))


@pytest.fixture(scope="session")
def static_db(tmp_path_factory: pytest.TempPathFactory) -> Path:
    path = tmp_path_factory.mktemp("graph") / "graph.db"
    run_static_pass(
        package="shop", src_root=FIXTURE, config=FIXTURE / "pyproject.toml", db_path=path
    )
    return path


@pytest.fixture
def graph_db(static_db: Path, tmp_path: Path) -> Path:
    """A private copy of the static graph that a test may add layers to."""
    path = tmp_path / "graph.db"
    path.write_bytes(static_db.read_bytes())
    return path


@pytest.fixture
def conn(graph_db: Path) -> sqlite3.Connection:
    return db.connect(graph_db)


def edge(conn: sqlite3.Connection, src: str, dst: str, kind: str, source: str = "static"):
    return conn.execute(
        "SELECT * FROM edges WHERE src = ? AND dst = ? AND kind = ? AND source = ? AND route = ''",
        (src, dst, kind, source),
    ).fetchone()
