"""Static producer: package tree, symbols, routes, imports, calls and layers.

Imports come from grimp (the engine under import-linter). Symbols and routes
come from the syntax tree. Call edges come from pyright's call hierarchy over
LSP, so cross-file and method calls are resolved by a type checker, not guessed.
"""

import ast
import hashlib
import sqlite3
import sys
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

import grimp

from observer import db
from observer.lsp import LspClient

HTTP_METHODS = {"get", "post", "put", "patch", "delete"}
ROUTES_GROUP = "routes"


@dataclass
class Symbol:
    id: str
    kind: str
    name: str
    parent: str
    path: Path
    line_start: int
    line_end: int
    name_column: int
    content_hash: str
    is_protocol: bool = False
    is_wrapper: bool = False


@dataclass
class Route:
    method: str
    path: str
    handler: str

    @property
    def id(self) -> str:
        return f"route:{self.method} {self.path}"


@dataclass
class ModuleIndex:
    symbols: list[Symbol] = field(default_factory=list)
    routes: list[Route] = field(default_factory=list)


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _is_protocol(node: ast.ClassDef) -> bool:
    return any(
        (isinstance(base, ast.Name) and base.id == "Protocol")
        or (isinstance(base, ast.Attribute) and base.attr == "Protocol")
        for base in node.bases
    )


def _is_wrapper(node: ast.stmt) -> bool:
    """A function decorated with functools.wraps stands in for another one."""
    for decorator in getattr(node, "decorator_list", []):
        target = decorator.func if isinstance(decorator, ast.Call) else decorator
        name = target.attr if isinstance(target, ast.Attribute) else getattr(target, "id", "")
        if name == "wraps":
            return True
    return False


def _string_keyword(call: ast.Call, name: str) -> str:
    for keyword in call.keywords:
        if keyword.arg == name and isinstance(keyword.value, ast.Constant):
            return str(keyword.value.value)
    return ""


def _router_prefixes(tree: ast.Module) -> dict[str, str]:
    """Module-level ``name = APIRouter(prefix="/x")`` assignments."""
    prefixes: dict[str, str] = {}
    for statement in tree.body:
        if not (isinstance(statement, ast.Assign) and isinstance(statement.value, ast.Call)):
            continue
        for target in statement.targets:
            if isinstance(target, ast.Name):
                prefixes[target.id] = _string_keyword(statement.value, "prefix")
    return prefixes


def _routes_of(function: ast.FunctionDef | ast.AsyncFunctionDef, prefixes: dict[str, str], handler: str) -> list[Route]:
    routes = []
    for decorator in function.decorator_list:
        if not (isinstance(decorator, ast.Call) and isinstance(decorator.func, ast.Attribute)):
            continue
        owner = decorator.func.value
        if decorator.func.attr not in HTTP_METHODS or not isinstance(owner, ast.Name):
            continue
        if owner.id not in prefixes or not decorator.args:
            continue
        first = decorator.args[0]
        if isinstance(first, ast.Constant) and isinstance(first.value, str):
            routes.append(Route(decorator.func.attr.upper(), prefixes[owner.id] + first.value, handler))
    return routes


def index_module(module: str, path: Path) -> ModuleIndex:
    source = path.read_text()
    lines = source.splitlines()
    tree = ast.parse(source)
    prefixes = _router_prefixes(tree)
    index = ModuleIndex()

    def visit(body: list[ast.stmt], parent: str, inside_function: bool) -> None:
        for statement in body:
            if not isinstance(statement, ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef):
                continue
            is_class = isinstance(statement, ast.ClassDef)
            scope = f"{parent}.<locals>" if inside_function else parent
            symbol_id = f"{scope}.{statement.name}"
            keyword = "class " if is_class else "def "
            line_text = lines[statement.lineno - 1]
            segment = "\n".join(lines[statement.lineno - 1 : statement.end_lineno])
            index.symbols.append(
                Symbol(
                    id=symbol_id,
                    kind="class" if is_class else "function",
                    name=statement.name,
                    parent=parent,
                    path=path,
                    line_start=statement.lineno,
                    line_end=statement.end_lineno or statement.lineno,
                    name_column=line_text.index(keyword) + len(keyword),
                    content_hash=_sha(segment.encode()),
                    is_protocol=is_class and _is_protocol(statement),
                    is_wrapper=not is_class and _is_wrapper(statement),
                )
            )
            if not is_class and not inside_function:
                index.routes.extend(_routes_of(statement, prefixes, symbol_id))
            visit(statement.body, symbol_id, inside_function=not is_class)

    visit(tree.body, module, inside_function=False)
    return index


