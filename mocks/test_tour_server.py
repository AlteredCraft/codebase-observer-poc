"""Tests for mocks/tour_server.py, run against a hand-built graph and a scripted model.

    uv run --group mocks pytest mocks
"""

import copy
import json

import jsonpatch
import pytest
from ag_ui.core import RunAgentInput
from fastapi.testclient import TestClient
from tour_server import (
    Atlas, ModelError, TextDelta, ToolArgsDelta, ToolEnd, ToolError, ToolStart, TurnEnd,
    create_app, run_agent,
)

from observer import db

ROUTE = "POST /orders"
HANDLER = "app.api.routes.create"
PLACE = "app.core.orders.Orders.place"


@pytest.fixture
def db_path(tmp_path):
    path = tmp_path / "graph.db"
    conn = db.connect(path)
    nodes = [
        ("app", "package", None, None),
        ("app.api", "package", "app", "app.api"),
        ("app.api.routes", "module", "app.api", "app.api"),
        (HANDLER, "function", "app.api.routes", "app.api"),
        ("app.core", "package", "app", "app.core"),
        ("app.core.orders", "module", "app.core", "app.core"),
        ("app.core.orders.Orders", "class", "app.core.orders", "app.core"),
        (PLACE, "function", "app.core.orders.Orders", "app.core"),
        ("app.core.orders.unused", "function", "app.core.orders", "app.core"),
        ("routes", "group", None, None),
        (f"route:{ROUTE}", "route", "routes", None),
    ]
    conn.executemany(
        "INSERT INTO nodes (id, kind, name, parent, layer) VALUES (?, ?, ?, ?, ?)",
        [(node_id, kind, node_id.rpartition(".")[2].removeprefix("route:"), parent, layer)
         for node_id, kind, parent, layer in nodes],
    )
    edges = [
        ("app.api.routes", "app.core.orders", "import", "static", "", 1, 0, 3),
        (f"route:{ROUTE}", HANDLER, "route", "static", "", 1, 0, None),
        (HANDLER, PLACE, "call", "static", "", 1, 0, 12),
    ]
    for route in (ROUTE, "*"):
        edges.append((f"route:{ROUTE}", HANDLER, "route", "synthetic", route, 5, 0, None))
        edges.append((HANDLER, PLACE, "call", "synthetic", route, 5, 2, None))
    conn.executemany(
        "INSERT INTO edges (src, dst, kind, source, route, count, errors, line)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        edges,
    )
    conn.executemany(
        "INSERT INTO contract_layers VALUES ('App layers', ?, ?)", [(0, "app.api"), (1, "app.core")]
    )
    db.record_producer(conn, "static", "abc123")
    db.record_producer(conn, "synthetic", "abc123", "requests=5")
    conn.commit()
    conn.close()
    return path


class ScriptedModel:
    name = "scripted"

    def __init__(self, *turns):
        self.turns = list(turns)
        self.requests = []

    def turn(self, system, tools, messages):
        self.requests.append(copy.deepcopy(messages))
        yield from self.turns.pop(0)


def call(call_id, name, **arguments):
    return [ToolStart(call_id, name), ToolArgsDelta(call_id, json.dumps(arguments)),
            ToolEnd(call_id, name, arguments)]


def turn(*chunks, stop="tool_use"):
    flat = [chunk for group in chunks for chunk in (group if isinstance(group, list) else [group])]
    content = [{"type": "tool_use", "id": c.id, "name": c.name, "input": c.input}
               for c in flat if isinstance(c, ToolEnd)]
    return [*flat, TurnEnd(content, stop)]


def done(text="Done."):
    return turn(TextDelta(text), stop="end_turn")


def run_input(question="Show me orders", run_id="r1", state=None):
    return RunAgentInput.model_validate({
        "threadId": "t1", "runId": run_id, "state": state or {},
        "messages": [{"id": "m1", "role": "user", "content": question}],
        "tools": [], "context": [], "forwardedProps": {},
    })


def wire(event):
    return json.loads(event.model_dump_json(by_alias=True, exclude_none=True))


def run(model, db_path, **kwargs):
    return [wire(event) for event in run_agent(model, db_path, run_input(**kwargs))]


def final_state(events):
    state = None
    for event in events:
        if event["type"] == "STATE_SNAPSHOT":
            state = event["snapshot"]
        elif event["type"] == "STATE_DELTA":
            state = jsonpatch.apply_patch(state, event["delta"])
    return state


def tool_results(model, request_index=1):
    return {block["tool_use_id"]: block for block in model.requests[request_index][-1]["content"]}


NODE_STEP = {"text": "place stores the order.", "lens": "tests", "show": "node", "node_id": PLACE}


