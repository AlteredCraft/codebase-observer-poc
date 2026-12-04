"""Serves the mocks with one AG-UI endpoint behind Atlas: ask a question, get a tour.

    uv run --group mocks python mocks/tour_server.py     # then open http://127.0.0.1:8766/atlas.html

POST /agent takes an AG-UI RunAgentInput and streams AG-UI events. The agent is
Claude with two kinds of tools: lookups over graph.db (the queries the MCP
server exposes, through `observer.graph`) and two tools that write a tour into
the run's shared state. Each tour step is a full view of the map plus one
paragraph, sent as a STATE_DELTA (JSON Patch), so the page shows the tour while
it is being written. A step is checked against the graph before it is sent: the
model cannot put a node, edge or request step on screen that the dataset does
not have.

POST /tours appends a finished run's event log to tour_runs.js, which
atlas.html loads, so a kept tour replays with no server and no model.

GET /data.js is built from the same graph.db the agent reads, in place of the
snapshot file, so the page and the agent cannot disagree about the graph.

Like export_data.py, this reads `observer` and nothing in `observer` reads it.
"""

import argparse
import json
import sys
import uuid
from collections.abc import Callable, Iterator
from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Protocol

import anthropic
import export_data
import jsonpatch
import jsonschema
import uvicorn
from ag_ui.core import (
    BaseEvent, RunAgentInput, RunErrorEvent, RunFinishedEvent, RunStartedEvent, StateDeltaEvent,
    StateSnapshotEvent, TextMessageContentEvent, TextMessageEndEvent, TextMessageStartEvent,
    ToolCallArgsEvent, ToolCallEndEvent, ToolCallResultEvent, ToolCallStartEvent,
)
from ag_ui.encoder import EventEncoder
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import Response, StreamingResponse
from fastapi.staticfiles import StaticFiles

from observer import db, graph

HERE = Path(__file__).parent
REPO = HERE.parent
RUNS_FILE = HERE / "tour_runs.js"
RUNS_PREFIX = "window.OBSERVER_TOUR_RUNS = "
MODEL = "claude-opus-5-5"
MAX_TURNS = 12
MAX_STEPS = 16
MAX_STEP_CHARS = 480
RUNS_IN_MEMORY = 20

MISREADINGS = """Parts of this dataset that are easy to misread:
- In test traces, "errors" counts calls that raised an exception. The generated tests send many \
requests that are meant to be rejected (404, 422), so write "raised", not "failed", and do not \
present the number as a defect rate.
- Live data covers route handlers and the functions instrumented by hand. A function with no live \
numbers was not measured, which is different from not being called.
- Services call Protocol ports, and at runtime the call lands in the adapter that implements the \
port. The dataset joins the two (`via_port`): a port in the source and an adapter in the trace \
are one call.
- A function no test ran is either code nothing calls, or startup code the tests do not start. \
These are different findings.
- The order of calls in request_path is derived from call-site line numbers. It is the order in \
the source, not a recorded order.
- Counts come in two scopes. request_path and live_path count one route. describe and \
dependencies count all routes together. The reader pane shows one-route numbers on a request \
step and all-route numbers on a node or edge step, so quote the scope the step shows."""

