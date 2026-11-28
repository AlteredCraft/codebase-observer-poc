import argparse
import subprocess
import sys
import tomllib
from pathlib import Path

from observer import db, graph


def _default_package(config: Path) -> str | None:
    if not config.exists():
        return None
    data = tomllib.loads(config.read_text())
    return data.get("tool", {}).get("importlinter", {}).get("root_package")


def _static(args: argparse.Namespace) -> int:
    from observer.static_pass import run_static_pass

    run_static_pass(args.package, args.src, args.config, args.db)
    conn = db.connect(args.db)
    counts = dict(conn.execute("SELECT kind, COUNT(*) FROM nodes GROUP BY kind").fetchall())
    edges = dict(
        conn.execute("SELECT kind, COUNT(*) FROM edges WHERE source = 'static' GROUP BY kind").fetchall()
    )
    print(f"nodes: {counts}")
    print(f"static edges: {edges}")
    return 0


def _trace(args: argparse.Namespace) -> int:
    command = [
        sys.executable, "-m", "pytest", "-p", "observer.pytest_plugin",
        "--observe-package", args.package, "--observe-src", str(args.src),
        "--observe-db", str(args.db),
        *[f"--observe-transparent={module}" for module in args.transparent],
        *args.pytest_args,
    ]
    result = subprocess.run(command)
    conn = db.connect(args.db)
    summary = conn.execute("SELECT info FROM producers WHERE source = 'synthetic'").fetchone()
    print(f"synthetic layer written: {summary['info'] if summary else 'nothing recorded'}")
    return result.returncode


def _diff(args: argparse.Namespace) -> int:
    conn = db.connect(args.db)
    diff = graph.call_diff(conn)
    for status in ("runtime_only", "static_only", "confirmed"):
        chosen = [edge for edge in diff if edge["status"] == status]
        print(f"\n{status}: {len(chosen)}")
        if status == "confirmed" and not args.all:
            continue
        for edge in chosen:
            print(f"  {edge['src']} -> {edge['dst']}")
    return 0


def _check(args: argparse.Namespace) -> int:
    conn = db.connect(args.db)
    found = graph.violations(conn)
    for violation in found:
        print(f"{violation['violation']}: {violation['src']} imports {violation['dst']}"
              f" (line {violation['line']})")
    print(f"{len(found)} layer violation(s)")
    return 1 if found else 0


def _label(args: argparse.Namespace) -> int:
    import anthropic

    from observer.labels import ClaudeLabeler, LabelRefused, run_label_pass

    try:
        result = run_label_pass(db.connect(args.db), ClaudeLabeler())
    except TypeError as exc:
        # The SDK raises a bare TypeError when it finds no credentials.
        if "authentication" not in str(exc):
            raise
        print("no Anthropic credentials found: run `ant auth login` or set ANTHROPIC_API_KEY", file=sys.stderr)
        return 2
    except anthropic.AuthenticationError:
        print("the Anthropic API rejected the credentials", file=sys.stderr)
        return 2
    except (anthropic.APIError, LabelRefused) as exc:
        print(f"labelling stopped: {exc}. Labels written so far are kept.", file=sys.stderr)
        return 1
    print(f"labelled {result.labelled}, unchanged {result.cached}, empty {result.skipped}")
    return 0


def _serve(args: argparse.Namespace) -> int:
    import uvicorn

    from observer.server import create_app

    print(f"view: http://127.0.0.1:{args.port}   OTLP traces: http://127.0.0.1:{args.port}/v1/traces")
    uvicorn.run(create_app(args.db), host="127.0.0.1", port=args.port, log_level="warning")
    return 0


def _mcp(args: argparse.Namespace) -> int:
    import os

    from observer.mcp_server import main as run_mcp

    os.environ.setdefault("OBSERVER_DB", str(args.db))
    run_mcp()
    return 0


def main() -> None:
    parser = argparse.ArgumentParser(prog="observer", description="Layered code graph for a Python package")
    parser.add_argument("--db", type=Path, default=Path("graph.db"), help="dataset file")
    parser.add_argument("--config", type=Path, default=Path("pyproject.toml"),
                        help="pyproject with the import-linter contracts")
    parser.add_argument("--src", type=Path, default=Path("src"), help="directory containing the package")
    parser.add_argument("--package", help="root package (default: import-linter's root_package)")
    commands = parser.add_subparsers(dest="command", required=True)

    commands.add_parser("static", help="index imports, symbols, calls and layers").set_defaults(run=_static)
    trace = commands.add_parser("trace", help="run pytest with call recording; args after -- go to pytest")
    trace.add_argument("--transparent", action="append", default=[],
                       help="extra qualified name whose frames are skipped")
    trace.add_argument("pytest_args", nargs="*")
    trace.set_defaults(run=_trace)
    diff = commands.add_parser("diff", help="static graph versus test traces")
    diff.add_argument("--all", action="store_true", help="also list confirmed edges")
    diff.set_defaults(run=_diff)
    commands.add_parser("check", help="fail on layer violations (for CI)").set_defaults(run=_check)
    commands.add_parser("label", help="name and summarize modules and packages with Claude").set_defaults(run=_label)
    serve = commands.add_parser("serve", help="drill-down view and OTLP receiver")
    serve.add_argument("--port", type=int, default=8765)
    serve.set_defaults(run=_serve)
    commands.add_parser("mcp", help="MCP server over stdio").set_defaults(run=_mcp)

    args = parser.parse_args()
    args.package = args.package or _default_package(args.config)
    if args.package is None:
        parser.error("no --package given and no [tool.importlinter] root_package in the config")
    sys.exit(args.run(args))