def test_tour_steps_arrive_as_state_deltas(db_path):
    model = ScriptedModel(
        turn(call("c1", "describe", node_id=PLACE),
             call("c2", "start_tour", title="Placing an order", blurb="one request"),
             call("c3", "add_step", **NODE_STEP)),
        done("One stop."),
    )
    events = run(model, db_path)
    types = [event["type"] for event in events]
    assert types[:2] == ["RUN_STARTED", "STATE_SNAPSHOT"] and types[-1] == "RUN_FINISHED"
    assert types.count("STATE_DELTA") == 2
    assert [e["delta"] for e in events if e["type"] == "TEXT_MESSAGE_CONTENT"] == ["One stop."]

    tour = final_state(events)["tour"]
    assert (tour["id"], tour["title"], tour["blurb"]) == ("r1", "Placing an order", "one request")
    assert tour["steps"] == [{
        "text": "place stores the order.",
        "view": {"lens": "tests", "expanded": ["app.core.orders"],
                 "focus": {"type": "node", "id": PLACE}, "route": None, "step": None},
    }]
    described = next(e for e in events if e["type"] == "TOOL_CALL_RESULT" and e["toolCallId"] == "c1")
    assert json.loads(described["content"])["kind"] == "function"


def test_step_on_a_node_that_does_not_exist_is_refused_and_the_model_is_told(db_path):
    missing = {**NODE_STEP, "node_id": "app.core.orders.Orders.cancel"}
    model = ScriptedModel(
        turn(call("c1", "start_tour", title="T", blurb="b"), call("c2", "add_step", **missing)),
        done(),
    )
    events = run(model, db_path)
    assert final_state(events)["tour"]["steps"] == []
    refused = tool_results(model)["c2"]
    assert refused["is_error"] and "app.core.orders.Orders.cancel" in refused["content"]
    assert not tool_results(model)["c1"].get("is_error")


def test_edge_step_needs_an_edge_in_the_graph(db_path):
    atlas = Atlas.load(db_path)
    edge = {"text": "x", "lens": "structure", "show": "edge"}
    with pytest.raises(ToolError, match="app.core.orders"):
        atlas.view_for({**edge, "edge_src": "app.core.orders", "edge_dst": "app.api.routes"})
    rolled_up = atlas.view_for({**edge, "edge_src": "app.api", "edge_dst": "app.core"})
    assert rolled_up["focus"] == {"type": "edge", "src": "app.api", "dst": "app.core"}
    assert rolled_up["expanded"] == []
    leaf = atlas.view_for({**edge, "edge_src": HANDLER, "edge_dst": PLACE})
    assert leaf["expanded"] == ["app.api.routes", "app.core.orders"]


def test_request_step_must_be_on_the_route_path(db_path):
    atlas = Atlas.load(db_path)
    request = {"text": "x", "lens": "tests", "show": "request", "route": ROUTE}
    assert atlas.view_for(request) == {
        "lens": "tests", "expanded": [], "focus": None, "route": ROUTE, "step": None}
    assert atlas.view_for({**request, "step_id": PLACE})["step"] == PLACE
    with pytest.raises(ToolError, match="not on the path"):
        atlas.view_for({**request, "step_id": "app.core.orders.unused"})
    with pytest.raises(ToolError, match=r"POST /orders"):
        atlas.view_for({**request, "route": "GET /orders"})


def test_route_node_is_shown_as_a_request_not_a_node(db_path):
    with pytest.raises(ToolError, match="request"):
        Atlas.load(db_path).view_for({**NODE_STEP, "node_id": f"route:{ROUTE}"})


def test_expand_takes_modules_only(db_path):
    atlas = Atlas.load(db_path)
    with pytest.raises(ToolError, match="module"):
        atlas.view_for({**NODE_STEP, "expand": ["app.core"]})
    view = atlas.view_for({**NODE_STEP, "expand": ["app.api.routes"]})
    assert view["expanded"] == ["app.api.routes", "app.core.orders"]


def test_add_step_before_start_tour_is_an_error(db_path):
    model = ScriptedModel(turn(call("c1", "add_step", **NODE_STEP)), done())
    events = run(model, db_path)
    assert final_state(events)["tour"] is None
    assert "start_tour" in tool_results(model)["c1"]["content"]


def test_tool_input_that_fails_its_schema_is_not_run(db_path):
    model = ScriptedModel(turn(call("c1", "describe", node=5)), done())
    events = run(model, db_path)
    assert events[-1]["type"] == "RUN_FINISHED"
    assert tool_results(model)["c1"]["is_error"]


