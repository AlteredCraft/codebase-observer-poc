"""Tests for mocks/plotter_server.py, run against a hand-built graph and a scripted model.

    uv run --group mocks pytest mocks
"""

import json

import pytest
from fastapi.testclient import TestClient
from plotter_server import PLOTTER, check_fragment, create_app
from test_tour_server import (
    HANDLER, PLACE, ROUTE, ScriptedModel, call, done, final_state, run_input, tool_results, turn, wire,
)
from test_tour_server import db_path as bare_db_path  # noqa: F401  (fixture)
from tour_server import Atlas, ToolError, run_agent

from observer import db

UNUSED = "app.core.orders.unused"
SOURCE = "\n".join(f"line {number}" for number in range(1, 31)) + "\n"


@pytest.fixture
def db_path(bare_db_path, tmp_path):  # noqa: F811
    """The tour tests' graph, plus what a sheet binds to: a source file, per-node numbers from
    the test traces, and live numbers for the handler only."""
    source = tmp_path / "orders.py"
    source.write_text(SOURCE)
    conn = db.connect(bare_db_path)
    conn.execute("UPDATE nodes SET path = ? WHERE id LIKE 'app.core.orders%'", (str(source),))
    conn.execute("UPDATE nodes SET line_start = 10, line_end = 14 WHERE id = ?", (PLACE,))
    stats = []
    for route in (ROUTE, "*"):
        stats += [(HANDLER, "synthetic", route, 5, 0, None), (PLACE, "synthetic", route, 5, 2, None),
                  (HANDLER, "live", route, 40, 1, 12.5)]
        conn.execute("INSERT INTO edges (src, dst, kind, source, route, count, errors, p95_ms)"
                     " VALUES (?, ?, 'route', 'live', ?, 40, 1, 12.5)", (f"route:{ROUTE}", HANDLER, route))
    conn.executemany("INSERT INTO node_stats VALUES (?, ?, ?, ?, ?, ?)", stats)
    db.record_producer(conn, "live", "abc123", "traces=40")
    conn.commit()
    conn.close()
    return bare_db_path


@pytest.fixture
def atlas(db_path):
    return Atlas.load(db_path)


def run(model, db_path, **kwargs):
    return [wire(event) for event in run_agent(model, db_path, run_input(**kwargs), PLOTTER)]


def refused(atlas, html):
    with pytest.raises(ToolError) as error:
        check_fragment(atlas, html)
    return str(error.value)


PARAGRAPH = f'<p>The handler calls <o-ref id="{PLACE}"></o-ref>.</p>'


def test_a_sheet_is_drawn_block_by_block_as_state_deltas(db_path):
    model = ScriptedModel(
        turn(call("c1", "describe", node_id=PLACE),
             call("c2", "start_sheet", title="Placing an order", lede="One request, two functions."),
             call("c3", "draw", html=PARAGRAPH, width="half"),
             call("c4", "draw", html=f'<o-path route="{ROUTE}"></o-path>', width="full", id="walk")),
        done("Two pieces."),
    )
    events = run(model, db_path)
    types = [event["type"] for event in events]
    assert types[:2] == ["RUN_STARTED", "STATE_SNAPSHOT"] and types[-1] == "RUN_FINISHED"
    assert types.count("STATE_DELTA") == 3

    sheet = final_state(events)["sheet"]
    assert (sheet["id"], sheet["title"], sheet["lede"]) == ("r1", "Placing an order", "One request, two functions.")
    assert [(block["id"], block["width"]) for block in sheet["blocks"]] == [("b1", "half"), ("walk", "full")]
    assert sheet["blocks"][0]["html"] == PARAGRAPH
    placed = json.loads(tool_results(model)["c3"]["content"])
    assert placed == {"ok": True, "id": "b1", "bound": 1}


def test_a_piece_that_names_something_the_graph_lacks_is_refused_whole(db_path):
    html = f'{PARAGRAPH}<p>Then <o-ref id="app.core.orders.Orders.cancel"></o-ref>.</p>'
    model = ScriptedModel(
        turn(call("c1", "start_sheet", title="T", lede="l"), call("c2", "draw", html=html, width="full")),
        done(),
    )
    events = run(model, db_path)
    assert final_state(events)["sheet"]["blocks"] == []
    result = tool_results(model)["c2"]
    assert result["is_error"] and "app.core.orders.Orders.cancel" in result["content"]