def _module_path(src_root: Path, module: str, is_package: bool) -> Path:
    base = src_root.joinpath(*module.split("."))
    return base / "__init__.py" if is_package else base.with_suffix(".py")


def read_layer_contracts(config: Path) -> list[tuple[str, list[list[str]]]]:
    """Layers contracts from import-linter's pyproject config, top layer first.
    Modules joined by ``|`` share a rank and must stay independent."""
    data = tomllib.loads(config.read_text())
    contracts = data.get("tool", {}).get("importlinter", {}).get("contracts", [])
    return [
        (contract["name"], [[m.strip() for m in layer.split("|")] for layer in contract["layers"]])
        for contract in contracts
        if contract.get("type") == "layers"
    ]


def _layer_of(module: str, layer_modules: list[str]) -> str | None:
    matches = [m for m in layer_modules if module == m or module.startswith(m + ".")]
    return max(matches, key=len) if matches else None


def _violation(importer: str, imported: str, contracts: list[tuple[str, list[list[str]]]]) -> str | None:
    for name, layers in contracts:
        ranks = {module: rank for rank, group in enumerate(layers) for module in group}
        src = _layer_of(importer, list(ranks))
        dst = _layer_of(imported, list(ranks))
        if src is None or dst is None or src == dst:
            continue
        if ranks[src] >= ranks[dst]:
            return name
    return None


def _write_nodes(
    conn: sqlite3.Connection,
    graph: grimp.ImportGraph,
    package: str,
    src_root: Path,
    indexes: dict[str, ModuleIndex],
    layer_modules: list[str],
) -> None:
    hashes: dict[str, str] = {}

    def insert(node_id, kind, name, parent, path, start, end, layer, is_protocol, content_hash,
               is_wrapper=False) -> None:
        conn.execute(
            "INSERT INTO nodes VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (node_id, kind, name, parent, str(path) if path else None, start, end, layer,
             int(is_protocol), int(is_wrapper), content_hash),
        )

    def add_module(module: str) -> str:
        children = sorted(graph.find_children(module))
        path = _module_path(src_root, module, is_package=bool(children))
        own_hash = _sha(path.read_bytes())
        child_hashes = [add_module(child) for child in children]
        content_hash = _sha("".join([own_hash, *child_hashes]).encode()) if children else own_hash
        hashes[module] = content_hash
        parent = module.rpartition(".")[0] or None
        layer = _layer_of(module, layer_modules)
        insert(module, "package" if children else "module", module.rpartition(".")[2], parent,
               path, None, None, layer, False, content_hash)
        for symbol in indexes[module].symbols:
            insert(symbol.id, symbol.kind, symbol.name, symbol.parent, symbol.path,
                   symbol.line_start, symbol.line_end, layer, symbol.is_protocol, symbol.content_hash,
                   symbol.is_wrapper)
        return content_hash

    add_module(package)
    routes = [route for index in indexes.values() for route in index.routes]
    if routes:
        insert(ROUTES_GROUP, "group", "HTTP routes", None, None, None, None, None, False,
               _sha("".join(sorted(route.id for route in routes)).encode()))
    for route in routes:
        insert(route.id, "route", f"{route.method} {route.path}", ROUTES_GROUP, None, None, None,
               None, False, None)
        _add_edge(conn, route.id, route.handler, "route")


def _add_edge(conn: sqlite3.Connection, src: str, dst: str, kind: str, count: int = 1,
              violation: str | None = None, line: int | None = None) -> None:
    conn.execute(
        """
        INSERT INTO edges (src, dst, kind, source, count, violation, line)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT DO UPDATE SET count = count + excluded.count
        """,
        (src, dst, kind, db.STATIC, count, violation, line),
    )


def _write_imports(conn: sqlite3.Connection, graph: grimp.ImportGraph,
                   contracts: list[tuple[str, list[list[str]]]]) -> None:
    for importer in sorted(graph.modules):
        for imported in sorted(graph.find_modules_directly_imported_by(importer)):
            details = graph.get_import_details(importer=importer, imported=imported)
            line = min((detail["line_number"] for detail in details), default=None)
            _add_edge(conn, importer, imported, "import", count=max(len(details), 1),
                      violation=_violation(importer, imported, contracts), line=line)