SYSTEM = """You are the guide inside Observer Atlas, an interactive map of one Python codebase. \
A developer who did not write the code asks you a question, and you answer by building a short \
guided tour on the map. Each step of the tour puts one thing on screen and says what the reader \
is looking at and why it matters. The developer steps through at their own pace.

## The map

Atlas draws the package as lanes, one per architectural layer, with the most dependent layer on \
top. Modules are cards inside the lanes, and a card expands into its classes and functions. HTTP \
routes sit in a row above the lanes. A reader pane beside the map shows the source code and the \
numbers of whatever is in focus, so step text should add what the pane cannot: the role this \
piece plays, what to notice, and how it connects to the previous step.

There are three lenses:
- structure: imports and calls read from the source, and the layer contract. An import that \
breaks the contract is drawn pointing up.
- tests: the static call graph compared with the calls recorded while the test suite ran. Each \
call is confirmed (in both), static only (in the source, never ran) or runtime only (ran, but the \
source has no direct call, which means dynamic dispatch).
- live: counts, error rates and p95 latency from spans of live traffic.

A step shows one of four things, chosen with the `show` argument of add_step:
- overview: the whole map in one lens.
- node: a package, module, class or function.
- edge: everything that runs from one node to another, at any level (package to package, module \
to module, function to function).
- request: one HTTP route as a walk through the code. With step_id, one call on that walk is \
highlighted together with its call site.

## The data

Everything comes from one dataset. Node ids are fully qualified Python names and routes are \
written "METHOD /path". Use the lookup tools to find out what is true before you write, and take \
every id, count and line number from a tool result. Before a step says what a function does, \
read its source with describe. add_step checks ids against the graph and returns an error for \
anything the graph does not have, so correct the step and send it again.

""" + MISREADINGS + """

## Writing the tour

Call start_tour once, then add_step for each stop in the order the reader should see them. Steps \
appear on the developer's screen as you add them. Choose the stops that answer the question: a \
tour is usually 5 to 10 steps, and each step's text is under 60 words, written plainly for \
someone new to this code. Start where a newcomer can get their bearings and end on the point of \
the answer.

The developer's current view, and the tour they are in if there is one, come with each message \
inside <atlas_state>, so "this" or "here" means what is in focus there.

After the last step, reply in under 50 words saying what the tour covers and anything that was \
asked for but the data could not show. The reply is shown as plain text in a narrow side \
panel, so write it without markdown or lists. If the question cannot be answered from this \
codebase's graph, say so and do not build a tour."""


def _tool(name: str, description: str, properties: dict[str, Any], required: list[str]) -> dict[str, Any]:
    return {
        "name": name, "description": description, "eager_input_streaming": True,
        "input_schema": {"type": "object", "properties": properties, "required": required,
                         "additionalProperties": False},
    }


_NODE = {"node_id": {"type": "string", "description": "Fully qualified name of a node."}}
_ROUTE = {"route": {"type": "string", "description": 'A route such as "POST /todos/{todo_id}/complete".'}}

TOOLS = [
    _tool("overview", "Top-level packages with their summaries, the layer order (top first), the "
          "edges between packages, the HTTP routes, and which producers have written to the "
          "dataset. Start here.", {}, []),
    _tool("search", "Find nodes whose qualified name, title or summary contains the text.",
          {"query": {"type": "string"}}, ["query"]),
    _tool("describe", "One node: kind, layer, file and lines, summary, children, and runtime "
          "statistics over all routes. Set include_source to read its code.",
          {**_NODE, "include_source": {"type": "boolean"}}, ["node_id"]),
    _tool("dependencies", "What a node (with everything inside it) uses and what uses it, grouped "
          "by the module on the other side, with static, test-trace and live counts and any layer "
          "violation.", _NODE, ["node_id"]),
    _tool("request_path", "The calls one HTTP route made in the test traces, as a depth-first call "
          "tree in source order. Each entry has the callee id, its caller, depth, count and errors "
          "for this route, the call-site line, and can_step: whether add_step can highlight it "
          "with show=\"request\".", _ROUTE, ["route"]),
    _tool("live_path", "Live spans for one route: edges between instrumented functions with "
          "count, errors and p95 in milliseconds.", _ROUTE, ["route"]),
    _tool("graph_diff", "Call edges by how the static graph compares with the test traces: "
          "static_only (in the source, never ran), runtime_only (ran, no direct call in the "
          "source) or confirmed.",
          {"status": {"type": "string", "enum": ["static_only", "runtime_only", "confirmed"]}},
          ["status"]),
    _tool("layer_violations", "Imports that break the layer contract, with the importing line.",
          {}, []),
    _tool("never_ran", "Functions no test request executed. no_static_caller is true when "
          "nothing in the source calls the function either.", {}, []),
    _tool("start_tour", "Begin the tour for this question. Call once, before the first add_step.",
          {"title": {"type": "string", "description": "Two to five words."},
           "blurb": {"type": "string", "description": "A few words on what the tour covers."}},
          ["title", "blurb"]),
    _tool("add_step", "Append one step to the tour: what the map shows, and the text beside it. "
          "Functions and classes are made visible by expanding their module, which this does for "
          "the node or edge in focus.",
          {"text": {"type": "string",
                    "description": f"What the reader is looking at and why it matters. At most {MAX_STEP_CHARS} characters."},
           "lens": {"type": "string", "enum": ["structure", "tests", "live"]},
           "show": {"type": "string", "enum": ["overview", "node", "edge", "request"]},
           "node_id": {"type": "string", "description": "For show=node."},
           "edge_src": {"type": "string", "description": "For show=edge: the importing or calling node."},
           "edge_dst": {"type": "string", "description": "For show=edge: the imported or called node."},
           "route": {"type": "string", "description": "For show=request."},
           "step_id": {"type": "string",
                       "description": "For show=request: a function on the route's path to highlight. "
                                      "Omit to show the whole route."},
           "expand": {"type": "array", "items": {"type": "string"},
                      "description": "Further module ids to open so their functions are listed."}},
          ["text", "lens", "show"]),
]


