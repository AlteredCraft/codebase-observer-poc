# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

A proof of concept with two packages in `src/`:

- `observer` is the tool: it builds a layered code graph of a Python package in one SQLite file (`graph.db`) and serves a drill-down view, an MCP server and a CI check from it.
- `relay` is the subject: a small FastAPI + SQLite webhook relay that exists to be observed. It contains defects planted on purpose (see below).

`README.md` maps each of the six build steps to its module and lists the known limits.

**Status: ideation-phase POC.** Scope and approach are undecided. Code existing for something does not make it a decision. Before extending or redesigning, read the README sections "Open questions" and "Handoff for future agents", and ask the user when a task depends on an open question.

`mocks/` holds three interactive UI design mocks (`atlas.html`, `metro.html`, `recon.html`) added after the POC. They are static pages that read `mocks/data.js`, a snapshot of `graph.db` written by `uv run python mocks/export_data.py`. They are sketches: not served by `observer serve`, not covered by tests, and nothing in `src/` imports from there. Do not wire them into `observer` or treat one as the chosen view without asking; `mocks/README.md` records where that work stopped and what it found.

`mocks/tour_server.py` is an experiment on top of Atlas: an AG-UI endpoint where Claude writes a tour of the map for a question, each step checked against `graph.db` and sent as a JSON Patch on shared state. It is the one part of `mocks/` with tests (`mocks/test_tour_server.py`, a hand-built graph and a scripted model, no API calls) and its own `mocks` dependency group. When run through this server the page's `data.js` is built from `graph.db`, not read from the snapshot file. `mocks/tour_runs.js` holds kept tours as AG-UI event logs and is rewritten by the server's `POST /tours`.

**Next candidate work: the visual designer.** `docs/visual-designer-prd.md` is a PRD for having an agent draw a proposed implementation on the map before code is written, built on the `tour_server.py` pattern (checked tools writing JSON Patch into AG-UI shared state). It is a proposal: do not start it until the user has answered the decisions it lists. The README section "Handoff for future agents" says where to begin.

## Commands

```sh
uv sync
uv run pytest                                   # everything (about 3 s)
uv run pytest tests/observer/test_runtime.py    # one file
uv run pytest tests/relay/test_api.py::test_replay_creates_new_deliveries   # one test

uv run observer static                # rebuild nodes + static edges in graph.db (full re-index)
uv run observer trace -- tests/relay  # run pytest with call recording -> synthetic layer
uv run observer diff                  # static vs test traces
uv run observer check                 # exits 1 on layer violations
uv run observer label                 # LLM labels; needs `ant auth login` or ANTHROPIC_API_KEY, costs money
uv run observer serve                 # view + OTLP receiver on :8765
uv run lint-imports                   # import-linter on relay

uv run --group mocks python mocks/tour_server.py   # Atlas with agent tours on :8766; each question is a paid API call
uv run --group mocks pytest mocks                  # tests for tour_server.py (not collected by plain `uv run pytest`)
```

Live overlay: with `observer serve` running, start `OTEL_EXPORTER_OTLP_ENDPOINT=http://127.0.0.1:8765 uv run relay`, then `uv run python scripts/traffic.py`.

`observer static` deletes and rewrites all nodes, so run it before `trace`; the trace pass resolves runtime names against the nodes that exist. There is no lint or format command configured.

## Expected failures

`uv run lint-imports` and `uv run observer check` fail by design: `relay.services.replay` imports from `relay.adapters`. Do not fix this, the dict dispatch in `relay/domain/transforms.py`, or the uncalled functions (`retry.legacy_schedule`, `StatsService.export_csv`, `ReplayService.slow_endpoint_ids`). They are the findings the tool is meant to surface, and the README documents them. After a correct run, `observer diff` reports 4 runtime-only and 11 static-only edges; a different count after a change to `observer` means the change altered the analysis.

## Architecture of `observer`

**One dataset, many producers, many consumers.** `observer/db.py` holds the schema. Producers each write one `source` into the `edges` and `node_stats` tables and record themselves in `producers`:

