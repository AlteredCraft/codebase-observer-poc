"""Live producer: OTLP spans in, a runtime dependency graph out.

Spans join the code graph on ``code.function.name``. Parent and child spans are
paired into edges with counts, error counts and p95 latency, the algorithm
Tempo's service graph uses between services, applied between functions.
"""

import math
import sqlite3
from collections import defaultdict

from opentelemetry.proto.collector.trace.v1.trace_service_pb2 import ExportTraceServiceRequest
from opentelemetry.proto.trace.v1.trace_pb2 import Span, Status

from observer import db
from observer.runtime import ALL_ROUTES, route_key, write_runtime_layer


def percentile(values: list[float], fraction: float) -> float:
    ordered = sorted(values)
    return ordered[max(math.ceil(fraction * len(ordered)) - 1, 0)]


def _attributes(pairs) -> dict[str, str | int]:
    result: dict[str, str | int] = {}
    for pair in pairs:
        kind = pair.value.WhichOneof("value")
        if kind in ("string_value", "int_value"):
            result[pair.key] = getattr(pair.value, kind)
    return result


def _store_spans(conn: sqlite3.Connection, payload: bytes) -> str | None:
    request = ExportTraceServiceRequest.FromString(payload)
    commit_sha = None
    for resource_spans in request.resource_spans:
        resource = _attributes(resource_spans.resource.attributes)
        commit_sha = str(resource.get("vcs.ref.head.revision", "")) or None
        for scope_spans in resource_spans.scope_spans:
            for span in scope_spans.spans:
                attributes = _attributes(span.attributes)
                status_code = int(attributes.get("http.response.status_code", 0))
                failed = span.status.code == Status.STATUS_CODE_ERROR or status_code >= 500
                conn.execute(
                    "INSERT OR REPLACE INTO spans VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        span.trace_id.hex(),
                        span.span_id.hex(),
                        span.parent_span_id.hex() or None,
                        attributes.get("code.function.name"),
                        route_key(attributes) if span.kind == Span.SPAN_KIND_SERVER else None,
                        (span.end_time_unix_nano - span.start_time_unix_nano) / 1e6,
                        int(failed),
                        commit_sha,
                    ),
                )
    return commit_sha


def aggregate(conn: sqlite3.Connection) -> None:
    """Rebuild the live layer from every stored span."""
    known = db.node_ids(conn)
    spans = {(row["trace_id"], row["span_id"]): row for row in conn.execute("SELECT * FROM spans")}
    trace_routes = {row["trace_id"]: row["route"] for row in spans.values() if row["route"]}
    samples: dict[tuple[str, str, str, str], list[tuple[float, int]]] = defaultdict(list)
    node_samples: dict[tuple[str, str], list[tuple[float, int]]] = defaultdict(list)

    def attributed_ancestor(row: sqlite3.Row) -> str | None:
        parent = spans.get((row["trace_id"], row["parent_id"]))
        while parent is not None:
            node = db.resolve_node(known, parent["node_id"] or "")
            if node:
                return node
            parent = spans.get((parent["trace_id"], parent["parent_id"]))
        return None

    for row in spans.values():
        node = db.resolve_node(known, row["node_id"] or "")
        route = trace_routes.get(row["trace_id"])
        if node is None or route is None or f"route:{route}" not in known:
            continue
        sample = (row["duration_ms"], row["error"])
        caller = attributed_ancestor(row)
        if row["route"]:
            key = (f"route:{route}", node, "route")
        elif caller and caller != node:
            key = (caller, node, "call")
        else:
            key = None
        for scope in (route, ALL_ROUTES):
            node_samples[(node, scope)].append(sample)
            if key:
                samples[(*key, scope)].append(sample)

    def summarize(values: list[tuple[float, int]]) -> dict:
        return {
            "count": len(values),
            "errors": sum(error for _, error in values),
            "p95_ms": round(percentile([duration for duration, _ in values], 0.95), 3),
        }

    write_runtime_layer(
        conn,
        db.LIVE,
        {key: summarize(values) for key, values in samples.items()},
        {key: summarize(values) for key, values in node_samples.items()},
    )


def ingest_otlp(conn: sqlite3.Connection, payload: bytes) -> None:
    with conn:
        commit_sha = _store_spans(conn, payload)
        aggregate(conn)
        traces = conn.execute("SELECT COUNT(DISTINCT trace_id) FROM spans").fetchone()[0]
        db.record_producer(conn, db.LIVE, commit_sha or "unknown", f"traces={traces}")
