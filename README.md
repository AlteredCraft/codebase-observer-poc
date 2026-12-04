# Codebase observer POC

One SQLite file holds a layered graph of a Python codebase. Separate passes
write layers into it (static analysis, layer contracts, test traces, live
spans, LLM labels), and a drill-down web view, an MCP server and a CI check
all read that same file.

The codebase being observed is `todo`, a small todo app (FastAPI + SQLite:
lists, todos with priorities, due dates and repeats, reminders) written for
this purpose. The tool itself is `observer` and takes any package name.

## Status: proof of concept, ideation phase

This repository is an experiment, not a product. It was built in one session
on 2026-11-28 to test one idea from a research document ("Codebase
visualization and request tracing: research", in
[`docs/`](docs/codebase-visualization-and-request-tracing-research.pdf)): that an
analysis pass writing a layered code graph, with a drill-down view on top and
runtime traces joined to it, is worth building.

What that means in practice:

- **Nothing here is a commitment.** The scope, the approach, the stack and the
  sample app are all open. Any of it can be replaced or dropped.
- **It answers "can this work", not "is this the right design".** Each of the
  six steps was built to the point where it runs end to end on one small app.
  None has been used on a real codebase.
- **The code is throwaway quality where that was faster.** The view is one
  HTML file. The static pass re-indexes everything. There is no migration
  path for `graph.db`; delete it and rebuild.
- **No decision has been made to continue.** The next step is to look at what
  the POC shows and decide what, if anything, to build.
- **A second session (2026-11-28 to 29) added UI mocks and stopped there.**
  Three interactive design mocks of the view are in [`mocks/`](mocks/README.md),
  with what building them showed. No code in `src/` changed and no direction
  was chosen.
