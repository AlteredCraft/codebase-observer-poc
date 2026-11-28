"""Read side of the dataset, shared by the web view, the MCP server and the CLI."""

import sqlite3
from collections import defaultdict
from pathlib import Path
from typing import Any

from observer import db

ALL_ROUTES = "*"


def _implementations(conn: sqlite3.Connection) -> tuple[dict[str, set[str]], dict[str, set[str]]]:
    ports_of: dict[str, set[str]] = defaultdict(set)
    implementations_of: dict[str, set[str]] = defaultdict(set)
    for row in conn.execute("SELECT src, dst FROM edges WHERE kind = 'implements'"):
        ports_of[row["src"]].add(row["dst"])
        implementations_of[row["dst"]].add(row["src"])
    return ports_of, implementations_of


def call_diff(conn: sqlite3.Connection, runtime_source: str = db.SYNTHETIC) -> list[dict[str, Any]]:
    """Every call and route edge, classified against one runtime producer:

    confirmed     in the static graph and seen at runtime
    static_only   in the static graph, never seen: dead or untested
    runtime_only  seen at runtime, missing statically: dynamic dispatch

    A static call to a protocol method and the runtime call to the class that
    implements it count as the same edge, so dependency injection through
    ports does not show up as a mismatch.
    """
    kinds = {row["id"]: row["kind"] for row in conn.execute("SELECT id, kind FROM nodes")}
    ports_of, implementations_of = _implementations(conn)
    static = {
        (row["src"], row["dst"], row["kind"]): row
        for row in conn.execute(
            "SELECT * FROM edges WHERE source = 'static' AND kind IN ('call', 'route')"
        )
        # A call to a class without __init__ (dataclass, exception) runs no
        # Python function of ours, so no runtime trace could ever confirm it.
        if kinds.get(row["dst"]) == "function"
    }
    runtime = {
        (row["src"], row["dst"], row["kind"]): row
        for row in conn.execute(
            "SELECT * FROM edges WHERE source = ? AND route = ? AND kind IN ('call', 'route')",
            (runtime_source, ALL_ROUTES),
        )
    }

    result = []
    for (src, dst, kind), row in static.items():
        seen = runtime.get((src, dst, kind))
        via = next(
            (impl for impl in sorted(implementations_of[dst]) if (src, impl, kind) in runtime), None
        )
        result.append(
            {
                "src": src, "dst": dst, "kind": kind,
                "status": "confirmed" if seen or via else "static_only",
                "static_count": row["count"], "line": row["line"],
                "runtime_count": seen["count"] if seen else 0,
                "errors": seen["errors"] if seen else 0,
                "via_port": None, "implemented_by": via,
            }
        )
    for (src, dst, kind), row in runtime.items():
        if (src, dst, kind) in static:
            continue
        via = next((port for port in sorted(ports_of[dst]) if (src, port, kind) in static), None)
        result.append(
            {
                "src": src, "dst": dst, "kind": kind,
                "status": "confirmed" if via else "runtime_only",
                "static_count": 0, "line": None,
                "runtime_count": row["count"], "errors": row["errors"],
                "via_port": via, "implemented_by": None,
            }
        )
    return sorted(result, key=lambda e: (e["src"], e["dst"]))