def test_describe_returns_source_with_the_file_line_numbers(db_path):
    model = ScriptedModel(turn(call("c1", "describe", node_id=PLACE, include_source=True)), done())
    run(model, db_path)
    source = json.loads(tool_results(model)["c1"]["content"])["source"]
    assert source.splitlines()[0] == "10  line 10" and source.splitlines()[-1] == "14  line 14"


def test_leaf_elements_are_closed_whatever_the_model_wrote(atlas):
    checked = check_fragment(atlas, f'<p><o-ref id="{PLACE}"/> runs, then <o-ref id="{ROUTE}">the route</o-ref></p>')
    assert checked.html == (f'<p><o-ref id="{PLACE}"></o-ref> runs, then '
                            f'<o-ref id="route:{ROUTE}"></o-ref></p>')
    assert checked.bound == 2


def test_markup_outside_the_vocabulary_is_refused_and_stray_attributes_dropped(atlas):
    assert "<script>" in refused(atlas, "<p>hi</p><script>alert(1)</script>")
    assert "<iframe>" in refused(atlas, '<iframe src="https://example.com"></iframe>')
    checked = check_fragment(atlas, '<p onclick="x()" style="color:red" class="lede">a &amp; b &lt;c&gt;</p>')
    assert checked.html == '<p class="lede">a &amp; b &lt;c&gt;</p>'
    assert checked.dropped == ["onclick on <p>", "style on <p>"]


def test_a_bound_number_must_exist_in_the_layer_it_names(atlas):
    ok = check_fragment(atlas, f'<p><o-num of="{PLACE}" pen="tests" field="raised" route="{ROUTE}"></o-num> and '
                               f'<o-num of="{HANDLER}" pen="live" field="p95"></o-num> and '
                               f'<o-num from="{HANDLER}" to="{PLACE}" pen="tests"></o-num> and '
                               f'<o-num of="route:{ROUTE}" pen="live"></o-num></p>')
    assert ok.bound == 4
    assert "not measured" in refused(atlas, f'<o-num of="{PLACE}" pen="live"></o-num>')
    assert "live" in refused(atlas, f'<o-num of="{PLACE}" pen="tests" field="p95"></o-num>')
    assert "GET /orders" in refused(atlas, f'<o-num of="{PLACE}" pen="tests" route="GET /orders"></o-num>')
    assert "pen" in refused(atlas, f'<o-num of="{PLACE}" pen="prod"></o-num>')
    assert UNUSED in refused(atlas, f'<o-num from="{HANDLER}" to="{UNUSED}" pen="tests"></o-num>')


def test_a_request_drawing_takes_stops_and_notes_on_that_route_only(atlas):
    drawn = check_fragment(atlas, f'<o-path route="{ROUTE}" stops="{HANDLER}, {PLACE}">'
                                  f'<o-note at="{PLACE}">Raises when stock is <em>short</em>.</o-note></o-path>')
    assert drawn.html == (f'<o-path route="{ROUTE}" stops="{HANDLER},{PLACE}">'
                          f'<o-note at="{PLACE}">Raises when stock is <em>short</em>.</o-note></o-path>')
    assert "GET /orders" in refused(atlas, '<o-path route="GET /orders"></o-path>')
    assert UNUSED in refused(atlas, f'<o-path route="{ROUTE}" stops="{UNUSED}"></o-path>')
    assert "not one of the stops" in refused(
        atlas, f'<o-path route="{ROUTE}" stops="{HANDLER}"><o-note at="{PLACE}">x</o-note></o-path>')
    assert "<o-note>" in refused(atlas, '<p><o-note at="x">loose</o-note></p>')


