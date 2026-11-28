"""Synthetic-trace producer: records every call inside the target package while
tests run, keyed by the OpenTelemetry trace of the request being served.

sys.monitoring gives each function start; walking up the frame stack to the
nearest frame of the package gives the caller, which works for threads and
coroutines alike. The server span of each trace supplies the HTTP route.
"""

import os
import sqlite3
import sys
import sysconfig
from collections import Counter
from collections.abc import Iterable
from pathlib import Path
from types import CodeType

from opentelemetry import trace
from opentelemetry.sdk.trace import ReadableSpan, SpanProcessor, TracerProvider
from opentelemetry.sdk.trace.id_generator import IdGenerator
from opentelemetry.trace import SpanKind

from observer import db

OUTSIDE_REQUEST = "(no route)"
ALL_ROUTES = "*"


def route_key(attributes: dict) -> str | None:
    route = attributes.get("http.route")
    method = attributes.get("http.request.method") or attributes.get("http.method")
    return f"{method} {route}" if route and method else None


class RequestRecorder(SpanProcessor):
    """Remembers which HTTP route each trace served."""

    def __init__(self) -> None:
        self.routes: dict[int, str] = {}

    def on_end(self, span: ReadableSpan) -> None:
        if span.kind is not SpanKind.SERVER or span.context is None:
            return
        key = route_key(dict(span.attributes or {}))
        if key:
            self.routes[span.context.trace_id] = key


class UnseededIds(IdGenerator):
    """Trace ids from the OS. The SDK default draws from the global ``random``
    module, which Hypothesis reseeds for every example, so separate requests
    in a property-based run would share trace ids."""

    def generate_span_id(self) -> int:
        return int.from_bytes(os.urandom(8)) or 1

    def generate_trace_id(self) -> int:
        return int.from_bytes(os.urandom(16)) or 1


def install_recorder() -> RequestRecorder:
    provider = trace.get_tracer_provider()
    if not isinstance(provider, TracerProvider):
        provider = TracerProvider(id_generator=UnseededIds())
        trace.set_tracer_provider(provider)
    recorder = RequestRecorder()
    provider.add_span_processor(recorder)
    return recorder


class CallMonitor:
    def __init__(self, package: str, src_root: Path, transparent: Iterable[str] = ()) -> None:
        self._src_root = str(src_root.resolve()) + os.sep
        self._prefix = self._src_root + package + os.sep
        # Qualified names (and everything nested in them) whose frames are
        # skipped, e.g. a tracing decorator, so the edge runs from the real
        # caller to the decorated function instead of through the wrapper.
        self._transparent = tuple(transparent)
        # Standard library frames (contextlib, functools) are skipped as well,
        # so a @contextmanager function is attributed to the code using it.
        self._stdlib = sysconfig.get_paths()["stdlib"] + os.sep
        self._names: dict[CodeType, tuple[str | None, bool]] = {}
        self._tool = sys.monitoring.PROFILER_ID
        self.calls: Counter[tuple[int, str | None, str]] = Counter()
        self.errors: Counter[tuple[int, str]] = Counter()

    def _resolve(self, code: CodeType) -> tuple[str | None, bool]:
        """(qualified name, is transparent); the name is None for module-level
        code and for code outside the package."""
        resolved = self._names.get(code)
        if resolved is None:
            name = None
            if code.co_filename.startswith(self._prefix) and code.co_name != "<module>":
                module = code.co_filename[len(self._src_root) : -len(".py")].replace(os.sep, ".")
                name = f"{module.removesuffix('.__init__')}.{code.co_qualname}"
            if name is None:
                transparent = code.co_filename.startswith(self._stdlib) and (
                    "site-packages" not in code.co_filename
                )
            else:
                transparent = any(
                    name == prefix or name.startswith(prefix + ".") for prefix in self._transparent
                )
            resolved = self._names[code] = (name, transparent)
        return resolved

    def _on_start(self, code: CodeType, offset: int) -> object:
        callee, transparent = self._resolve(code)
        if callee is None or transparent:
            return sys.monitoring.DISABLE
        # Only a direct caller counts. A function reached through library
        # frames (a handler, a FastAPI dependency) is an entry point.
        caller = None
        frame = sys._getframe(1).f_back
        while frame is not None:
            caller, transparent = self._resolve(frame.f_code)
            if not transparent:
                break
            caller, frame = None, frame.f_back
        trace_id = trace.get_current_span().get_span_context().trace_id
        self.calls[(trace_id, caller, callee)] += 1
        return None

    def _on_unwind(self, code: CodeType, offset: int, exception: BaseException) -> None:
        name, transparent = self._resolve(code)
        if name is not None and not transparent:
            trace_id = trace.get_current_span().get_span_context().trace_id
            self.errors[(trace_id, name)] += 1

    def start(self) -> None:
        events = sys.monitoring.events
        sys.monitoring.use_tool_id(self._tool, "codebase-observer")
        sys.monitoring.register_callback(self._tool, events.PY_START, self._on_start)
        sys.monitoring.register_callback(self._tool, events.PY_UNWIND, self._on_unwind)
        sys.monitoring.set_events(self._tool, events.PY_START | events.PY_UNWIND)
        sys.monitoring.restart_events()

    def stop(self) -> None:
        events = sys.monitoring.events
        sys.monitoring.set_events(self._tool, 0)
        sys.monitoring.register_callback(self._tool, events.PY_START, None)
        sys.monitoring.register_callback(self._tool, events.PY_UNWIND, None)
        sys.monitoring.free_tool_id(self._tool)

    def __enter__(self) -> "CallMonitor":
        self.start()
        return self

    def __exit__(self, *exc: object) -> None:
        self.stop()


