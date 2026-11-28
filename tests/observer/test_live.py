from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.common.trace_encoder import encode_spans
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry.trace import SpanKind, Status, StatusCode

from observer.live import ingest_otlp, percentile

ROUTE = "POST /counters/{key}"
MS = 1_000_000


def otlp_payload(service_durations_ms: list[int], failing: set[int] = frozenset()) -> bytes:
    """One trace per duration: server span -> unattributed span -> Counter.bump."""
    exporter = InMemorySpanExporter()
    provider = TracerProvider(resource=Resource.create({"vcs.ref.head.revision": "abc123"}))
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    tracer = provider.get_tracer("test")
    for index, duration in enumerate(service_durations_ms):
        server = tracer.start_span(
            "POST /counters/{key}",
            kind=SpanKind.SERVER,
            start_time=1000 * MS,
            attributes={
                "http.request.method": "POST",
                "http.route": "/counters/{key}",
                "code.function.name": "shop.api.routes.bump",
            },
        )
        context = trace.set_span_in_context(server)
        plain = tracer.start_span("framework internals", context=context, start_time=1000 * MS)
        service = tracer.start_span(
            "Counter.bump",
            context=trace.set_span_in_context(plain),
            start_time=1000 * MS,
            attributes={"code.function.name": "shop.core.service.Counter.bump"},
        )
        if index in failing:
            service.set_status(Status(StatusCode.ERROR))
        service.end(end_time=(1000 + duration) * MS)
        plain.end(end_time=(1000 + duration) * MS)
        server.end(end_time=(1000 + duration + 5) * MS)
    return encode_spans(exporter.get_finished_spans()).SerializeToString()


def live_edge(conn, src, dst, kind="call", route="*"):
    return conn.execute(
        "SELECT * FROM edges WHERE src = ? AND dst = ? AND kind = ? AND source = 'live'"
        " AND route = ?",
        (src, dst, kind, route),
    ).fetchone()


def test_percentile_is_nearest_rank():
    assert percentile([10, 20, 30, 40], 0.95) == 40
    assert percentile(list(range(1, 101)), 0.95) == 95
    assert percentile([7], 0.95) == 7


def test_spans_become_edges_with_latency_and_errors(conn):
    ingest_otlp(conn, otlp_payload([10, 20, 30, 400], failing={3}))
    call = live_edge(conn, "shop.api.routes.bump", "shop.core.service.Counter.bump")
    assert (call["count"], call["errors"], call["p95_ms"]) == (4, 1, 400)
    assert live_edge(conn, "shop.api.routes.bump", "shop.core.service.Counter.bump", route=ROUTE)
    entry = live_edge(conn, f"route:{ROUTE}", "shop.api.routes.bump", kind="route")
    assert (entry["count"], entry["p95_ms"]) == (4, 405)


def test_node_stats_and_commit_pinning(conn):
    ingest_otlp(conn, otlp_payload([10, 20]))
    stats = conn.execute(
        "SELECT * FROM node_stats WHERE node_id = 'shop.core.service.Counter.bump'"
        " AND source = 'live' AND route = '*'"
    ).fetchone()
    assert (stats["calls"], stats["errors"], stats["p95_ms"]) == (2, 0, 20)
    assert {row["commit_sha"] for row in conn.execute("SELECT commit_sha FROM spans")} == {"abc123"}
    producer = conn.execute("SELECT * FROM producers WHERE source = 'live'").fetchone()
    assert producer["commit_sha"] == "abc123"


def test_batches_accumulate_and_redelivery_is_idempotent(conn):
    first = otlp_payload([10])
    ingest_otlp(conn, first)
    ingest_otlp(conn, first)
    ingest_otlp(conn, otlp_payload([30]))
    call = live_edge(conn, "shop.api.routes.bump", "shop.core.service.Counter.bump")
    assert (call["count"], call["p95_ms"]) == (2, 30)