- **A third session (2026-11-29) added an agent experiment to the Atlas mock.**
  `mocks/tour_server.py` serves an AG-UI endpoint behind `mocks/atlas.html`:
  ask a question and an agent writes a tour of the map, with every step
  checked against `graph.db`. It lives in `mocks/`, has its own dependency
  group and tests, and changes nothing in `src/`. See
  [`mocks/README.md`](mocks/README.md#ask-atlas-for-a-tour).
- **The same session investigated a "visual designer" and wrote it up.** The
  idea: describe a feature in conversation and have an agent draw the proposed
  implementation on the map before any code exists. It is a proposal with a
  one-day prototype defined, not started and not decided:
  [`docs/visual-designer-prd.md`](docs/visual-designer-prd.md).

- **A fourth session (2026-11-29) added Plotter, a mock with no fixed view.**
  The owner called the Atlas view "not novel" and asked for something that
  makes full use of dynamic UI generation. In `mocks/plotter.html` the agent
  composes a sheet for each question out of its own markup and figures bound
  to the graph, and `mocks/plotter_server.py` refuses any piece whose
  bindings the graph does not back. It also lives in `mocks/` and changes
  nothing in `src/`. The owner has not reviewed it. See
  [`mocks/README.md`](mocks/README.md#plotter-the-agent-composes-the-view).
- **A fifth session (2026-11-29) replaced the sample app.** The owner asked
  for a subject that is simpler and more familiar than a webhook relay, so
  that the views can be judged without first learning the domain. `relay` was
  removed and `todo` took its place, with the same layers and the same kinds
  of planted findings. `graph.db`, `mocks/data.js`, the kept tour and the
  kept sheets were rebuilt from it, and the hand-laid parts of the Atlas and
  Metro mocks were redone. In `src/observer` only two docstring examples
  changed. The earlier sessions' numbers and findings quoted in
  `mocks/README.md` and the PRD were measured on `relay` and say so. `relay`
  is in the git history up to commit `bad588d`.
- **On 2026-12-03 the owner chose the showcase demo.** After seeing the todo
  swap they said "that is very interesting, let's use that as the showcase
  demo" and asked for a visual guide to the interface. This is read as:
  Plotter, drawn on `todo`, is what gets shown to other people. It is not a
  decision that Plotter is the product's view or that the POC continues. The
  guide is [`docs/index.html`](docs/index.html), written to be served by
  GitHub Pages from `docs/`. Its screenshots open in a pan-and-zoom viewer
  because the owner found the first version hard to read. Pages is not
  switched on yet: see "State of the repository".

Where things stand in one paragraph: the six-step POC works on one small
app (now a todo app); four view mocks exist, and Plotter on `todo` is the
showcase demo without being chosen as the product's view; an agent can write tours on
the Atlas mock and compose whole sheets in the Plotter mock; the next
candidate piece of work is the visual designer prototype, which waits on the
owner's go-ahead.

See [Open questions](#open-questions) for what is undecided and
[Handoff for future agents](#handoff-for-future-agents) before changing
anything.

## Run it

```sh
uv sync

uv run observer static                 # 1. imports, symbols, calls, layers -> graph.db
uv run observer trace -- tests/todo    # 3. run pytest + Schemathesis with call recording
uv run observer diff                   #    static graph vs what the tests executed
uv run observer check                  #    exit 1 on layer violations (CI)
uv run observer label                  # 4. names and summaries (needs `ant auth login` or ANTHROPIC_API_KEY)
uv run observer serve                  # 2. view at http://127.0.0.1:8765
```

Live overlay (step 5), in two more terminals while `observer serve` runs:

```sh
OTEL_EXPORTER_OTLP_ENDPOINT=http://127.0.0.1:8765 uv run todo
uv run python scripts/traffic.py --todos 150
```

Then pick "Live traffic" in the view. The MCP server (step 6) is registered in
`.mcp.json` for Claude Code, or run `uv run observer mcp` (stdio).

Tests: `uv run pytest`.

## What each step is

| Step | Where | How |
|---|---|---|
| 1. Static pass | `observer/static_pass.py`, `observer/lsp.py` | Import graph from grimp. Symbols and FastAPI routes from the syntax tree. Call edges from pyright's call hierarchy over LSP (basedpyright). Layers and violations from the import-linter contract in `pyproject.toml`. |
| 2. First view | `observer/static/index.html`, `observer/server.py` | Cytoscape.js compound nodes, collapse and expand from package to function. Edges are rolled up to whatever is visible. Rows follow the layer order, so a violation is an arrow pointing up. |
| 3. Synthetic traces | `observer/runtime.py`, `observer/pytest_plugin.py` | `sys.monitoring` records every call in the package; the OpenTelemetry trace of the request gives its HTTP route. `call_diff` in `observer/graph.py` classifies each edge as confirmed, static only or runtime only. |
| 4. LLM labels | `observer/labels.py` | One title and summary per module and package, bottom-up, cached by content hash. A package hash covers its children. |
| 5. Live overlay | `observer/live.py`, `todo/api/code_attributes.py` | The todo app sets `code.function.name` on its spans and the git SHA on the resource. The observer accepts OTLP at `/v1/traces` and pairs parent and child spans into edges with count, error count and p95. |
| 6. MCP server | `observer/mcp_server.py` | `overview`, `search`, `describe`, `dependencies`, `request_path`, `graph_diff`, `layer_violations`, `check_import`. |

Every node id is a fully qualified Python name
(`todo.services.todos.TodoService.complete`). That is what OpenTelemetry
carries as `code.function.name` and what `module + "." + co_qualname` gives at
runtime, so all producers join on it without a mapping table.

## Findings planted in `todo`

The sample app contains known defects so there is something to find:

- **Layer violation**: `todo.services.reminders` imports a constant from
  `todo.adapters.notifier`. `observer check` and `lint-imports` both report it.
- **Dynamic dispatch**: `todo.domain.views.apply_view` calls through a dict of
  functions (the "today", "overdue", "upcoming", "done" and "all" views). The
  five targets appear as runtime-only edges. A sixth runtime-only edge was not
  planted: `ordering.in_display_order` passes `display_key` to `sorted`, which
  the static call graph does not count as a call.
- **Dead code**: `recurrence.legacy_next_workday`, `StatsService.export_csv`
  and `ReminderService.slow_reminders` have no caller; they appear as
  static-only edges, along with the start-up code the tests never reach
  (`bootstrap.main` and the three functions under it).
- **Slow and failing reminders**: `SimulatedNotifier` behaves by channel
  (`push` is slow, `sms` is refused 40% of the time, `pager` cannot be
  reached), which gives the live overlay real latency and error rates.
  `POST /reminders/send` sends one reminder at a time, so on the slow channel
  its p95 is several seconds.

Services depend on `Protocol` ports and adapters are injected in
`todo/bootstrap.py`. The static graph therefore has service-to-port calls and
the runtime graph has service-to-adapter calls. The static pass records which
classes structurally implement each protocol, and the diff treats the two as
one edge.

## Limits of this POC

- The research names scip-python or pyright for calls. This uses pyright
  (via basedpyright, which installs through uv with no separate Node setup).
- The static pass re-indexes everything on each run (about two seconds here).
  Only the LLM labels are incremental.
- Roll-ups are computed when read, not stored. A rolled-up p95 is the largest
  p95 among the edges underneath, not a true percentile of the combined calls.
- Live edges connect instrumented functions only (`@traced` and the HTTP
  handler), so a live edge can skip functions that the test traces show.
- A "request" is an HTTP route. Individual traces are aggregated per route.
- Route detection reads `@router.get("/x")` on a module-level
  `APIRouter(prefix=...)`. Routes registered another way are not found.
- The commit SHA is recorded per layer from `git rev-parse HEAD`. It does
  not note uncommitted changes in the working tree.

## What the POC showed

Stated as observations from this one app, not as conclusions:

- The fully qualified function name worked as the single join key across
  static edges, `sys.monitoring` traces and OpenTelemetry spans. No mapping
  table was needed.
- The static-versus-test diff produced only true findings on `relay`, the
  first sample app (4 runtime-only, 11 static-only), and again on `todo` (6
  runtime-only, 8 static-only), but only after four sources of false
  findings were handled: framework-invoked functions, decorator wrappers,
  `Protocol` ports versus their adapters, and trace ids colliding under
  Hypothesis. A real codebase will have more such cases.
- pyright's call hierarchy resolved cross-file and method calls well enough
  that no call edge was guessed. It took about two seconds for 33 modules
  (`relay`) and for 32 (`todo`).
- A layout that follows the layer order made the layer violation visible
  without any highlighting logic. At module depth the view is already crowded
  with edges for an app this small.
- LLM labels cached by content hash cost nothing on an unchanged second run.

Building the UI mocks added observations about the dataset itself: no call
order, labels stopping at modules, module dependencies that have no import
behind them, test-trace "errors" that are expected exceptions. They are
listed in [`mocks/README.md`](mocks/README.md#what-building-them-showed).

## Open questions

Scope:

- **Who is this for and what job does it do?** Understanding code you did not
  write, reviewing agent-written changes, enforcing architecture in CI, and
  giving agents a map are different products. The POC touches all four and
  commits to none.
- **Build or adopt?** The research names existing tools that cover parts of
  this (CodeBoarding, Understand-Anything, import-linter's explore UI,
  VizTracer). The part no open-source tool does is joining runtime traces to
  the static map. It is undecided whether to build a whole tool or only that
  join on top of something existing.
- **Python only, or more languages?** Everything here is Python-specific.
- **One repository or many services?** Nothing here crosses a process boundary.

Approach:

- **Call-graph source.** pyright over LSP was used because scip-python could
  not be run in the build session. SCIP gives stable symbol ids and a batch
  index; whether that matters has not been tested.
- **Dataset shape.** SQLite with roll-ups computed on read is fine at this
  size. Stored roll-ups, DuckDB, or per-commit history are untested.
- **Incremental indexing.** Only labels are incremental. The research treats
  per-commit re-indexing by content hash as a requirement for agent-written
  code.
- **What a "request" is.** Traces are aggregated per HTTP route. Following
  one individual request, or non-HTTP entry points (jobs, CLI, queues), is
  not supported.
- **Live instrumentation.** Live edges exist only between functions carrying
  `@traced`. Whether to instrument by hand, by sampling profiler, or with
  `sys.monitoring` in production is open.
- **The view.** A custom layered layout in one HTML file was the fastest way
  to see something. It will not scale to hundreds of modules as is, and it
  works as a search tool more than as a way to explore and learn a codebase.
  [`mocks/`](mocks/README.md) holds three interactive mocks that try other
  directions: a higher-fidelity layered map with tours (Atlas), HTTP routes
  as metro lines (Metro), and a strategy-game style world with a permanent
  shroud (Recon). The owner found them intriguing and preferred Recon over an
  earlier dungeon-crawler version, which was dropped. Which of the three, if
  any, becomes the view is open, and depends on the "who is this for"
  question above.
- **A fixed view or one an agent drives.** The Atlas mock can now take a
  question and have an agent write a tour of the map for it. Whether that is
  better than hand-written tours, and whether the view should be something an
  agent composes per question, is open. The owner has not yet compared the
  two. The Plotter mock is the far end of this question: no fixed view at
  all. The owner asked for it, called the result on `todo` "very
  interesting" and made it the showcase demo (2026-12-03). Whether it is the
  direction for the view is still open.
- **Whether to build the visual designer.** The PRD in
  [`docs/visual-designer-prd.md`](docs/visual-designer-prd.md) lists five
  decisions for the owner, starting with go or no-go on the prototype. It
  assumes the job is steering and reviewing agent-written changes, which is
  itself one of the undecided jobs under Scope.
- **Call order in traces.** All three mocks need the order of calls within a
  request and the dataset stores only counts per route. The mocks derive an
  order from call-site line numbers. Whether the trace pass should record it
  is open; see finding 1 in `mocks/README.md`.
- **The sample app.** `todo` (and `relay` before it) was written to contain
  findings. Pointing `observer` at a real codebase is the obvious next test
  and has not been done. Whether a familiar subject makes the views easier to
  judge, which is why the owner asked for the swap, is for the owner to say.
- **MCP tool surface.** The eight tools were chosen by guess. No agent has
  used them for real work.

## Handoff for future agents

Read `CLAUDE.md` first. It has the commands, the architecture, and the rules
that are easy to break.

### Next piece of work

**The visual designer prototype, if the owner says go.** Everything needed to
start is in [`docs/visual-designer-prd.md`](docs/visual-designer-prd.md): what
it is, the tools and their refusal rules, the shape of the shared state, the
constraints found in the code, the phases, and what counts as done.

- Do not start without the owner's answer to decisions 1 to 3 in the PRD's
  "Decisions for the owner". The PRD is a proposal.
- Phase 0 is a second mock in `mocks/` built on `mocks/tour_server.py`. It
  changes nothing in `src/`. Phase 1 changes the schema and needs a separate
  go-ahead.
- Before that, one thing only the owner can do is still open: compare an
  agent-written tour with the hand-written request tour in the Atlas mock
  (both now follow `POST /todos/{todo_id}/complete`). The result bears on whether an agent-driven view is worth more work.

Other candidates, from `mocks/README.md` "If this continues": record call
order in the trace pass, add function-level labels, point `observer` at a real
codebase.

### State of the repository

- The POC as built is the first commit on `main`. The research document it
  came from is in `docs/`; its "build order" list on page 10 is the spec the
  six steps follow.
- `uv run pytest` passes (66 tests) and `uv run --group mocks pytest mocks`
  passes (32 tests). `uv run lint-imports` and `uv run observer check` fail on
  purpose.
- `graph.db` is git-ignored and holds layers built from `todo` on
  2026-11-29. Rebuild it with the commands under "Run it" instead of trusting
  it. Delete it first if it predates the swap: the `spans` and `labels`
  tables keep rows for packages that no longer exist.
- `mocks/` holds three UI design mocks added in a second session (Atlas,
  Metro, Recon), ported to `todo` in the fifth. They are static HTML reading `mocks/data.js`, a snapshot
  written by `mocks/export_data.py`. They are not served by `observer serve`
  and nothing in `src/` or `tests/` depends on them. `mocks/README.md` has
  their status, what building them showed, and a suggested order of next
  steps. Work stopped there on 2026-11-29 with no direction chosen.
- `mocks/tour_server.py` (agent-written tours for Atlas) runs with
  `uv run --group mocks python mocks/tour_server.py` and is tested with
  `uv run --group mocks pytest mocks`. Plain `uv run pytest` does not collect
  those tests. Each question to the agent is a paid Claude API call.
- `mocks/plotter_server.py` (agent-composed sheets) runs with
  `uv run --group mocks python mocks/plotter_server.py` on port 8767. It
  reuses the loop in `tour_server.py` through a `Writer`, so a change to
  `run_agent` affects both. Four kept sheets about `todo` are checked in as
  `mocks/plotter_runs.js`.
- `docs/index.html` is the visual guide to Plotter, a single page with its
  pictures in `docs/img/`. To publish it, commit and push, then in the
  repository settings choose Pages, "Deploy from a branch", `main`, `/docs`.
  The address will be `https://alteredcraft.github.io/codebase-observer-poc/`.
  Everything in `docs/` is served, including the PDF and the PRD.
  `docs/.nojekyll` turns off Jekyll. `scripts/guide_screenshots.py` retakes
  the pictures from a running Plotter server. A copy of the guide is also a
  private Artifact of the owner's at
  https://claude.ai/artifact/4UPi6ASbApnoGhAU6gCKC4.
- `docs/` also holds the research document the POC came from and the visual
  designer PRD. The PRD's scripted spike was not kept; the document carries
  what it established and says which claims no one has tested.

How each step was verified, so you know what is and is not proven:

| Step | Verified by |
|---|---|
| Static pass | Tests on the fixture package; run on `relay` and on `todo`; violation matches `lint-imports` |
| View | Looked at in a browser in all three overlay modes. No automated UI tests |
| Synthetic traces | Tests on the fixture; run on `relay` and on `todo` with pytest and Schemathesis |
| LLM labels | Cache logic tested with a stub; one real run of 33 labels on `relay` and one of 32 on `todo` with `claude-opus-5-5` |
| Live overlay | Tests with hand-built OTLP payloads; one run of 150 events from a live `relay`; one run of 404 traces from a live `todo` |
| MCP server | One in-process test; one stdio smoke test of three tools |
| Agent tours (mock) | 15 tests with a scripted model; five real model runs of two questions on `relay` and one on `todo`; page checked in a browser at desktop and 400 px widths |
| Plotter (mock) | 17 tests with a scripted model; eight real model runs on `relay` and four on `todo` (0 pieces refused in either); page driven in a browser at desktop width and checked for horizontal scroll at 420 px. Kept sheets replayed against the checked-in data snapshot |
| Visual designer | Not built. Investigation with a scripted spike and no model call; see the PRD's "Evidence so far, and its limits" |

Working rules:

- Treat the planted defects in `todo` as fixtures. They are listed under
  "Findings planted in `todo`".
- After changing `observer`, re-run `observer static`, `observer trace -- tests/todo`
  and `observer diff`. The expected result is 6 runtime-only and 8
  static-only edges. A different count means the analysis changed.
- Do not treat anything under "Open questions" as settled because code for it
  exists, or because a document proposes it. If a task depends on one of
  them, ask the user which way to go.
- Keep this README's status, open questions and handoff sections current when
  a question gets answered or the state changes.

## License

MIT. See `LICENSE`. `src/observer/static/cytoscape.min.js` is Cytoscape.js,
also MIT, vendored with its own notice.
