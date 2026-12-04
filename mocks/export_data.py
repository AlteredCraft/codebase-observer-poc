"""Writes mocks/data.js: one snapshot of graph.db that every UI mock loads.

    uv run python mocks/export_data.py [graph.db]

The mocks are static HTML and read `window.OBSERVER_DATA`. This script is the
only link between them and the observer: it calls `graph.export_graph`, the
same document `/api/graph` serves, and adds three things a mock would
otherwise ask the server for: file sources, an ordered call tree per route,
and the findings list. Nothing here feeds back into `observer`.
"""

import json
import sqlite3
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

from observer import db, graph

HERE = Path(__file__).parent
REPO = HERE.parent
NODE_FIELDS = ("id", "kind", "name", "parent", "line_start", "line_end", "layer",
               "is_protocol", "is_wrapper", "title", "summary", "stats")


def relative(path: str | None) -> str | None:
    if path is None:
        return None
    try:
        return str(Path(path).resolve().relative_to(REPO))
    except ValueError:
        return path


def route_paths(data: dict[str, Any]) -> dict[str, list[dict[str, Any]]]:
    """Per route, the calls its test requests made as a depth-first call tree.

    The dataset has edge counts per route but no call order, so siblings are
    ordered by the line of the call site in the caller (the static edge, or
    the static edge to the port for a call that went through a Protocol).
    A function reached twice is listed again but not expanded again.
    """
    static_line = {(e["src"], e["dst"]): e["line"] for e in data["edges"] if e["line"] is not None}
    order_at_route = ["CodeAttributesMiddleware.__call__", "deps.", "<handler>",
                      "domain_error_response", "send_with_attributes"]

    def rank_at_route(edge: dict[str, Any]) -> int:
        if edge["kind"] == "route":
            return 2
        for index, marker in enumerate(order_at_route):
            if edge["dst"].endswith(marker) or marker in edge["dst"] and marker.endswith("."):
                return index
        return 3

    result = {}
    for route in data["routes"]:
        outgoing: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for edge in data["edges"]:
            if route in edge["synthetic"] and edge["kind"] in ("route", "call", "framework"):
                outgoing[edge["src"]].append(edge)

        def line_of(edge: dict[str, Any]) -> int:
            line = edge["line"] or static_line.get((edge["src"], edge.get("via_port") or ""))
            return line if line is not None else 10**6

        steps: list[dict[str, Any]] = []
        expanded: set[str] = set()

        def walk(node: str, depth: int, stack: tuple[str, ...]) -> None:
            edges = outgoing.get(node, [])
            if node.startswith("route:"):
                edges = sorted(edges, key=lambda e: (rank_at_route(e), e["dst"]))
            else:
                edges = sorted(edges, key=lambda e: (line_of(e), e["dst"]))
            for edge in edges:
                dst = edge["dst"]
                if dst in stack:
                    continue
                seen = dst in expanded
                line = edge["line"] or static_line.get((edge["src"], edge.get("via_port") or ""))
                steps.append({
                    "id": dst, "caller": node, "depth": depth, "kind": edge["kind"],
                    "count": edge["synthetic"][route]["count"],
                    "errors": edge["synthetic"][route]["errors"],
                    "line": line, "via_port": edge.get("via_port"),
                    "status": edge["status"], "repeat": seen,
                })
                if not seen:
                    expanded.add(dst)
                    walk(dst, depth + 1, (*stack, dst))

        walk(f"route:{route}", 0, (f"route:{route}",))
        result[route] = steps
    return result


def findings(data: dict[str, Any]) -> dict[str, list[dict[str, Any]]]:
    nodes = {node["id"]: node for node in data["nodes"]}
    protocol_classes = {node["id"] for node in data["nodes"] if node["is_protocol"]}
    never_ran = [
        node["id"] for node in data["nodes"]
        if node["kind"] == "function" and not node["is_wrapper"]
        and node["parent"] not in protocol_classes
        and not node["stats"].get("synthetic")
    ]
    called = {e["dst"] for e in data["edges"] if e["kind"] == "call" and e["static"]}
    return {
        "violations": [
            {"src": e["src"], "dst": e["dst"], "contract": e["violation"], "line": e["line"]}
            for e in data["edges"] if e["violation"]
        ],
        "runtime_only": [
            {"src": e["src"], "dst": e["dst"]} for e in data["edges"] if e["status"] == "runtime_only"
        ],
        "static_only": [
            {"src": e["src"], "dst": e["dst"], "line": e["line"]}
            for e in data["edges"] if e["status"] == "static_only"
        ],
        # Functions no test request executed. `no_static_caller` separates code
        # nothing refers to from entry points the tests simply do not start.
        "never_ran": [
            {"id": node_id, "no_static_caller": node_id not in called,
             "layer": nodes[node_id]["layer"]}
            for node_id in never_ran
        ],
    }


def bundle(conn: sqlite3.Connection) -> dict[str, Any]:
    """Everything a mock page reads as `window.OBSERVER_DATA`."""
    data = graph.export_graph(conn)
    handwritten = json.loads((HERE / "labels.json").read_text())
    sources: dict[str, str] = {}
    labelled_by_hand = 0
    nodes = []
    for node in data["nodes"]:
        path = relative(node["path"])
        if path and path not in sources and Path(REPO / path).is_file():
            sources[path] = (REPO / path).read_text()
        slim = {key: node[key] for key in NODE_FIELDS}
        slim["file"] = path
        if slim["title"] is None and node["id"] in handwritten:
            slim["title"], slim["summary"] = handwritten[node["id"]]
            labelled_by_hand += 1
        nodes.append(slim)

    return {
        "meta": {
            "package": next(n["id"] for n in data["nodes"] if n["kind"] == "package" and n["parent"] is None),
            "commit": next((p["commit_sha"] for p in data["producers"]), None),
            "labels": "observer label" if labelled_by_hand < len(nodes) / 2 else "hand-written for the mocks",
            "hand_written_labels": labelled_by_hand,
            "note": "Snapshot of graph.db written by mocks/export_data.py.",
        },
        "nodes": nodes,
        "edges": data["edges"],
        "layers": data["layers"],
        "producers": data["producers"],
        "routes": data["routes"],
        "paths": route_paths(data),
        "findings": findings(data),
        "sources": sources,
    }


def as_script(data: dict[str, Any]) -> str:
    return "window.OBSERVER_DATA = " + json.dumps(data, separators=(",", ":")) + ";\n"


def main() -> None:
    db_path = Path(sys.argv[1]) if len(sys.argv) > 1 else REPO / "graph.db"
    conn = db.connect(db_path)
    try:
        data = bundle(conn)
    finally:
        conn.close()
    out = HERE / "data.js"
    out.write_text(as_script(data))
    print(f"{out.relative_to(REPO)}: {out.stat().st_size // 1024} KB, {len(data['nodes'])} nodes, "
          f"{len(data['edges'])} edges, {len(data['sources'])} files, labels: {data['meta']['labels']}")
    for kind, items in data["findings"].items():
        print(f"  {kind}: {len(items)}")


if __name__ == "__main__":
    main()