class ToolError(Exception):
    """A tool call the graph does not support. The message goes back to the model."""


class ModelError(Exception):
    """The model could not produce a turn. The message is shown to the person asking."""


@dataclass(frozen=True)
class TextDelta:
    text: str


@dataclass(frozen=True)
class ToolStart:
    id: str
    name: str


@dataclass(frozen=True)
class ToolArgsDelta:
    id: str
    fragment: str


@dataclass(frozen=True)
class ToolEnd:
    id: str
    name: str
    input: Any


@dataclass(frozen=True)
class TurnEnd:
    content: list[Any]
    stop_reason: str | None


Chunk = TextDelta | ToolStart | ToolArgsDelta | ToolEnd | TurnEnd


class Model(Protocol):
    name: str

    def turn(self, system: str, tools: list[dict[str, Any]], messages: list[dict[str, Any]]) -> Iterator[Chunk]: ...


class ClaudeModel:
    name = MODEL

    def __init__(self, client: anthropic.Anthropic | None = None) -> None:
        self._client = client

    def turn(self, system: str, tools: list[dict[str, Any]], messages: list[dict[str, Any]]) -> Iterator[Chunk]:
        try:
            self._client = self._client or anthropic.Anthropic()
            with self._client.beta.messages.stream(
                model=MODEL,
                max_tokens=32000,
                system=system,
                tools=tools,
                messages=messages,
                output_config={"effort": "medium"},
                cache_control={"type": "ephemeral"},
                betas=["server-side-fallback-2026-07-01"],
                fallbacks="default",
            ) as stream:
                open_call = ""
                for event in stream:
                    if event.type == "text":
                        yield TextDelta(event.text)
                    elif event.type == "input_json":
                        yield ToolArgsDelta(open_call, event.partial_json)
                    elif event.type == "content_block_start" and event.content_block.type == "tool_use":
                        open_call = event.content_block.id
                        yield ToolStart(open_call, event.content_block.name)
                    elif event.type == "content_block_stop" and event.content_block.type == "tool_use":
                        block = event.content_block
                        yield ToolEnd(block.id, block.name, block.input)
                message = stream.get_final_message()
        except anthropic.AuthenticationError as error:
            raise ModelError("The Claude API rejected the credentials. Run `ant auth login` or set "
                             "ANTHROPIC_API_KEY, then ask again.") from error
        except anthropic.RateLimitError as error:
            raise ModelError("The Claude API is rate limiting this account. Wait a minute and ask again.") from error
        except anthropic.APIStatusError as error:
            raise ModelError(f"Claude API error {error.status_code}: {error.message}") from error
        except anthropic.APIConnectionError as error:
            raise ModelError("Could not reach the Claude API.") from error
        except anthropic.AnthropicError as error:
            raise ModelError(f"Claude client error: {error}") from error
        except ValueError as error:
            # With eager input streaming the SDK raises this for tool input it cannot parse.
            raise ModelError("The model sent tool input that could not be parsed. Ask again.") from error
        yield TurnEnd(list(message.content), message.stop_reason)


