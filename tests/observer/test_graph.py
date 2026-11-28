import asyncio
import json

from test_live import otlp_payload
from test_runtime import BUMP, traced_conn  # noqa: F401

from observer import graph
from observer.live import ingest_otlp


def rolled(conn, level, src, dst):
    return next((e for e in graph.rollup(conn, level) if (e["src"], e["dst"]) == (src, dst)), None)


def test_rollup_to_modules_combines_every_producer(traced_conn):
    ingest_otlp(traced_conn, otlp_payload([10, 50]))
    entry = rolled(traced_conn, "module", "shop.api.routes", "shop.core.service")
    assert entry["synthetic_calls"] == 3
    assert (entry["live_calls"], entry["live_p95_ms"]) == (2, 50)
    upward = rolled(traced_conn, "module", "shop.core.service", "shop.infra.memory")
    assert upward["violation"] == "Shop layers"
    assert upward["imports"] == 1
    dispatch = rolled(traced_conn, "function", "shop.core.pricing.apply", "shop.core.pricing.double")
    assert (dispatch["static_calls"], dispatch["runtime_only"]) == (0, 1)


def test_rollup_to_packages(traced_conn):
    entry = rolled(traced_conn, "package", "shop.api", "shop.core")
    assert entry["imports"] == 1 and entry["synthetic_calls"] == 3
    assert rolled(traced_conn, "package", "routes", "shop.api")["synthetic_calls"] == 5
    assert rolled(traced_conn, "package", "shop.core", "shop.core") is None


def test_dependencies_cross_the_node_boundary_only(conn):
    result = graph.dependencies(conn, "shop.core")
    uses = {(e["node"], e["kind"]) for e in result["uses"]}
    assert ("shop.infra.memory", "import") in uses
    assert not any(node.startswith("shop.core") for node, _ in uses)
    assert ("shop.api.app", "import") in {(e["node"], e["kind"]) for e in result["used_by"]}
    violation = next(e for e in result["uses"] if e["node"] == "shop.infra.memory")
    assert violation["violation"] == "Shop layers"


def test_request_path_walks_out_from_the_route(traced_conn):
    path = graph.request_path(traced_conn, BUMP)
    assert (path[0]["src"], path[0]["dst"], path[0]["depth"]) == (
        f"route:{BUMP}", "shop.api.routes.bump", 0,
    )
    edges = {(step["src"], step["dst"]) for step in path}
    assert ("shop.core.service.Counter.bump", "shop.infra.memory.MemoryStore.save") in edges
    assert not any("fail" in dst for _, dst in edges)


def test_check_import_applies_the_layer_contract(conn):
    assert graph.check_import(conn, "shop.api.routes", "shop.core.pricing")["allowed"]
    below = graph.check_import(conn, "shop.core.pricing", "shop.api.routes")
    assert not below["allowed"] and "sits below" in below["reason"]
    sibling = graph.check_import(conn, "shop.api.routes", "shop.infra.memory")
    assert not sibling["allowed"] and "independent" in sibling["reason"]


def test_search_and_describe(conn):
    assert graph.search(conn, "unused")[0]["id"] == "shop.core.pricing.unused_helper"
    described = graph.describe(conn, "shop.core.service.Counter")
    assert {child["id"] for child in described["children"]} >= {"shop.core.service.Counter.bump"}
    assert graph.describe(conn, "nope") is None


def test_export_has_statuses_for_the_view(traced_conn):
    exported = graph.export_graph(traced_conn)
    edges = {(e["src"], e["dst"], e["kind"]): e for e in exported["edges"]}
    dispatch = edges[("shop.core.pricing.apply", "shop.core.pricing.double", "call")]
    assert dispatch["status"] == "runtime_only"
    assert dispatch["synthetic"]["*"]["count"] == 1
    assert BUMP in exported["routes"]
    json.dumps(exported)


def test_mcp_tools_read_the_same_dataset(graph_db, monkeypatch):
    from observer.mcp_server import server

    monkeypatch.setenv("OBSERVER_DB", str(graph_db))
    tools = {tool.name for tool in asyncio.run(server.list_tools())}
    assert {"overview", "describe", "dependencies", "request_path", "graph_diff",
            "layer_violations", "check_import", "search"} <= tools
    result = asyncio.run(server.call_tool("layer_violations", {}))
    assert "shop.infra.memory" in json.dumps(result, default=str)