def test_request_path_tool_lists_calls_in_order_and_marks_steppable_ones(db_path):
    model = ScriptedModel(turn(call("c1", "request_path", route=ROUTE)), done())
    events = run(model, db_path)
    result = next(e for e in events if e["type"] == "TOOL_CALL_RESULT")
    steps = json.loads(result["content"])
    assert [(s["id"], s["can_step"]) for s in steps] == [(HANDLER, True), (PLACE, True)]
    assert (steps[1]["count"], steps[1]["errors"], steps[1]["line"]) == (5, 2, 12)


def test_the_view_on_screen_reaches_the_model(db_path):
    model = ScriptedModel(done())
    view = {"lens": "live", "expanded": [], "focus": {"type": "node", "id": "app.core.orders"},
            "route": None, "step": None}
    events = run(model, db_path, question="What is this?", state={"view": view})
    assert events[1]["snapshot"] == {"view": view, "tour": None}
    last = model.requests[0][-1]
    assert last["role"] == "user"
    text = " ".join(block["text"] for block in last["content"])
    assert "What is this?" in text and '"id": "app.core.orders"' in text


def test_last_tool_of_a_truncated_turn_is_not_run(db_path):
    model = ScriptedModel(
        turn(call("c1", "start_tour", title="T", blurb="b"), call("c2", "add_step", **NODE_STEP),
             stop="max_tokens"),
    )
    events = run(model, db_path)
    assert events[-1]["type"] == "RUN_ERROR"
    assert final_state(events)["tour"]["steps"] == []


def test_model_failure_ends_the_run_with_an_error_event(db_path):
    class Broken:
        name = "broken"

        def turn(self, system, tools, messages):
            raise ModelError("not signed in")
            yield

    events = run(Broken(), db_path)
    assert events[-1] == {"type": "RUN_ERROR", "message": "not signed in"}
    assert "RUN_FINISHED" not in [event["type"] for event in events]


def post_run(client, run_id="r1", question="Show me orders"):
    body = run_input(question, run_id).model_dump(mode="json", by_alias=True)
    response = client.post("/agent", json=body, headers={"accept": "text/event-stream"})
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    return [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")]


def test_endpoint_streams_ag_ui_events_as_server_sent_events(db_path, tmp_path):
    model = ScriptedModel(turn(call("c1", "start_tour", title="T", blurb="b")), done())
    client = TestClient(create_app(model, db_path, tmp_path / "tour_runs.js"))
    events = post_run(client)
    assert events[0] == {"type": "RUN_STARTED", "threadId": "t1", "runId": "r1"}
    assert {"type": "TOOL_CALL_START", "toolCallId": "c1", "toolCallName": "start_tour"} in events
    assert events[-1]["type"] == "RUN_FINISHED"


def test_a_finished_run_can_be_kept_and_is_written_as_a_script_the_page_loads(db_path, tmp_path):
    runs_file = tmp_path / "tour_runs.js"
    steps = turn(call("c1", "start_tour", title="T", blurb="b"), call("c2", "add_step", **NODE_STEP))
    model = ScriptedModel(steps, done(), copy.deepcopy(steps), done())
    client = TestClient(create_app(model, db_path, runs_file))
    assert client.post("/tours", json={"runId": "r1"}).status_code == 404

    first = post_run(client, "r1", "First question")
    post_run(client, "r2", "Second question")
    assert client.post("/tours", json={"runId": "r1"}).json() == {"saved": 1}
    assert client.post("/tours", json={"runId": "r2"}).json() == {"saved": 2}
    assert client.post("/tours", json={"runId": "r2"}).json() == {"saved": 2}

    prefix, suffix = "window.OBSERVER_TOUR_RUNS = ", ";\n"
    script = runs_file.read_text()
    assert script.startswith(prefix) and script.endswith(suffix)
    saved = json.loads(script[len(prefix):-len(suffix)])
    assert [(r["runId"], r["question"], r["commit"]) for r in saved] == [
        ("r1", "First question", "abc123"), ("r2", "Second question", "abc123")]
    assert saved[0]["graph"].startswith("static@") and " synthetic@" in saved[0]["graph"]
    assert saved[0]["events"] == first
    assert final_state(saved[0]["events"])["tour"]["steps"][0]["text"] == NODE_STEP["text"]


def test_the_page_gets_its_data_from_the_graph_the_agent_reads(db_path, tmp_path):
    client = TestClient(create_app(ScriptedModel(), db_path, tmp_path / "tour_runs.js"))
    assert client.get("/atlas.html").status_code == 200
    script = client.get("/data.js").text
    data = json.loads(script.removeprefix("window.OBSERVER_DATA = ").rstrip().removesuffix(";"))
    assert PLACE in {node["id"] for node in data["nodes"]}
    assert data["routes"] == [ROUTE] and [step["id"] for step in data["paths"][ROUTE]] == [HANDLER, PLACE]