def test_a_wire_on_the_layer_stack_needs_something_in_the_graph_behind_it(atlas):
    stack = ('<o-stack mark="app.core.orders"><o-wire from="app.api" to="app.core"></o-wire>'
             '<o-note at="app.core.orders">Where orders are stored.</o-note></o-stack>')
    assert check_fragment(atlas, stack).bound == 3
    assert "nothing in the graph runs from" in refused(
        atlas, '<o-stack><o-wire from="app.core.orders" to="app.api.routes"></o-wire></o-stack>')
    assert "contain one another" in refused(
        atlas, '<o-stack><o-wire from="app.core" to="app.core.orders"></o-wire></o-stack>')


def test_a_source_excerpt_stays_inside_the_file_and_marks_inside_the_excerpt(atlas):
    whole = check_fragment(atlas, f'<o-source of="{PLACE}"></o-source>')
    assert whole.html == f'<o-source of="{PLACE}" lines="10-14"></o-source>'
    part = check_fragment(atlas, f'<o-source of="{PLACE}" lines="8-12" mark="10">'
                                 '<o-note at="12">The write.</o-note></o-source>')
    assert 'lines="8-12" mark="10"' in part.html
    assert "30 lines" in refused(atlas, f'<o-source of="{PLACE}" lines="28-40"></o-source>')
    assert "outside" in refused(atlas, f'<o-source of="{PLACE}" lines="8-12" mark="20"></o-source>')
    assert "no source" in refused(atlas, f'<o-source of="{HANDLER}"></o-source>')


def test_the_other_figures_check_their_subjects(atlas):
    assert check_fragment(atlas, f'<o-fan of="{PLACE}" pen="tests"></o-fan>').bound == 1
    assert "no callers or callees" in refused(atlas, f'<o-fan of="{UNUSED}"></o-fan>')
    assert check_fragment(atlas, '<o-ledger of="never_ran"></o-ledger>').bound == 1
    assert "of must be one of" in refused(atlas, '<o-ledger of="bugs"></o-ledger>')
    assert check_fragment(atlas, '<o-bars of="routes" pen="live" field="p95"></o-bars>').bound == 1
    assert "not measured" in refused(atlas, f'<o-bars of="{HANDLER},{PLACE}" pen="live"></o-bars>')
    assert check_fragment(atlas, '<p><o-count of="routes"></o-count></p>').bound == 1
    steps = check_fragment(atlas, f'<o-steps><o-beat on="{HANDLER}">In.</o-beat>'
                                  f'<o-beat on="{PLACE},{ROUTE}">Down.</o-beat></o-steps>')
    assert steps.bound == 3 and f'on="{PLACE},route:{ROUTE}"' in steps.html
    assert "q" in refused(atlas, "<o-ask>What next?</o-ask>")
    assert check_fragment(atlas, '<o-ask q="What calls place?">Who calls this</o-ask>').bound == 0


def test_a_sketch_keeps_drawing_elements_and_loses_anything_that_loads_or_runs(atlas):
    sketch = ('<svg viewBox="0 0 100 40" onload="x()"><defs><marker id="a" markerWidth="6" markerHeight="6">'
              '<path d="M0 0L6 3L0 6"></path></marker></defs>'
              '<line x1="0" y1="20" x2="90" y2="20" marker-end="url(#a)" stroke="url(https://x.test/a)"></line>'
              '<text x="4" y="12">signed body</text></svg>')
    checked = check_fragment(atlas, sketch)
    assert 'marker-end="url(#a)"' in checked.html and "<text" in checked.html
    assert "onload" not in checked.html and "x.test" not in checked.html
    assert "<image>" in refused(atlas, '<svg viewBox="0 0 1 1"><image href="https://x.test/a.png"></image></svg>')
    assert "<p>" in refused(atlas, '<svg viewBox="0 0 1 1"><p>not svg</p></svg>')


def test_drawing_needs_a_sheet(db_path):
    model = ScriptedModel(turn(call("c1", "draw", html=PARAGRAPH, width="full")), done())
    events = run(model, db_path)
    assert final_state(events)["sheet"] is None
    assert "start_sheet" in tool_results(model)["c1"]["content"]


