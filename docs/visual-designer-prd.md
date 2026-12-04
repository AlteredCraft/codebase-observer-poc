# PRD: Visual designer

**Status: proposal, 2026-11-29. Nothing here is built and nothing is decided.**
The owner asked for an investigation of this idea and then for this document.
Building it is the suggested next step, not a commitment. The
[decisions for the owner](#decisions-for-the-owner) need answers before work
goes past the prototype.

## Summary

The owner's description: "we talk to the AI and it shows us visually what the
implementation would be."

A person describes a feature or change in conversation. An agent that reads
`graph.db` answers by drawing the proposed implementation on the map of the
existing code, before any code is written: new modules, classes, functions and
routes in the right layer, new imports and calls, and the existing functions
that would change. Layer-contract violations and the blast radius of each
change show while the design is being drafted. The person and the agent revise
the design on the map. The approved design becomes the spec for implementation,
and later the built code is checked against it with the same graph.

Running example, on the sample app `relay`: "Add a dead-letter queue for
deliveries that exhaust their retries, with a route to list and requeue them."

**Note, added later on 2026-11-29:** the sample app `relay` (a webhook relay)
has since been replaced by `todo` (a todo app). The running example, the
node ids in the state example and the evidence in this document refer to
`relay` as it was at commit `bad588d`. A prototype built now needs an
equivalent request on `todo`, for example "let me snooze a reminder until
tomorrow, with a route to list snoozed todos". That request has not been
tried against the constraints listed below.

## Why this, why here

- The repository already produces the three things a design preview needs: a
  code graph with stable ids, a layer contract that can test an edge that does
  not exist yet (`graph.check_import`), and runtime data that says what a
  change would touch.
- The Atlas tour experiment (`mocks/tour_server.py`) showed the mechanism
  works: an agent restricted to checked tools writes into shared state, the
  page renders it as it arrives, and nothing reaches the screen that the graph
  does not support. A design is the same mechanism with different tools.
- It commits to one of the jobs listed under "Who is this for" in the README:
  reviewing and steering agent-written changes. A design drawn on the real
  graph is reviewable before the code exists, and checkable after.

## Who it is for

A developer about to hand a feature to a coding agent (or to write it
themselves) in a codebase with a layer contract. They want to see where the
change lands and what it touches, correct it cheaply, and later confirm that
what was built is what was agreed.

## What exists to build on

| Piece | Where | State |
|---|---|---|
| AG-UI endpoint, Claude tool loop mapped to AG-UI events, model seam for tests | `mocks/tour_server.py` (`run_agent`, `ClaudeModel`, `Model`) | Working, 15 tests |
| Page-side AG-UI client: event stream reader, JSON Patch, shared state sent with each question | `mocks/atlas.html`, "guide" section | Working |
| Layered map computed from data: lanes by contract rank, module cards, functions, edges | `mocks/atlas.html` | Working for 27 modules |
| Lookups an agent uses to read the graph | `Atlas.lookup` in `mocks/tour_server.py`, over `observer/graph.py` | Working |
| Test of a proposed import against the layer contract | `graph.check_import` | Working, tested |
| Kept runs as replayable event logs | `mocks/tour_runs.js`, `POST /tours` | Working |

## Goals

1. From one request in plain language, show a proposed design on the map
   within about a minute, appearing piece by piece as it is drafted.
2. Every proposed node and edge is valid against the graph: ids are well
   formed, parents exist or are themselves proposed, the layer is derived from
   the package and never supplied by the model.
3. A proposed edge that would break the layer contract is flagged when it is
   proposed.
4. Each existing node the design modifies shows its blast radius from data the
   repository already has.
5. The design can be revised in conversation, and the revision changes the
   same design instead of starting again.
6. An approved design is a file a coding agent can implement from.
7. After implementation, the built graph can be compared with the design.

Goals 1 to 5 are the prototype. Goals 6 and 7 are later phases.

## Not goals

- Writing function bodies. The design stops at signature and intent.
- A general diagramming tool. Everything on screen is the code graph or a
  proposed change to it.
- A2UI. The page is one fixed map whose data changes, which AG-UI shared state
  already carries. This was checked: over AG-UI, A2UI is sent as a whole
  surface replacement, and no existing A2UI component is a graph or canvas.
- More than Python, more than one repository, or codebases without a layer
  contract.
- Replacing or changing `observer serve`. The prototype lives in `mocks/`.

## How it works

### Carrier

AG-UI over HTTP and server-sent events, as in the tour mock. The design is a
document in the run's shared state. The server changes it with `STATE_DELTA`
events (JSON Patch) that it builds itself after checking a tool call. The model
never writes a patch.

| What | AG-UI message |
|---|---|
| The design: nodes, edges, check results, impact | `STATE_SNAPSHOT` once, then `STATE_DELTA` per accepted tool call |
| What the agent did, and why a call was rejected | `TOOL_CALL_START`, `TOOL_CALL_ARGS`, `TOOL_CALL_END`, `TOOL_CALL_RESULT` |
| The agent's reply | `TEXT_MESSAGE_*` |
| A design fork that needs the person (later phase) | `RUN_FINISHED` with an interrupt outcome, answered through `resume` on the next run |
| The person's edits | `state` on the next run's input, plus a user message that names the edit |

### Shape of the design

```json
{
  "design": {
    "nodes": {
      "relay.services.dead_letter": {
        "kind": "module", "parent": "relay.services", "layer": "relay.services",
        "change": "add", "signature": "", "intent": "...", "status": "planned"
      },
      "relay.services.delivery.DeliveryService._failed": {
        "kind": "function", "change": "modify", "intent": "...", "status": "planned",
        "impact": { "static_callers": ["..."], "routes_in_tests": ["..."],
                    "covered_by_tests": true, "live": null }
      }
    },
    "edges": {
      "<src>|call|<dst>": {
        "src": "...", "dst": "...", "kind": "call", "change": "add", "status": "planned",
        "check": { "allowed": false, "contract": "Relay layers",
                   "reason": "relay.services sits below relay.adapters",
                   "implied_import": "relay.services.dead_letter -> relay.adapters.sqlite.deliveries" }
      }
    }
  }
}
```

Nodes and edges are keyed by id so each tool call is one small patch. Route ids
contain `/`, which JSON Pointer writes as `~1`.

### Tools

The agent gets the read tools from the tour mock, and these, in place of
`start_tour` and `add_step`:

| Tool | Effect | Refused when |
|---|---|---|
| `propose_node(id, kind, signature, intent)` | Adds a package, module, class, function or route | The id already exists in the graph (use `mark_modified`); it is already proposed; it is not a qualified name under the root package; its parent neither exists nor is proposed; the kind cannot sit under that parent (a class under a package); a route id is not `route:METHOD /path` |
| `mark_modified(id, intent)` | Marks an existing node as changed and attaches its impact | The node is not in the graph |
| `propose_edge(src, dst, kind)` | Adds an import, call or route edge with its contract check | Either end neither exists nor is proposed; the kind does not fit the ends (imports join modules, calls end at a function or class, route edges go from a route to a function); the edge is already in the static graph or already proposed |
| `remove_proposed(key)` | Removes a proposed node or edge | Nothing proposed has that key |

A refused call returns the reason to the model as a tool error and changes
nothing, as `add_step` does today.

**Contract check.** For an import or call, both ends are lifted to their
modules and passed to `graph.check_import`. The result is stored on the edge.
A violating edge is accepted and drawn as a violation, because showing the
person that a design breaks the contract is the point. The agent is told, and
is expected to offer the alternative (call the port in `domain`, not the
adapter).

**Impact.** For a modified node: its static callers, the routes whose test
traces pass through it with counts, whether any test reaches it, and its live
count, errors and p95 if it was measured.

**State from the page is not trusted.** What comes back in `state` is compared
with the server's copy. A removal of a proposed item is applied. Anything else
that differs is ignored and reported to the agent.

### The page

A copy of the Atlas map with the design drawn over the existing graph:

- added nodes as dashed cards and rows, in the lane their layer puts them in
- modified nodes with a marker, and the impact in the reader pane
- proposed edges in their own style, and in the violation style when the
  check failed
- a log of the agent's tool calls, including the refused ones
- the ask box from the tour mock

## Phases

### Phase 0: prototype in `mocks/` (about a day)

`mocks/designer_server.py` and `mocks/designer.html`, with tests in the style
of `mocks/test_tour_server.py` (hand-built graph, scripted model, no API
calls). Tests first: the refusal rules in the tool table above are the first
test file.

It answers one question: **given the dead-letter-queue request on `relay`,
does a model restricted to these tools produce a design the owner would accept
as a spec, and how many of its calls are refused on the way?**

Left out on purpose: writing designs to `graph.db`, drag editing, interrupts,
alternatives, the walk-through of a route that does not exist yet, the
comparison with built code.

Done when:

- the dead-letter request produces a design on the map from a real model run
- the tests cover every refusal rule and the contract check
- a call from a proposed service function to an adapter shows as a violation
  and a call to the port does not
- a follow-up ("put requeue in the replay service instead") changes the
  existing design
- `mocks/README.md` records what the runs showed, including the number of
  refused calls and what the owner made of the design

### Phase 1: the design as a layer in the dataset

Store designs so they outlive a browser session and can be compared with code.
This changes `src/observer`, so it needs the owner's go-ahead.

- New tables, not rows in the existing ones: `plans(id, status, base_commit,
  parent_plan)`, `plan_nodes(plan_id, id, kind, parent, layer, change,
  signature, intent)`, `plan_edges(plan_id, src, dst, kind, change, seq)`.
- `graph.plan_diff(plan_id)`, modelled on `call_diff`, classifying each planned
  item as missing, built (present in the static pass), confirmed (seen in test
  traces), and each new static edge that is not in the plan as unplanned. It
  reuses the `implements` folding so a planned call to a port matches a runtime
  call to the adapter.
- Hand-off: export the plan as JSON, a task list in dependency order, and a
  generated test that fails until every planned node and edge is in the static
  pass.

### Phase 2: building against the plan

- The map shows each planned item's status as it moves from planned to built
  to confirmed while a coding agent works.
- Scope alarm: static edges that appear during implementation and are not in
  the plan are flagged.
- Interrupts at design forks ("new port in `domain`, or call the adapter?").
  One fork per run, because an interrupt ends the run.
- Limited direct editing: delete a proposed item, move a proposed function to
  another module. Each edit is sent as an explicit action and re-checked by
  the server before the agent revises.
- Walk-through of a new route, which needs the order (`seq`) the agent states
  for planned calls.

## Constraints found in the code

Verified by reading the source on 2026-11-29:

- **Planned nodes cannot go in `nodes`.** `observer static` deletes every row
  of `nodes` on each run (`static_pass.py:326`) and the table has no source
  column.
- **`source='planned'` rows in `edges` would break three readers.**
  `export_graph` (`graph.py:128`) and `dependencies` (`graph.py:277`) index a
  dict by source and would raise `KeyError`. `rollup` (`graph.py:212`) counts
  any source that is not static or synthetic as live.
- **Callers through ports are invisible to a plain caller query.**
  `SimulatedTransport.send` has no static caller, because the service calls
  `ports.Transport.send`. An impact query has to follow `implements` edges.
- **No query lists the routes that pass through a node.** The rows are in
  `node_stats`; nothing in `graph.py` reads them per node. Phase 0 can query
  them in the mock. If kept, the query belongs in `graph.py`.
- **Call order is not recorded** (finding 1 in `mocks/README.md`). Planned
  edges can carry an order because the agent states one; existing calls on a
  modified route can only be ordered by call-site line.
- **Labels stop at modules** (finding 2). The agent has to read source to
  understand existing functions, as it did in the tour runs, and proposed
  functions will show intent text next to existing functions that show none.
- **The unplanned check needs a baseline.** The dataset keeps no history per
  commit, so a plan has to store the static edge set it was approved against.

## Evidence so far, and its limits

- **From the tour mock (run in this repository, real model):** the transport,
  the checked-tool pattern, streaming into the page, follow-ups through shared
  state, and replay from an event log all work. Three tour runs took 26 to 27
  seconds each.
- **From the investigation's spike (scripted agent, no model call):** the
  refusal rules in the tool table, the contract check on a proposed call, the
  impact query, and the handling of state returned by the page all behaved as
  described on a copy of `graph.db`. The spike also ran an interrupt and
  resume through the official AG-UI JavaScript client. The spike's files were
  in a temporary directory and are not in the repository; this document
  carries what they established.
- **Not tested by anyone:** whether a real model produces a design good enough
  to be a spec; how many calls it takes and what they cost; whether the Atlas
  layout stays readable with proposed nodes added (the README already notes
  crowding at module depth).

## Risks

- Design quality is the whole product and is the untested part. Phase 0 exists
  to find out before anything else is built.
- Treating a proposed call as an implied import is a simplification. Calls on
  injected objects have no import behind them (finding 3 in
  `mocks/README.md`), so the check can flag a call that would be legal through
  a port. The agent's instructions and the edge text need to say which it is.
- AG-UI 1.0 dates from September 2026. The Python package gives event classes
  and an encoder and nothing else, which has been enough.
- The second mock would share about 150 lines with `tour_server.py` (the model
  seam, the event mapping, the page's client). Copying is acceptable for a
  sketch; extracting a shared module is the better choice if Phase 0 succeeds.

## Prior art

No tool was found that expresses a plan as a change to a machine-extracted
code graph and then checks the built code against that same graph. Parts of it
exist:

- Plan steps with model-written diagrams before coding (Cursor and Lovable
  plan modes, Kiro's `design.md`). The diagrams are not tied to the real graph.
- Checks of code against a plan in text (GitHub spec-kit, Traycer).
- Checks of code against a hand-written architecture model (ArchUnit,
  reflexion models).
- Maps of existing code from static analysis (CodeBoarding, Structurizr's
  component finder, Windsurf Codemaps). CodeBoarding compares a pull request
  with an earlier built state, not with a declared plan.

This survey was done from documentation, not by running the tools.

## Decisions for the owner

1. **Go or no-go on Phase 0.** It adds a second paid-API mock to `mocks/` and
   changes nothing in `src/`.
2. **Which job this serves.** The design assumes "steering and reviewing
   agent-written changes". That is one of the four jobs the README lists as
   undecided.
3. **Agent backend.** Hand-rolled loop as in `tour_server.py` (recommended for
   the prototype: it exists and is tested), or Pydantic AI's AG-UI adapter,
   which the investigation found also fits (a tool can return a server-built
   state delta, and approval-gated tools map to interrupts).
4. **Whether Phase 1 may change the schema.** New tables and a new query in
   `src/observer`. Until then designs live only in the page and in kept event
   logs.
5. **Fidelity.** This document stops at function signature plus one line of
   intent. Going further is writing code; stopping at modules loses the
   contract check on calls.

## Where to start

Read `CLAUDE.md`, then `mocks/README.md` section "Ask Atlas for a tour", then
`mocks/tour_server.py` and its tests. Phase 0 is that file with different
tools: keep `Model`, `ClaudeModel` and the loop in `run_agent`, replace
`_tour_ops` and `Atlas.view_for` with the four design tools, and replace the
tour rendering in the page with the design overlay. Ask the owner for
decisions 1 to 3 before starting.