def _inside(outer: str, node_id: str) -> bool:
    return (node_id == outer or node_id.startswith(outer + ".")
            or (outer == "routes" and node_id.startswith("route:")))


class Atlas:
    """The graph as the tools see it: one export loaded up front for checking
    steps, and a connection per lookup because the endpoint's stream can move
    between worker threads."""

    def __init__(self, db_path: Path, data: dict[str, Any]) -> None:
        self.db_path = db_path
        self.data = data
        self.nodes = {node["id"]: node for node in data["nodes"]}
        self.paths = export_data.route_paths(data)
        self.steppable: dict[str, set[str]] = {}
        for route, steps in self.paths.items():
            under_handler, ids = False, set()
            for step in steps:
                if step["depth"] == 0:
                    under_handler = step["kind"] == "route"
                if under_handler and not step["repeat"]:
                    ids.add(step["id"])
            self.steppable[route] = ids

    @classmethod
    def load(cls, db_path: Path) -> "Atlas":
        with closing(db.connect(db_path)) as conn:
            return cls(db_path, graph.export_graph(conn))

    @property
    def commit(self) -> str | None:
        return next((producer["commit_sha"] for producer in self.data["producers"]), None)

    @property
    def stamp(self) -> str:
        """Identifies the dataset a tour was written against. The page compares it
        with its own data to mark a kept tour whose numbers may have moved."""
        return " ".join(sorted(f"{p['source']}@{p['produced_at']}" for p in self.data["producers"]))

    def _require(self, node_id: str | None, argument: str) -> dict[str, Any]:
        if not node_id:
            raise ToolError(f"{argument} is required here")
        if node_id not in self.nodes:
            raise ToolError(f"no node {node_id!r}; use search to find the id")
        return self.nodes[node_id]

    def _module_of(self, node_id: str) -> str | None:
        node = self.nodes.get(node_id)
        while node and node["kind"] in ("function", "class"):
            node = self.nodes.get(node["parent"])
        return node["id"] if node and node["kind"] == "module" else None

    def view_for(self, step: dict[str, Any]) -> dict[str, Any]:
        """The full view of the map one step asks for, or ToolError if the
        graph has no such thing to show."""
        expanded = set()
        for module in step.get("expand") or []:
            if self._require(module, "expand")["kind"] != "module":
                raise ToolError(f"expand takes module ids; {module!r} is a {self.nodes[module]['kind']}")
            expanded.add(module)
        view: dict[str, Any] = {"lens": step["lens"], "focus": None, "route": None, "step": None}
        show = step["show"]
        if show == "node":
            node = self._require(step.get("node_id"), "node_id")
            if node["kind"] == "route":
                raise ToolError('a route is shown with show="request" and route, not as a node')
            view["focus"] = {"type": "node", "id": node["id"]}
            expanded.add(self._module_of(node["id"]) if node["kind"] in ("function", "class") else None)
        elif show == "edge":
            src = self._require(step.get("edge_src"), "edge_src")["id"]
            dst = self._require(step.get("edge_dst"), "edge_dst")["id"]
            if _inside(src, dst) or _inside(dst, src):
                raise ToolError(f"{src} and {dst} contain one another; an edge needs two separate nodes")
            if not any(_inside(src, e["src"]) and _inside(dst, e["dst"]) for e in self.data["edges"]):
                raise ToolError(f"nothing in the graph runs from {src} to {dst}; "
                                "dependencies shows what each of them uses")
            view["focus"] = {"type": "edge", "src": src, "dst": dst}
            for end in (src, dst):
                expanded.add(self._module_of(end) if self.nodes[end]["kind"] in ("function", "class") else None)
        elif show == "request":
            route, step_id = step.get("route"), step.get("step_id")
            if route not in self.paths:
                raise ToolError(f"no route {route!r}; the routes are: {', '.join(self.paths)}")
            if step_id and step_id not in self.steppable[route]:
                raise ToolError(f"{step_id} is not on the path of {route}; "
                                "request_path lists the steps with can_step true")
            view["route"], view["step"] = route, step_id or None
        view["expanded"] = sorted(expanded - {None})
        return view

    def lookup(self, name: str, args: dict[str, Any]) -> Any:
        with closing(db.connect(self.db_path)) as conn:
            if name == "overview":
                root = next((n["id"] for n in self.nodes.values()
                             if n["parent"] is None and n["kind"] == "package"), None)
                return {
                    "packages": [{key: n[key] for key in ("id", "kind", "layer", "title", "summary")}
                                 for n in self.nodes.values() if n["parent"] == root],
                    "layers_top_first": self.data["layers"],
                    "edges": graph.rollup(conn, "package"),
                    "producers": self.data["producers"],
                    "routes": self.data["routes"],
                }
            if name == "search":
                return [{**row, "path": export_data.relative(row["path"])}
                        for row in graph.search(conn, args["query"])]
            if name == "describe":
                self._require(args["node_id"], "node_id")
                result = graph.describe(conn, args["node_id"])
                result["path"] = export_data.relative(result["path"])
                if args.get("include_source"):
                    result["source"] = graph.node_source(conn, args["node_id"])
                return result
            if name == "dependencies":
                self._require(args["node_id"], "node_id")
                return graph.dependencies(conn, args["node_id"])
            if name in ("request_path", "live_path") and args["route"] not in self.paths:
                raise ToolError(f"no route {args['route']!r}; the routes are: {', '.join(self.paths)}")
            if name == "request_path":
                return [{**step, "can_step": step["id"] in self.steppable[args["route"]] and not step["repeat"]}
                        for step in self.paths[args["route"]]]
            if name == "live_path":
                return graph.request_path(conn, args["route"], db.LIVE)
            if name == "graph_diff":
                return [edge for edge in graph.call_diff(conn) if edge["status"] == args["status"]]
            if name == "layer_violations":
                return graph.violations(conn)
            if name == "never_ran":
                return export_data.findings(self.data)["never_ran"]
        raise ToolError(f"no tool named {name!r}")