def violations(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    rows = conn.execute(
        "SELECT src, dst, violation, line FROM edges WHERE violation IS NOT NULL ORDER BY src, dst"
    )
    return [dict(row) for row in rows]


def routes(conn: sqlite3.Connection) -> list[str]:
    rows = conn.execute("SELECT name FROM nodes WHERE kind = 'route' ORDER BY name")
    return [row["name"] for row in rows]


def export_graph(conn: sqlite3.Connection) -> dict[str, Any]:
    """The whole dataset in one document for the drill-down view, which rolls
    leaf edges up to whatever nodes are currently visible."""
    labels = {row["node_id"]: row for row in conn.execute("SELECT * FROM labels")}
    stats: dict[str, dict[str, dict[str, Any]]] = defaultdict(lambda: defaultdict(dict))
    for row in conn.execute("SELECT * FROM node_stats"):
        stats[row["node_id"]][row["source"]][row["route"]] = {
            "calls": row["calls"], "errors": row["errors"], "p95_ms": row["p95_ms"],
        }
    nodes = []
    for row in conn.execute("SELECT * FROM nodes ORDER BY id"):
        label = labels.get(row["id"])
        nodes.append(
            {
                **dict(row),
                "title": label["title"] if label else None,
                "summary": label["summary"] if label else None,
                "label_stale": bool(label and label["content_hash"] != row["content_hash"]),
                "stats": stats.get(row["id"], {}),
            }
        )

    edges: dict[tuple[str, str, str], dict[str, Any]] = {}
    for row in conn.execute("SELECT * FROM edges ORDER BY src, dst"):
        entry = edges.setdefault(
            (row["src"], row["dst"], row["kind"]),
            {"src": row["src"], "dst": row["dst"], "kind": row["kind"], "violation": None,
             "line": None, "static": 0, "status": None, "synthetic": {}, "live": {}},
        )
        if row["source"] == db.STATIC:
            entry.update(static=row["count"], violation=row["violation"], line=row["line"])
        else:
            entry[row["source"]][row["route"]] = {
                "count": row["count"], "errors": row["errors"], "p95_ms": row["p95_ms"],
            }
    for item in call_diff(conn):
        entry = edges[(item["src"], item["dst"], item["kind"])]
        entry["status"] = item["status"]
        entry["via_port"] = item["via_port"]

    return {
        "nodes": nodes,
        "edges": list(edges.values()),
        "layers": [dict(row) for row in conn.execute("SELECT * FROM contract_layers ORDER BY rank")],
        "producers": [dict(row) for row in conn.execute("SELECT * FROM producers")],
        "routes": routes(conn),
    }


def node_source(conn: sqlite3.Connection, node_id: str) -> str | None:
    row = conn.execute(
        "SELECT path, line_start, line_end FROM nodes WHERE id = ?", (node_id,)
    ).fetchone()
    if row is None or row["path"] is None:
        return None
    lines = Path(row["path"]).read_text().splitlines()
    if row["line_start"] is None:
        return "\n".join(lines)
    return "\n".join(lines[row["line_start"] - 1 : row["line_end"]])


class Hierarchy:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self.nodes = {row["id"]: row for row in conn.execute("SELECT * FROM nodes")}

    def lift(self, node_id: str, level: str) -> str:
        """The ancestor of a node at a roll-up level: function (the node itself),
        module, or package (the top-level children of the root package)."""
        node = self.nodes[node_id]
        if level == "function":
            return node_id
        while node["kind"] in ("function", "class"):
            node = self.nodes[node["parent"]]
        if level == "package":
            while node["parent"] and self.nodes[node["parent"]]["parent"]:
                node = self.nodes[node["parent"]]
            if node["kind"] == "route":
                node = self.nodes[node["parent"]]
        return node["id"]

    def subtree(self, node_id: str) -> set[str]:
        children: dict[str, list[str]] = defaultdict(list)
        for node in self.nodes.values():
            if node["parent"]:
                children[node["parent"]].append(node["id"])
        found, pending = set(), [node_id]
        while pending:
            current = pending.pop()
            found.add(current)
            pending.extend(children[current])
        return found


def rollup(conn: sqlite3.Connection, level: str = "module") -> list[dict[str, Any]]:
    """Edges aggregated to one level of the hierarchy, every producer side by side."""
    hierarchy = Hierarchy(conn)
    statuses = {(e["src"], e["dst"], e["kind"]): e["status"] for e in call_diff(conn)}
    rolled: dict[tuple[str, str], dict[str, Any]] = {}
    rows = conn.execute("SELECT * FROM edges WHERE route IN ('', ?) AND kind != 'implements'", (ALL_ROUTES,))
    for row in rows:
        if row["src"] not in hierarchy.nodes or row["dst"] not in hierarchy.nodes:
            continue
        src, dst = hierarchy.lift(row["src"], level), hierarchy.lift(row["dst"], level)
        if src == dst:
            continue
        entry = rolled.setdefault(
            (src, dst),
            {"src": src, "dst": dst, "imports": 0, "static_calls": 0, "synthetic_calls": 0,
             "live_calls": 0, "live_errors": 0, "live_p95_ms": None, "violation": None,
             "confirmed": 0, "static_only": 0, "runtime_only": 0},
        )
        if row["source"] == db.STATIC:
            entry["imports" if row["kind"] == "import" else "static_calls"] += row["count"]
            entry["violation"] = entry["violation"] or row["violation"]
        elif row["source"] == db.SYNTHETIC:
            entry["synthetic_calls"] += row["count"]
        else:
            entry["live_calls"] += row["count"]
            entry["live_errors"] += row["errors"]
            entry["live_p95_ms"] = max(entry["live_p95_ms"] or 0, row["p95_ms"] or 0)
    for (src, dst, kind), status in statuses.items():
        key = (hierarchy.lift(src, level), hierarchy.lift(dst, level))
        if key in rolled:
            rolled[key][status] += 1
    return sorted(rolled.values(), key=lambda e: (e["src"], e["dst"]))


def search(conn: sqlite3.Connection, query: str, limit: int = 25) -> list[dict[str, Any]]:
    pattern = f"%{query}%"
    rows = conn.execute(
        """
        SELECT n.id, n.kind, n.layer, n.path, n.line_start, l.title
        FROM nodes n LEFT JOIN labels l ON l.node_id = n.id
        WHERE n.id LIKE ? OR l.title LIKE ? OR l.summary LIKE ?
        ORDER BY LENGTH(n.id) LIMIT ?
        """,
        (pattern, pattern, pattern, limit),
    )
    return [dict(row) for row in rows]


def describe(conn: sqlite3.Connection, node_id: str) -> dict[str, Any] | None:
    node = conn.execute("SELECT * FROM nodes WHERE id = ?", (node_id,)).fetchone()
    if node is None:
        return None
    label = conn.execute("SELECT * FROM labels WHERE node_id = ?", (node_id,)).fetchone()
    children = conn.execute(
        "SELECT id, kind FROM nodes WHERE parent = ? ORDER BY id", (node_id,)
    ).fetchall()
    stats = conn.execute(
        "SELECT source, calls, errors, p95_ms FROM node_stats WHERE node_id = ? AND route = ?",
        (node_id, ALL_ROUTES),
    ).fetchall()
    return {
        **{key: node[key] for key in ("id", "kind", "layer", "path", "line_start", "line_end")},
        "title": label["title"] if label else None,
        "summary": label["summary"] if label else None,
        "children": [dict(child) for child in children],
        "runtime": [dict(row) for row in stats],
    }


def dependencies(conn: sqlite3.Connection, node_id: str) -> dict[str, list[dict[str, Any]]]:
    """What a node (with everything inside it) depends on and what depends on
    it, grouped by the module on the other side."""
    hierarchy = Hierarchy(conn)
    inside = hierarchy.subtree(node_id)
    level = "function" if hierarchy.nodes[node_id]["kind"] == "function" else "module"
    result: dict[str, dict[tuple[str, str], dict[str, Any]]] = {"uses": {}, "used_by": {}}
    for row in conn.execute("SELECT * FROM edges WHERE route IN ('', ?)", (ALL_ROUTES,)):
        if row["src"] not in hierarchy.nodes or row["dst"] not in hierarchy.nodes:
            continue
        if (row["src"] in inside) == (row["dst"] in inside):
            continue
        direction = "uses" if row["src"] in inside else "used_by"
        other = hierarchy.lift(row["dst"] if direction == "uses" else row["src"], level)
        entry = result[direction].setdefault(
            (other, row["kind"]),
            {"node": other, "kind": row["kind"], "layer": hierarchy.nodes[other]["layer"],
             "static": 0, "synthetic": 0, "live": 0, "violation": None},
        )
        entry[row["source"]] += row["count"]
        entry["violation"] = entry["violation"] or row["violation"]
    return {direction: sorted(entries.values(), key=lambda e: (e["node"], e["kind"]))
            for direction, entries in result.items()}


def request_path(conn: sqlite3.Connection, route: str, source: str = db.SYNTHETIC) -> list[dict[str, Any]]:
    """The calls one request route made, walked outward from its entry point."""
    outgoing: dict[str, list[sqlite3.Row]] = defaultdict(list)
    for row in conn.execute(
        "SELECT * FROM edges WHERE source = ? AND route = ? ORDER BY src, dst", (source, route)
    ):
        outgoing[row["src"]].append(row)
    path, seen, frontier, depth = [], set(), [f"route:{route}"], 0
    while frontier:
        following = []
        for src in frontier:
            for row in outgoing[src]:
                if (row["src"], row["dst"]) in seen:
                    continue
                seen.add((row["src"], row["dst"]))
                path.append({"depth": depth, "src": row["src"], "dst": row["dst"],
                             "count": row["count"], "errors": row["errors"], "p95_ms": row["p95_ms"]})
                following.append(row["dst"])
        frontier, depth = following, depth + 1
    return path


def check_import(conn: sqlite3.Connection, importer: str, imported: str) -> dict[str, Any]:
    """Would ``importer`` importing ``imported`` break a layer contract?"""
    layers = conn.execute("SELECT * FROM contract_layers").fetchall()

    def layer_of(module: str, contract: str) -> sqlite3.Row | None:
        matches = [
            row for row in layers
            if row["contract"] == contract
            and (module == row["module"] or module.startswith(row["module"] + "."))
        ]
        return max(matches, key=lambda row: len(row["module"]), default=None)

    for contract in sorted({row["contract"] for row in layers}):
        src, dst = layer_of(importer, contract), layer_of(imported, contract)
        if src is None or dst is None or src["module"] == dst["module"]:
            continue
        if src["rank"] >= dst["rank"]:
            relation = "is independent of" if src["rank"] == dst["rank"] else "sits below"
            return {"allowed": False, "contract": contract,
                    "reason": f"{src['module']} {relation} {dst['module']}"}
    return {"allowed": True, "contract": None, "reason": "no layer contract forbids it"}
