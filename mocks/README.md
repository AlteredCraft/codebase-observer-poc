# UI mocks

Three interactive mocks of what the observer's view could be, made after the
POC to explore an "explore and learn" UX in place of the current "search" one.
They are design sketches. None of them is wired to `observer serve`, and
nothing in `src/` or `tests/` depends on this directory.

**Status: stopping point, 2026-11-29.** The mocks exist, the owner has looked
at them and called them intriguing, and no direction has been chosen. See
[Where this stopped](#where-this-stopped).

A later session the same day added one experiment on top of Atlas: an agent
that writes tours on request. It is described under
[Ask Atlas for a tour](#ask-atlas-for-a-tour). It is also a sketch, and it
does not change the status above.

| File | Idea |
|---|---|
| `atlas.html` | The traditional three-pane tool at higher fidelity. Layer lanes, module cards that expand into functions, three lenses (structure, tests vs static, live traffic), step-through of one request, guided tours, a reader with source. |
| `metro.html` | HTTP routes as metro lines. Modules are stations, shared code is an interchange, layers are zones. Pick a line and ride the request stop by stop with the call site next to the callee. |
| `recon.html` | A strategy-game style survey with a shroud. One continuous world: layers are territories, modules are bases, functions are buildings, and module dependencies are the only roads the rover can drive. The shroud lifts for good where the rover has been. Routes are missions with waypoints in call order; findings are intel. |

| Atlas | Metro | Recon |
|---|---|---|
| ![Atlas](screenshots/atlas.png) | ![Metro](screenshots/metro.png) | ![Recon](screenshots/recon.png) |

## Open one

Open the HTML file in a browser. Each page loads `data.js` from the same
directory and nothing else local (fonts come from Google Fonts).

Copies were also published as Claude artifacts during the session. They are
private to the repository owner and may not outlive the files here:
[Atlas](https://claude.ai/artifact/D3Q1tat11shQ8MWtNhamnL),
[Metro](https://claude.ai/artifact/2NWD5miiiYX7qkP8EBgN8a),
[Recon](https://claude.ai/artifact/1anwUCXsghEZYbBrEsTQBX).

How to start in each:

- **Atlas:** take a tour from the left rail, or pick a request and step it
  with the arrow keys.
- **Metro:** select `POST /ingest/{source_id}` and press Play.
- **Recon:** click to start, click a base to send the rover, or use W/A/S/D to
  drive out along the road in that direction. Space drives to the next
  mission waypoint.

## Ask Atlas for a tour

An experiment in having an agent drive the view. Atlas has three hand-written
tours. With `tour_server.py` running, the box at the top of the left rail
takes a question ("Walk me through POST /ingest/{source_id}") and an agent
writes a tour for it, which plays in the same coach panel as the hand-written
ones.

![A tour written by the agent](screenshots/atlas-agent-tour.png)

```sh
uv run --group mocks python mocks/tour_server.py   # needs `ant auth login` or ANTHROPIC_API_KEY; each question costs money
# open http://127.0.0.1:8766/atlas.html
uv run --group mocks pytest mocks                  # 15 tests, no model calls
```

How it works:

- The page and the server speak [AG-UI](https://docs.ag-ui.com), an event
  protocol between a front end and an agent. The page posts the question and
  its current view (lens, expanded modules, focus, route, step) to `/agent`
  and reads a stream of events back. There is no client library: the page has
  about 40 lines for the event stream and JSON Patch.
- The agent is Claude (`claude-opus-5-5`) in a tool loop inside
  `tour_server.py`. It has nine lookup tools over `graph.db` (the MCP
  server's queries, through `observer.graph`, plus the ordered request path
  and the never-ran split from `export_data.py`) and two tools that write the
  tour: `start_tour` and `add_step`.
- A tour lives in the run's shared state. Each step is a complete view of the
  map plus a paragraph, and reaches the page as a `STATE_DELTA` (a JSON Patch
  that appends to `/tour/steps`). The first step is on screen while the rest
  are still being written.
- `add_step` is checked against the graph before anything is sent: the node
  must exist, an edge must have at least one import or call under it, a
  request step must be on that route's path. A rejected step goes back to the
  model as a tool error and never reaches the page.
- Because the view travels with every question, "why does this only show up
  at runtime?" works when asked from a tour step.
- "Keep" under a generated tour appends that run's event log to
  `tour_runs.js`. The page rebuilds kept tours from the log on load, so they
  replay from the static file with no server and no model call. One kept tour
  is checked in.
- Opened through the server, the page gets `data.js` built from the same
  `graph.db` the agent reads. The checked-in `data.js` is only used when the
  file is opened directly.

Not used: A2UI. The page has one fixed widget (the map) and only its state
changes, which AG-UI shared state covers.

## What is real and what is not

- **Real:** the graph. `data.js` is a snapshot of `graph.db` for `relay` at
  commit `875c605`, with all three layers: the static pass, test traces
  (350 requests, 13 routes) and one live run of 150 events. Counts, error
  rates, p95 values, the layer violation, the 4 runtime-only and 11
  static-only calls all come from it.
- **Stand-in:** module and package titles and summaries. `observer label` was
  not run; `labels.json` holds hand-written text in the same shape, used only
  where the database has no label.
- **Derived in the export, not in `observer`:** the ordered call tree per
  route and the list of functions no test ran. See the findings below.
- **Hand-placed:** station positions in `metro.html` are tuned for `relay`.
  `atlas.html` and `recon.html` lay themselves out from the data.

## Regenerate the data

```sh
uv run observer static
uv run observer trace -- tests/relay
# optional, for the live layer: observer serve + relay + scripts/traffic.py (see the top-level README)
uv run python mocks/export_data.py
```

`tour_server.py` does not need this step: it builds the page's data from
`graph.db` on each load. Regenerating changes the dataset, so kept tours will
show as "older data" afterwards.

## Where this stopped

- Three mocks are kept: Atlas, Metro, Recon. The owner's reaction was that
  they are intriguing. No one of them has been picked, and it is not decided
  whether any becomes the real view.
- The third mock went through two versions. The first, `depths.html`, was a
  roguelike (ASCII glyphs, one floor per contract layer, rooms joined by
  stairs). The owner asked for something closer to a strategy game with a
  permanent shroud, and preferred the result, so `depths.html` was dropped.
  It is in the git history (commit `5d94197`).
- What the owner asked for in the third mock, in their words: "The codebase
  is the world to explore (on allowed paths)" and a fog of war where
  "once discovered, remains illuminated". Recon implements both: the rover
  drives only on dependency roads, and the shroud has two states with no
  dimmed "remembered" state.
- How they were checked: each was driven by a Playwright script (main flows,
  console clean, no horizontal scroll at 400 px) and looked at in
  screenshots. Nobody has done a long manual play-through. Not exercised:
  pinch zoom, clicking signposts in Recon, the end state of Recon with every
  mission done.

## What building them showed

Observations from building three different views on the same dataset. They
are about the data the observer produces as much as about the UI.

1. **Every explore-and-learn view needed call order, and the dataset does not
   have it.** Atlas steps through a request, Metro rides a line, Recon drives
   mission waypoints. All three need "what did this request do, in order".
   The `edges` table stores counts per route with no order, so
   `export_data.py` rebuilds a call tree and orders siblings by the line of
   the call site. Two calls on the same line fall back to name order, and
   Atlas re-sorts those in the browser. If any of these views is built for
   real, the trace pass should record order (a sequence number per call
   within a trace would do).
2. **Labels carry the learning, and they stop at modules.** The mocks read
   well because every module and package has a title and a one-line summary.
   Functions and classes have none, so the views fall back to the signature
   and docstring, and `relay` has almost no docstrings. Function-level
   labels, at least for functions on a request path, would matter more than
   any layout choice.
3. **"Which module depends on which" is not the import graph.** Services
   call adapters at runtime through `Protocol` ports, and handlers call
   services on an object injected with `Depends`. Neither has an import
   behind it. Test requests crossed 42 module-to-module links; 15 of them
   have no import (11 service to adapter, 4 handler to service). Recon draws
   those as a different kind of road next to the 77 imports. A view that
   shows only imports would hide a third of the paths requests actually take.
4. **The joined runtime data is the part people would not get elsewhere.**
   The three mocks are most distinct from an ordinary dependency graph where
   they use it: the request walk-through with the call-site line next to the
   callee, shared code as an interchange, the calls only traces saw.
5. **The findings fit every metaphor without forcing.** The layer violation
   (an arrow pointing up, track against zone rules, a red road), the dict
   dispatch only traces see, and code no test ran each had an obvious
   drawing in all three. That suggests the finding types are well chosen.
6. **"Functions no test ran" needs two categories.** Of the 8 such functions,
   4 are bootstrap entry points the tests do not start and 4 are code nothing
   reachable calls. Showing them as one list reads as 8 defects. The split is
   computed in `export_data.py` (`no_static_caller`); it belongs in
   `observer/graph.py` if it is kept.
7. **Test-trace "errors" are raised exceptions, including expected ones.**
   Schemathesis sends many requests that end in a 404 or 422, so
   `IngestService.ingest` shows 27 errors in 34 calls. The mocks label this
   "raised", not "failed". A view that coloured it as a failure rate would
   mislead.
8. **The live layer is thin.** Live edges exist only between route handlers
   and functions marked `@traced` (25 edges), and the traffic script
   exercises 8 of the 13 routes. In the live lens most of the map has to
   fade. The one strong live signal, `SimulatedTransport.send` failing 237
   of 468 calls, showed up clearly in all three.
9. **Layout: two of three generalise.** Atlas (lanes by contract rank) and
   Recon (bases in blocks, dependencies routed on a street grid so they
   bundle into shared highways) are computed from the data. Metro's station
   positions were placed by hand; an automatic transit-map layout is a
   project of its own. None has been tried on more than 27 modules.
10. **A map you uncover yourself is a different product from a map you are
    handed.** Atlas and Metro show everything and help you read it. Recon
    hides everything and records what you have visited. Whether "my own
    coverage of this codebase" is something people want tracked is a product
    question the mocks raise and do not answer.

## What the agent experiment showed

From five runs of two questions on `relay`, made while building it. The owner
has not yet compared a generated tour with the hand-written one, which is the
question the experiment exists to answer.

11. **It runs at a usable speed.** Three runs of "Walk me through POST
    /ingest/{source_id}" each took 26 to 27 seconds and produced 8 or 9
    steps. The first step was on screen after about 10 seconds and the rest
    arrived about 2 seconds apart. Token use was not recorded.
12. **Checked steps held.** In the kept run the agent made 8 lookups and 10
    tour-writing calls and none was rejected. The numbers it quoted in one run
    (23 of 32 calls raised, a 220 ms send inside a 254 ms route, 74 of 284
    sends raised) were compared with the tool results by hand and matched.
    Step text is still free text: nothing checks a claim about what a function
    does.
13. **A tour is tied to the trace run it was written against.** Steps quote
    counts, and the counts change between trace runs (32 ingest requests in
    one run of the tests, 34 in another, because Schemathesis generates
    them). The first version read `graph.db` on the server and `data.js` in
    the page, and the text disagreed with the reader pane. The server now
    builds the page's data from `graph.db`, and a kept tour records which
    dataset it was written against; the page marks it "older data" when that
    differs. Per-commit history in the dataset would be the real answer.
14. **Per-route and all-route counts collide in the view.** The agent quoted
    the ingest route's 284 sends on an edge view whose reader shows all 468.
    Both are right. The prompt now says which scope each kind of step shows.
    This is the "runtime rows always carry a route" rule from `CLAUDE.md`
    reaching the reader.
15. **Findings 1 and 2 came back.** The agent needs call order, so it uses the
    order derived in `export_data.py`. Labels stop at modules, so 5 of its 8
    lookups in the kept run were `describe` with the source included.
16. **Shared state answered a follow-up.** Asked "why does this only show up
    at runtime?" from the transforms step, the agent read the step in focus
    from the state and built a 5-step tour ending on the
    `TRANSFORMS[kind](payload, config)` line.
17. **The protocol part was small.** `ag-ui-protocol` 1.0.0 supplies event
    classes and an encoder. Mapping Claude's stream to AG-UI events is about
    80 lines in `run_agent`, and the page needed no library.

## If this continues

Not decisions, just the order that would get the most information first:

1. Pick which job the view is for (see "Open questions" in the top-level
   README). Onboarding points at Recon or the Atlas tours; reviewing a change
   or watching production points at Atlas or Metro.
2. Record call order in the trace pass, and move the two derived datasets
   (ordered request path, never-ran split) from `export_data.py` into
   `observer/graph.py`, so a view can be served from `/api/graph`.
3. Point `observer` at a real codebase and regenerate `data.js`. The mocks
   will show quickly which layouts survive more than 27 modules.

4. Compare a generated tour with "Life of a webhook" and decide whether the
   agent-driven view is worth more work. If it is, the next cheap tests are
   function-level labels (fewer source reads per tour) and a tour of a change
   ("walk me through this diff").
5. The larger candidate is the visual designer: the same checked-tool
   mechanism, with tools that propose nodes and edges instead of tour steps,
   so the agent draws a planned change on the map. It is specified in
   [`docs/visual-designer-prd.md`](../docs/visual-designer-prd.md), with a
   one-day prototype that would live here as `designer_server.py` and
   `designer.html`. It is not started and waits on the owner's decision.

## Known rough edges

- Agent tours: a tour cannot be removed from the page (delete its line in
  `tour_runs.js`); a kept tour's file holds the whole event log including
  tool results, about 65 KB per tour; the answer under the ask box is plain
  text; nothing stops a second browser tab from asking at the same time.

- `atlas.html`: edges run behind cards; card text is small when the whole map
  is fitted.
- `metro.html`: the all-lines view has crossings left of the adapters zone;
  the train marker moves in a straight line between stations.
- `recon.html`: conduit and violation lanes share highway geometry for part of
  their path; signposts crowd the highways at the default zoom; an order given
  mid-drive waits until the rover reaches the next base; the rover parks at
  the base's plaza, not at the individual building.
