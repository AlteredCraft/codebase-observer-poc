import pytest
from conftest import FIXTURE, edge
from fastapi.testclient import TestClient

from observer import db
from observer.graph import call_diff
from observer.runtime import CallMonitor, install_recorder, write_synthetic

BUMP = "POST /counters/{key}"


def runtime_edge(conn, src, dst, kind="call", route="*"):
    return conn.execute(
        "SELECT * FROM edges WHERE src = ? AND dst = ? AND kind = ? AND source = 'synthetic'"
        " AND route = ?",
        (src, dst, kind, route),
    ).fetchone()


@pytest.fixture
def traced_conn(conn):
    recorder = install_recorder()
    from shop.api.app import create_app

    client = TestClient(create_app(), raise_server_exceptions=False)
    with CallMonitor("shop", FIXTURE, transparent=db.wrapper_names(conn)) as monitor:
        assert client.post("/counters/a").json() == {"value": 2}
        assert client.post("/counters/a", params={"rule": "negate"}).json() == {"value": -2}
        assert client.get("/counters/a/fail").status_code == 500
    with conn:
        write_synthetic(conn, monitor, recorder)
    return conn


def test_calls_are_aggregated_per_route_and_overall(traced_conn):
    src, dst = "shop.api.routes.bump", "shop.core.service.Counter.bump"
    assert runtime_edge(traced_conn, src, dst, route=BUMP)["count"] == 2
    assert runtime_edge(traced_conn, src, dst)["count"] == 2
    assert runtime_edge(traced_conn, src, dst, route="GET /counters/{key}/fail") is None


def test_dynamic_dispatch_shows_up_at_runtime(traced_conn):
    assert runtime_edge(traced_conn, "shop.core.pricing.apply", "shop.core.pricing.double")
    assert runtime_edge(traced_conn, "shop.core.pricing.apply", "shop.core.pricing.negate")
    assert edge(traced_conn, "shop.core.pricing.apply", "shop.core.pricing.double", "call") is None


def test_request_entry_points_hang_off_the_route(traced_conn):
    assert runtime_edge(
        traced_conn, f"route:{BUMP}", "shop.api.routes.bump", kind="route", route=BUMP
    )["count"] == 2


def test_functions_reached_through_the_framework_are_not_call_edges(traced_conn):
    dependency = runtime_edge(
        traced_conn, f"route:{BUMP}", "shop.api.routes.current_rule", kind="framework", route=BUMP
    )
    assert dependency["count"] == 2
    statuses = {(e["src"], e["dst"]): e["status"] for e in call_diff(traced_conn)}
    assert (f"route:{BUMP}", "shop.api.routes.current_rule") not in statuses


def test_decorator_wrappers_are_transparent(traced_conn):
    assert runtime_edge(traced_conn, "shop.api.routes.bump", "shop.core.service.Counter.bump")
    wrapper = traced_conn.execute(
        "SELECT COUNT(*) FROM edges WHERE source = 'synthetic' AND (src LIKE '%deco%' OR dst LIKE '%deco%')"
    ).fetchone()[0]
    assert wrapper == 0


def test_unmatched_requests_are_not_routes(conn):
    recorder = install_recorder()
    from shop.api.app import create_app

    client = TestClient(create_app())
    with CallMonitor("shop", FIXTURE) as monitor:
        assert client.delete("/counters/a").status_code == 405
    with conn:
        write_synthetic(conn, monitor, recorder)
    routes = {row["route"] for row in conn.execute("SELECT route FROM edges WHERE source = 'synthetic'")}
    assert not any(route.startswith("DELETE") for route in routes)


def test_exceptions_count_as_errors(traced_conn):
    stats = traced_conn.execute(
        "SELECT * FROM node_stats WHERE node_id = 'shop.core.service.Counter.fail'"
        " AND source = 'synthetic' AND route = '*'"
    ).fetchone()
    assert (stats["calls"], stats["errors"]) == (1, 1)
    failing = runtime_edge(traced_conn, "shop.api.routes.fail", "shop.core.service.Counter.fail")
    assert failing["errors"] == 1


def test_diff_classifies_edges(traced_conn):
    diff = {(e["src"], e["dst"]): e for e in call_diff(traced_conn)}
    confirmed = diff[("shop.core.service.Counter.bump", "shop.core.pricing.apply")]
    assert confirmed["status"] == "confirmed"
    runtime_only = diff[("shop.core.pricing.apply", "shop.core.pricing.double")]
    assert runtime_only["status"] == "runtime_only"
    static_only = diff[("shop.core.pricing.unused_helper", "shop.core.pricing.double")]
    assert static_only["status"] == "static_only"


def test_diff_joins_port_calls_to_their_implementation(traced_conn):
    diff = {(e["src"], e["dst"]): e for e in call_diff(traced_conn)}
    port = diff[("shop.core.service.Counter.bump", "shop.core.ports.Store.load")]
    assert port["status"] == "confirmed"
    implementation = diff[("shop.core.service.Counter.bump", "shop.infra.memory.MemoryStore.load")]
    assert implementation["status"] == "confirmed"
    assert implementation["via_port"] == "shop.core.ports.Store.load"


def test_rerun_replaces_the_layer(traced_conn):
    with traced_conn:
        db.clear_source(traced_conn, db.SYNTHETIC)
    assert traced_conn.execute(
        "SELECT COUNT(*) FROM edges WHERE source = 'synthetic'"
    ).fetchone()[0] == 0
    assert edge(traced_conn, "shop.core.service.Counter.bump", "shop.core.pricing.apply", "call")
