"""pytest plugin that turns a test run into the synthetic-trace layer.

    pytest -p observer.pytest_plugin --observe-package relay --observe-src src --observe-db graph.db
"""

from pathlib import Path

import pytest

from observer import db
from observer.runtime import CallMonitor, RequestRecorder, install_recorder, write_synthetic

_state: tuple[CallMonitor, RequestRecorder, Path] | None = None


def pytest_addoption(parser: pytest.Parser) -> None:
    group = parser.getgroup("observer")
    group.addoption("--observe-package", help="package whose calls are recorded")
    group.addoption("--observe-src", default="src", help="directory that contains the package")
    group.addoption("--observe-db", default="graph.db", help="code graph dataset to write into")
    group.addoption(
        "--observe-transparent",
        action="append",
        default=[],
        help="extra qualified name whose frames are skipped; functools.wraps wrappers "
        "found by the static pass are skipped already",
    )


@pytest.hookimpl(tryfirst=True)
def pytest_load_initial_conftests(early_config: pytest.Config) -> None:
    """Start before any conftest is imported: importing the package under test
    already runs code (decorators), and instrumentation binds to the tracer
    provider when the app is created."""
    global _state
    options = early_config.known_args_namespace
    package = getattr(options, "observe_package", None)
    if not package:
        return
    recorder = install_recorder()
    db_path = Path(options.observe_db)
    conn = db.connect(db_path)
    transparent = [*db.wrapper_names(conn), *options.observe_transparent]
    conn.close()
    monitor = CallMonitor(package, Path(options.observe_src), transparent)
    monitor.start()
    _state = (monitor, recorder, db_path)


def pytest_unconfigure(config: pytest.Config) -> None:
    global _state
    if _state is None:
        return
    monitor, recorder, db_path = _state
    _state = None
    monitor.stop()
    conn = db.connect(db_path)
    with conn:
        write_synthetic(conn, monitor, recorder)
    conn.close()