def _tour_ops(atlas: Atlas, state: dict[str, Any], run_id: str, name: str, args: dict[str, Any]) -> tuple[Any, list[dict[str, Any]]]:
    """What a tour-writing tool returns to the model and the JSON Patch it makes to the shared state."""
    if name == "start_tour":
        tour = {"id": run_id, "title": args["title"], "blurb": args["blurb"], "steps": []}
        return {"ok": True}, [{"op": "add", "path": "/tour", "value": tour}]
    tour = state.get("tour")
    if not tour or tour.get("id") != run_id:
        raise ToolError("call start_tour before add_step")
    if len(tour["steps"]) >= MAX_STEPS:
        raise ToolError(f"a tour holds at most {MAX_STEPS} steps; finish with your reply")
    if len(args["text"]) > MAX_STEP_CHARS:
        raise ToolError(f"text is {len(args['text'])} characters; the limit is {MAX_STEP_CHARS}")
    step = {"text": args["text"], "view": atlas.view_for(args)}
    return ({"ok": True, "step": len(tour["steps"]) + 1, "view": step["view"]},
            [{"op": "add", "path": "/tour/steps/-", "value": step}])


@dataclass(frozen=True)
class Writer:
    """One agent on the loop in run_agent: its instructions, its tools, and how a call to one of
    its writing tools becomes a JSON Patch on the run's shared state. The tour agent below is
    one; plotter_server.py defines another."""
    system: str
    tools: list[dict[str, Any]]
    writing: frozenset[str]
    ops: Callable[[Atlas, dict[str, Any], str, str, dict[str, Any]], tuple[Any, list[dict[str, Any]]]]
    opening: Callable[[Atlas, dict[str, Any]], dict[str, Any]]
    state_tag: str = "atlas_state"
    lookup: Callable[[Atlas, str, dict[str, Any]], Any] = Atlas.lookup


TOUR = Writer(
    system=SYSTEM, tools=TOOLS, writing=frozenset({"start_tour", "add_step"}), ops=_tour_ops,
    opening=lambda atlas, given: {"view": given.get("view"), "tour": given.get("tour")},
)