def test_a_follow_up_revises_the_sheet_on_screen(db_path):
    sheet = {"id": "r0", "title": "Orders", "lede": "l", "revisions": [], "blocks": [
        {"id": "b1", "width": "half", "html": PARAGRAPH},
        {"id": "b2", "width": "half", "html": "<p>Second.</p>"},
        {"id": "bad", "width": "half", "html": '<p><o-ref id="app.gone"></o-ref></p><script>x</script>'},
    ]}
    model = ScriptedModel(
        turn(call("c1", "draw", id="b1", html="<p>Rewritten.</p>", width="full"),
             call("c2", "erase", id="b2"),
             call("c3", "draw", html="<p>Added.</p>", width="half"),
             call("c4", "erase", id="nope")),
        done(),
    )
    events = run(model, db_path, run_id="r1", state={"sheet": sheet, "focus": PLACE})
    opened = events[1]["snapshot"]
    assert [block["id"] for block in opened["sheet"]["blocks"]] == ["b1", "b2"]
    assert opened["focus"] == PLACE

    revised = final_state(events)["sheet"]
    assert revised["id"] == "r0" and revised["revisions"] == ["r1"]
    assert [(b["id"], b["width"], b["html"]) for b in revised["blocks"]] == [
        ("b1", "full", "<p>Rewritten.</p>"), ("b2", "half", "<p>Added.</p>")]
    assert tool_results(model)["c4"]["is_error"]
    asked = " ".join(block["text"] for block in model.requests[0][-1]["content"])
    assert "<plotter_state>" in asked and '"focus": "app.core.orders.Orders.place"' in asked


def test_a_revision_can_retitle_the_sheet(db_path):
    sheet = {"id": "r0", "title": "Orders", "lede": "One route.", "revisions": [], "blocks": []}
    model = ScriptedModel(turn(call("c1", "retitle", title="Orders and refunds", lede="Two routes.")), done())
    revised = final_state(run(model, db_path, run_id="r1", state={"sheet": sheet}))["sheet"]
    assert (revised["id"], revised["title"], revised["lede"], revised["revisions"]) == (
        "r0", "Orders and refunds", "Two routes.", ["r1"])


def test_a_new_sheet_replaces_the_one_on_screen_and_unknown_focus_is_dropped(db_path):
    old = {"id": "r0", "title": "Old", "lede": "", "revisions": [], "blocks": []}
    model = ScriptedModel(turn(call("c1", "start_sheet", title="New", lede="l")), done())
    events = run(model, db_path, run_id="r1", state={"sheet": old, "focus": "app.gone"})
    assert events[1]["snapshot"]["focus"] is None
    assert final_state(events)["sheet"] == {"id": "r1", "title": "New", "lede": "l", "revisions": [], "blocks": []}


def test_a_sheet_has_a_size_limit(db_path):
    draws = [call(f"c{n}", "draw", html=f"<p>{n}</p>", width="narrow") for n in range(1, 20)]
    model = ScriptedModel(turn(call("c0", "start_sheet", title="T", lede="l"), *draws), done())
    events = run(model, db_path)
    assert len(final_state(events)["sheet"]["blocks"]) == 16
    assert "at most 16" in tool_results(model)["c17"]["content"]


def test_endpoint_keeps_a_sheet_as_a_script_the_page_loads(db_path, tmp_path):
    runs_file = tmp_path / "plotter_runs.js"
    model = ScriptedModel(
        turn(call("c1", "start_sheet", title="T", lede="l"), call("c2", "draw", html=PARAGRAPH, width="full")),
        done(),
    )
    client = TestClient(create_app(model, db_path, runs_file))
    body = run_input("Show me orders", "r1").model_dump(mode="json", by_alias=True)
    response = client.post("/agent", json=body, headers={"accept": "text/event-stream"})
    events = [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")]
    assert events[-1]["type"] == "RUN_FINISHED"

    assert client.post("/sheets", json={"runId": "r1"}).json() == {"saved": 1}
    prefix = "window.OBSERVER_PLOTTER_RUNS = "
    script = runs_file.read_text()
    assert script.startswith(prefix)
    saved = json.loads(script[len(prefix):].rstrip().removesuffix(";"))
    assert saved[0]["question"] == "Show me orders" and saved[0]["events"] == events
    assert final_state(saved[0]["events"])["sheet"]["blocks"][0]["html"] == PARAGRAPH

    assert client.get("/plotter.html").status_code == 200
    assert f'"{PLACE}"' in client.get("/data.js").text
