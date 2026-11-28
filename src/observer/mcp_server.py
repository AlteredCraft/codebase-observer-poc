"""MCP server over the code graph dataset, so a coding agent reads the same
map the drill-down view shows."""

import os
import sqlite3
from typing import Any, Literal

from mcp.server.mcpserver import MCPServer

from observer import db, graph

server = MCPServer(
    "code-graph",
    instructions=(
        "Layered code graph of this repository: static imports and calls, layer contracts, "
        "runtime traces from tests and live traffic, and LLM summaries. Node ids are fully "
        "qualified Python names. Start with overview, then search or describe."
    ),
)


def _conn() -> sqlite3.Connection:
    return db.connect(os.environ.get("OBSERVER_DB", "graph.db"))


@server.tool()
def overview() -> dict[str, Any]:
    """Top-level packages with their summaries, the layer order, the edges
    between packages, and which producers have written to the dataset."""
    conn = _conn()
    root_children = conn.execute(
        """
        SELECT n.id, n.kind, n.layer, l.title, l.summary
        FROM nodes n LEFT JOIN labels l ON l.node_id = n.id
        WHERE n.parent IN (SELECT id FROM nodes WHERE parent IS NULL AND kind = 'package')
        ORDER BY n.id
        """
    ).fetchall()
    return {
        "packages": [dict(row) for row in root_children],
        "layers_top_first": [
            dict(row) for row in conn.execute("SELECT * FROM contract_layers ORDER BY rank, module")
        ],
        "edges": graph.rollup(conn, "package"),
        "producers": [dict(row) for row in conn.execute("SELECT * FROM producers")],
        "routes": graph.routes(conn),
    }


@server.tool()
def search(query: str) -> list[dict[str, Any]]:
    """Find nodes whose qualified name, title or summary contains the text."""
    return graph.search(_conn(), query)


@server.tool()
def describe(node_id: str, include_source: bool = False) -> dict[str, Any]:
    """One node: kind, layer, file and lines, summary, children and runtime
    statistics. Set include_source to get its code."""
    conn = _conn()
    result = graph.describe(conn, node_id)
    if result is None:
        return {"error": f"no node {node_id!r}; use search to find the id"}
    if include_source:
        result["source"] = graph.node_source(conn, node_id)
    return result


@server.tool()
def dependencies(node_id: str) -> dict[str, Any]:
    """What a node (and everything inside it) uses and what uses it, with
    static, test-trace and live counts and any layer violation."""
    conn = _conn()
    if graph.describe(conn, node_id) is None:
        return {"error": f"no node {node_id!r}; use search to find the id"}
    return graph.dependencies(conn, node_id)


@server.tool()
def request_path(route: str, source: Literal["synthetic", "live"] = "synthetic") -> list[dict[str, Any]]:
    """The functions one HTTP route calls, in call order from the entry point.
    Route looks like "POST /ingest/{source_id}"; overview lists them. Source
    picks test traces (every call) or live spans (instrumented functions, with p95)."""
    return graph.request_path(_conn(), route, source)


@server.tool()
def graph_diff(status: Literal["static_only", "runtime_only", "confirmed"]) -> list[dict[str, Any]]:
    """Call edges by how the static graph compares with test traces:
    static_only is dead or untested code, runtime_only is dynamic dispatch the
    static analysis could not see."""
    return [edge for edge in graph.call_diff(_conn()) if edge["status"] == status]


@server.tool()
def layer_violations() -> list[dict[str, Any]]:
    """Imports that break a layer contract, with the importing line."""
    return graph.violations(_conn())


@server.tool()
def check_import(importer: str, imported: str) -> dict[str, Any]:
    """Before adding an import, check whether it would break a layer contract.
    Both arguments are module names."""
    return graph.check_import(_conn(), importer, imported)


def main() -> None:
    server.run("stdio")