def _model_messages(run_input: RunAgentInput, state: dict[str, Any], tag: str) -> list[dict[str, Any]]:
    history = [{"role": m.role, "content": m.content} for m in run_input.messages
               if m.role in ("user", "assistant") and isinstance(m.content, str) and m.content.strip()]
    while history and history[0]["role"] != "user":
        history.pop(0)
    if not history or history[-1]["role"] != "user":
        raise ModelError("The run has no question to answer.")
    history[-1] = {"role": "user", "content": [
        {"type": "text", "text": history[-1]["content"]},
        {"type": "text", "text": f"<{tag}>\n{json.dumps(state)}\n</{tag}>"},
    ]}
    return history


STOPPED = {
    "max_tokens": "The model ran out of output before finishing. Ask again, perhaps for a narrower tour.",
    "refusal": "The model declined this request.",
}


def run_agent(model: Model, db_path: Path, run_input: RunAgentInput, writer: Writer = TOUR) -> Iterator[BaseEvent]:
    """One AG-UI run: the model's tool loop, reported as AG-UI events."""
    run_id = run_input.run_id
    given = run_input.state if isinstance(run_input.state, dict) else {}
    yield RunStartedEvent(thread_id=run_input.thread_id, run_id=run_id)
    atlas = Atlas.load(db_path)
    state = writer.opening(atlas, given)
    yield StateSnapshotEvent(snapshot=state)

    if not atlas.nodes:
        yield RunErrorEvent(message="graph.db has no nodes. Build it with `uv run observer static` "
                                    "and `uv run observer trace -- tests/todo`.")
        return

    results: list[dict[str, Any]] = []
    tools_by_name = {tool["name"]: tool for tool in writer.tools}

    def run_tool(call: ToolEnd) -> Iterator[BaseEvent]:
        nonlocal state
        ops: list[dict[str, Any]] = []
        failed = False
        try:
            if call.name not in tools_by_name:
                raise ToolError(f"no tool named {call.name!r}")
            jsonschema.validate(call.input, tools_by_name[call.name]["input_schema"])
            if call.name in writer.writing:
                result, ops = writer.ops(atlas, state, run_id, call.name, call.input)
            else:
                result = writer.lookup(atlas, call.name, call.input)
            content = json.dumps(result, default=str)
        except jsonschema.ValidationError as error:
            content, failed = json.dumps({"INVALID_INPUT": error.message, "received": call.input}), True
        except ToolError as error:
            content, failed = str(error), True
        if ops:
            state = jsonpatch.apply_patch(state, ops)
            yield StateDeltaEvent(delta=ops)
        yield ToolCallResultEvent(message_id=uuid.uuid4().hex, tool_call_id=call.id, content=content)
        results.append({"type": "tool_result", "tool_use_id": call.id, "content": content,
                        **({"is_error": True} if failed else {})})

    try:
        messages = _model_messages(run_input, state, writer.state_tag)
        for _ in range(MAX_TURNS):
            results.clear()
            # A tool runs once the model has moved past its call. The last call of a turn waits
            # for the stop reason, because a turn cut off at max_tokens can end in a call whose
            # input parses but is incomplete.
            waiting: ToolEnd | None = None
            text_id: str | None = None
            end: TurnEnd | None = None
            for chunk in model.turn(writer.system, writer.tools, messages):
                if isinstance(chunk, TurnEnd):
                    end = chunk
                    break
                if waiting:
                    yield from run_tool(waiting)
                    waiting = None
                if isinstance(chunk, TextDelta):
                    if not chunk.text:
                        continue
                    if text_id is None:
                        text_id = uuid.uuid4().hex
                        yield TextMessageStartEvent(message_id=text_id, role="assistant")
                    yield TextMessageContentEvent(message_id=text_id, delta=chunk.text)
                    continue
                if text_id:
                    yield TextMessageEndEvent(message_id=text_id)
                    text_id = None
                if isinstance(chunk, ToolStart):
                    yield ToolCallStartEvent(tool_call_id=chunk.id, tool_call_name=chunk.name)
                elif isinstance(chunk, ToolArgsDelta):
                    if chunk.fragment:
                        yield ToolCallArgsEvent(tool_call_id=chunk.id, delta=chunk.fragment)
                else:
                    yield ToolCallEndEvent(tool_call_id=chunk.id)
                    waiting = chunk
            if text_id:
                yield TextMessageEndEvent(message_id=text_id)
            if end is None:
                raise ModelError("The model's reply ended early. Ask again.")
            if end.stop_reason == "end_turn":
                yield RunFinishedEvent(thread_id=run_input.thread_id, run_id=run_id)
                return
            if end.stop_reason != "tool_use":
                raise ModelError(STOPPED.get(end.stop_reason or "", f"The model stopped: {end.stop_reason}."))
            if waiting:
                yield from run_tool(waiting)
            messages.append({"role": "assistant", "content": end.content})
            messages.append({"role": "user", "content": list(results)})
        raise ModelError(f"Stopped after {MAX_TURNS} model turns without a finished answer.")
    except ModelError as error:
        yield RunErrorEvent(message=str(error))