def write_runtime_layer(
    conn: sqlite3.Connection,
    source: str,
    edges: dict[tuple[str, str, str, str], dict],
    stats: dict[tuple[str, str], dict],
) -> None:
    """Replace one runtime producer's layer. Edge keys are (src, dst, kind, route);
    values hold count, errors and optionally p95_ms."""
    db.clear_source(conn, source)
    conn.executemany(
        "INSERT INTO edges (src, dst, kind, source, route, count, errors, p95_ms)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        [
            (src, dst, kind, source, route, v["count"], v.get("errors", 0), v.get("p95_ms"))
            for (src, dst, kind, route), v in edges.items()
        ],
    )
    conn.executemany(
        "INSERT INTO node_stats VALUES (?, ?, ?, ?, ?, ?)",
        [
            (node, source, route, v["count"], v.get("errors", 0), v.get("p95_ms"))
            for (node, route), v in stats.items()
        ],
    )


def write_synthetic(conn: sqlite3.Connection, monitor: CallMonitor, recorder: RequestRecorder) -> None:
    kinds = {row["id"]: row["kind"] for row in conn.execute("SELECT id, kind FROM nodes")}
    known = set(kinds)
    handlers = {
        (row["src"], row["dst"])
        for row in conn.execute("SELECT src, dst FROM edges WHERE source = 'static' AND kind = 'route'")
    }
    edges: dict[tuple[str, str, str, str], dict] = {}
    stats: dict[tuple[str, str], dict] = {}

    def bump(table: dict, key: tuple, field: str, amount: int) -> None:
        entry = table.setdefault(key, {"count": 0, "errors": 0})
        entry[field] += amount

    def route_of(trace_id: int) -> str:
        # Requests that matched no declared route (404, 405) are not request paths.
        route = recorder.routes.get(trace_id)
        return route if route and f"route:{route}" in known else OUTSIDE_REQUEST

    errors_by_trace: dict[tuple[int, str], int] = {}
    for (trace_id, name), count in monitor.errors.items():
        node = db.resolve_node(known, name)
        if node:
            errors_by_trace[(trace_id, node)] = errors_by_trace.get((trace_id, node), 0) + count
            for route in (route_of(trace_id), ALL_ROUTES):
                bump(stats, (node, route), "errors", count)

    for (trace_id, caller_name, callee_name), count in monitor.calls.items():
        callee = db.resolve_node(known, callee_name)
        if callee is None:
            continue
        route = route_of(trace_id)
        caller = db.resolve_node(known, caller_name) if caller_name else None
        if caller and kinds[caller] == "class":
            caller = None  # a class body running at import time, not a call site
        failed = min(count, errors_by_trace.get((trace_id, callee), 0))
        if caller is None and route != OUTSIDE_REQUEST:
            src = f"route:{route}"
            kind = "route" if (src, callee) in handlers else "framework"
        elif caller is not None and caller != callee:
            src, kind = caller, "call"
        else:
            src, kind = None, ""
        for scope in (route, ALL_ROUTES):
            if caller != callee:
                bump(stats, (callee, scope), "count", count)
            if src is not None:
                bump(edges, (src, callee, kind, scope), "count", count)
                bump(edges, (src, callee, kind, scope), "errors", failed)

    write_runtime_layer(conn, db.SYNTHETIC, edges, stats)
    requests = [route for route in recorder.routes.values() if f"route:{route}" in known]
    db.record_producer(
        conn, db.SYNTHETIC, db.git_revision(),
        f"requests={len(requests)} routes={len(set(requests))}",
    )