def _write_calls(conn: sqlite3.Connection, src_root: Path, indexes: dict[str, ModuleIndex]) -> None:
    symbols = [symbol for index in indexes.values() for symbol in index.symbols]
    by_location = {(symbol.path.resolve(), symbol.line_start - 1): symbol for symbol in symbols}
    ids = {symbol.id for symbol in symbols}
    nested: dict[str, list[tuple[int, int]]] = {}
    for symbol in symbols:
        if symbol.parent in ids and ".<locals>." in symbol.id:
            nested.setdefault(symbol.parent, []).append((symbol.line_start, symbol.line_end))
    command = [str(Path(sys.executable).parent / "basedpyright-langserver"), "--stdio"]
    with LspClient(command, src_root, [src_root]) as client:
        for path in sorted({symbol.path for symbol in symbols}):
            client.open(path)
        for symbol in symbols:
            if symbol.kind != "function":
                continue
            for call in client.outgoing_calls(symbol.path, symbol.line_start - 1, symbol.name_column):
                target_path = Path(call["to"]["uri"].removeprefix("file://")).resolve()
                target = by_location.get((target_path, call["to"]["selectionRange"]["start"]["line"]))
                if target is None or target.id == symbol.id:
                    continue
                # Calling a class runs its __init__; that is the name runtime traces report.
                constructor = f"{target.id}.__init__"
                dst = constructor if target.kind == "class" and constructor in ids else target.id
                # pyright reports calls made inside a nested function for the
                # outer one too; they belong to the nested function's own node.
                lines = [
                    line
                    for line in (r["start"]["line"] + 1 for r in call["fromRanges"])
                    if not any(start <= line <= end for start, end in nested.get(symbol.id, []))
                ]
                if not lines:
                    continue
                _add_edge(conn, symbol.id, dst, "call", count=max(len(lines), 1),
                          line=min(lines, default=None))


def _write_implementations(conn: sqlite3.Connection, indexes: dict[str, ModuleIndex]) -> None:
    """Protocols are satisfied structurally, so no import or call links an
    adapter to its port. A class implements a protocol here when it defines
    every one of the protocol's methods."""
    symbols = [symbol for index in indexes.values() for symbol in index.symbols]
    methods: dict[str, set[str]] = {}
    for symbol in symbols:
        if symbol.kind == "function":
            methods.setdefault(symbol.parent, set()).add(symbol.name)
    classes = [symbol for symbol in symbols if symbol.kind == "class"]
    for protocol in (c for c in classes if c.is_protocol and methods.get(c.id)):
        for candidate in classes:
            if candidate.is_protocol or not methods[protocol.id] <= methods.get(candidate.id, set()):
                continue
            for method in sorted(methods[protocol.id]):
                _add_edge(conn, f"{candidate.id}.{method}", f"{protocol.id}.{method}", "implements")


def run_static_pass(package: str, src_root: Path, config: Path, db_path: Path) -> None:
    src_root = src_root.resolve()
    if str(src_root) not in sys.path:
        sys.path.insert(0, str(src_root))
    graph = grimp.build_graph(package, cache_dir=None)
    contracts = read_layer_contracts(config)
    layer_modules = [module for _, layers in contracts for group in layers for module in group]
    indexes = {
        module: index_module(
            module, _module_path(src_root, module, is_package=bool(graph.find_children(module)))
        )
        for module in graph.modules
    }

    conn = db.connect(db_path)
    with conn:
        conn.execute("DELETE FROM nodes")
        conn.execute("DELETE FROM contract_layers")
        db.clear_source(conn, db.STATIC)
        for name, layers in contracts:
            for rank, group in enumerate(layers):
                for module in group:
                    conn.execute("INSERT INTO contract_layers VALUES (?, ?, ?)", (name, rank, module))
        _write_nodes(conn, graph, package, src_root, indexes, layer_modules)
        _write_imports(conn, graph, contracts)
        _write_calls(conn, src_root, indexes)
        _write_implementations(conn, indexes)
        db.record_producer(conn, db.STATIC, db.git_revision(src_root),
                           f"package={package} modules={len(graph.modules)}")
    conn.close()