def read_runs(runs_file: Path, prefix: str = RUNS_PREFIX) -> list[dict[str, Any]]:
    if not runs_file.exists():
        return []
    return json.loads(runs_file.read_text().removeprefix(prefix).rstrip().removesuffix(";"))


def write_runs(runs_file: Path, runs: list[dict[str, Any]], prefix: str = RUNS_PREFIX) -> None:
    lines = ",\n".join(json.dumps(run, separators=(",", ":")) for run in runs)
    runs_file.write_text(f"{prefix}[\n{lines}\n];\n")


def create_app(model: Model | None = None, db_path: Path = REPO / "graph.db", runs_file: Path = RUNS_FILE,
               writer: Writer = TOUR, keep_path: str = "/tours", runs_prefix: str = RUNS_PREFIX) -> FastAPI:
    app = FastAPI(title="Observer mock agent")
    model = model or ClaudeModel()
    finished: dict[str, dict[str, Any]] = {}

    @app.post("/agent")
    def agent(run_input: RunAgentInput, request: Request) -> StreamingResponse:
        encoder = EventEncoder(accept=request.headers.get("accept") or "")

        def stream() -> Iterator[str]:
            events = []
            for event in run_agent(model, db_path, run_input, writer):
                frame = encoder.encode(event)
                events.append(json.loads(frame.removeprefix("data: ")))
                yield frame
            question = next((m.content for m in reversed(run_input.messages)
                             if m.role == "user" and isinstance(m.content, str)), "")
            finished[run_input.run_id] = {"runId": run_input.run_id, "question": question,
                                          "model": model.name, "events": events}
            while len(finished) > RUNS_IN_MEMORY:
                finished.pop(next(iter(finished)))

        return StreamingResponse(stream(), media_type=encoder.get_content_type())

    @app.post(keep_path)
    def keep(body: dict[str, str]) -> dict[str, int]:
        run = finished.get(body.get("runId", ""))
        if run is None:
            raise HTTPException(404, "no finished run with that id on this server")
        atlas = Atlas.load(db_path)
        record = {**run, "commit": atlas.commit, "graph": atlas.stamp,
                  "savedAt": datetime.now(UTC).isoformat(timespec="seconds")}
        runs = [saved for saved in read_runs(runs_file, runs_prefix) if saved["runId"] != record["runId"]]
        write_runs(runs_file, [*runs, record], runs_prefix)
        return {"saved": len(runs) + 1}

    @app.get("/model")
    def which() -> dict[str, str]:
        return {"model": model.name}

    @app.get("/data.js")
    def data() -> Response:
        with closing(db.connect(db_path)) as conn:
            script = export_data.as_script(export_data.bundle(conn))
        return Response(script, media_type="text/javascript", headers={"cache-control": "no-store"})

    app.mount("/", StaticFiles(directory=HERE, html=True))
    return app


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--port", type=int, default=8766)
    parser.add_argument("--db", type=Path, default=REPO / "graph.db")
    args = parser.parse_args()
    if not args.db.exists():
        sys.exit(f"{args.db} does not exist. Build it with `uv run observer static` and "
                 "`uv run observer trace -- tests/todo`.")
    print(f"Atlas with the tour agent: http://127.0.0.1:{args.port}/atlas.html")
    uvicorn.run(create_app(db_path=args.db), host="127.0.0.1", port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