| source | producer | written by |
|---|---|---|
| `static` | `static_pass.py` | grimp (imports), `ast` (symbols, routes), pyright call hierarchy over LSP via `lsp.py` (calls), import-linter config in `pyproject.toml` (layers, violations) |
| `synthetic` | `runtime.py` + `pytest_plugin.py` | `sys.monitoring` call recording during tests, keyed by OTel trace id |
| `live` | `live.py` | OTLP spans posted to `/v1/traces`; parent/child spans paired into edges with count, errors, p95 |
| (labels table) | `labels.py` | Claude, cached by `content_hash` |

Consumers (`server.py` + `static/index.html`, `mcp_server.py`, `cli.py`) all go through `graph.py`. Put new queries there, not in a consumer.

**The join key is the node id.** Every node id is a fully qualified Python name (`relay.services.ingest.IngestService.ingest`; nested functions use `<locals>`). The static pass builds it from the syntax tree, the runtime pass from `module + "." + code.co_qualname`, and live spans carry it as `code.function.name`. `db.resolve_node` folds names with no node (lambdas, comprehensions) into their nearest ancestor. Routes are nodes with id `route:METHOD /path` under the `routes` group.

**Runtime rows always carry a route.** `route` is `''` for static edges. Runtime producers write each edge twice: once per request route and once under `'*'` (all routes). Query one or the other; summing across routes double counts.

**Edge kinds:** `import`, `call`, `route` (route to handler), `framework` (function reached through library frames during a request: middleware, `Depends`), `implements` (class method to the `Protocol` method it structurally satisfies). `graph.call_diff` compares only `call` and `route` edges, and uses `implements` so a static service-to-port call and the runtime service-to-adapter call count as one confirmed edge.

**Call attribution rules in `runtime.CallMonitor`** (each one removed a class of false findings):

- Only the direct caller counts. Standard-library frames (contextlib, functools) and `functools.wraps` wrappers are skipped; any other foreign frame makes the callee an entry point. Wrappers are found by the static pass (`nodes.is_wrapper`) and read by the pytest plugin.
- The plugin starts in `pytest_load_initial_conftests`, before conftest imports the package, because decorators run at import and OTel instrumentation binds to the tracer provider when the app is created.
- Trace ids come from `os.urandom` (`UnseededIds`). Hypothesis reseeds the global `random` per example, and the OTel default id generator uses it, so Schemathesis requests would otherwise share trace ids.
- Requests that match no declared route (404, 405) are filed under `(no route)`.

**The view** (`static/index.html`, plain JS, Cytoscape vendored in `static/`) receives the whole graph from `/api/graph` and does roll-up and layout in the browser: each leaf edge is lifted to the deepest visible ancestor of its endpoints, and rows follow import-linter layer rank so a violation points upward. `graph.rollup` is the server-side equivalent used by the MCP server.

## Architecture of `relay`

Layers, top first, enforced by the import-linter contract in `pyproject.toml`: `bootstrap` → `api | adapters` → `services` → `domain`. Services depend on `Protocol` ports in `relay/domain/ports.py`; `relay/bootstrap.py` is the only place adapters are constructed and injected. `relay/telemetry.py` (`@traced`, `code.function.name`) sits outside the contract. Route detection in the static pass requires a module-level `APIRouter(prefix=...)` with `@router.<method>("...")` decorators and no prefix on `include_router`, so keep that shape when adding routes.

`SimulatedTransport` picks behaviour from the URL host (`ok.test`, `slow.test`, `flaky.test`, `down.test`); nothing makes real outbound requests.

## Tests

`tests/observer` runs against a small fixture package, `tests/observer/fixture/shop`, with its own import-linter config. It has one instance of each thing the tool must handle (layer violation, dict dispatch, unused function, protocol port, `functools.wraps` decorator, `Depends`). Several tests assert exact line numbers and counts in that fixture, so editing it means updating those. The static pass starts a pyright language server, which `conftest.py` does once per session.

`tests/relay/test_schemathesis.py` generates requests from the OpenAPI schema; `observer trace` relies on it to exercise every route.
