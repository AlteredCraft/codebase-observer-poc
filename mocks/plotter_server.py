"""Serves the Plotter mock: ask a question, and an agent composes a sheet that answers it.

    uv run --group mocks python mocks/plotter_server.py     # then open http://127.0.0.1:8767/plotter.html

Where the Atlas tour agent (tour_server.py) steers one fixed map, this agent writes the view
itself. A sheet is a list of blocks, and each block is an HTML fragment the model wrote. The
fragment mixes two things: plain markup in the model's own words, and `o-` elements that name
something in the graph (a node, a number, a route's call path, a source excerpt, a layer stack).
The page draws every `o-` element from graph.db, so a count on a sheet is looked up, never typed.

`check_fragment` is the gate. Before a block reaches the page it is parsed, every tag is held to
the vocabulary, and every binding is tested against the graph. A block that fails is refused
whole and the reasons go back to the model as a tool error.

The loop, the model seam, the lookups and the kept-run file format are tour_server's.
"""

import argparse
import html
import re
import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

import tour_server
import uvicorn
from fastapi import FastAPI
from tour_server import MISREADINGS, REPO, TOUR, Atlas, Model, ToolError, Writer, _inside, _tool

HERE = Path(__file__).parent
RUNS_FILE = HERE / "plotter_runs.js"
RUNS_PREFIX = "window.OBSERVER_PLOTTER_RUNS = "
MAX_BLOCKS = 16
MAX_HTML = 6000
MAX_EXCERPT_LINES = 60
WIDTHS = ("full", "wide", "half", "narrow")
PENS = {"tests": "synthetic", "live": "live"}
FIELDS = {"calls": "calls", "raised": "errors", "p95": "p95_ms"}
LEDGERS = ("violations", "runtime_only", "static_only", "never_ran")
COUNTS = ("routes", "modules", "classes", "functions", "violations", "runtime_only", "static_only",
          "confirmed", "never_ran", "uncalled", "startup")

SYSTEM = """You are the draftsman inside Observer Plotter. A developer who did not write this \
Python codebase asks a question, and you answer by composing a sheet: a page of drawings and \
short notes made for that one question. There is no fixed view. What the sheet contains and how \
it is laid out is your decision, and a good sheet looks different for a different question.

## Ink and pencil

A sheet has two kinds of mark, and the reader can tell them apart.

Ink is anything bound to the graph. You write an `o-` element that names a node, a route or a \
number, and the page draws it from the dataset. You never type what ink shows. Every `o-` element \
is checked before it is placed, and one bad id refuses the whole piece, so take ids, routes and \
line numbers from tool results.

Pencil is your own words: headings, sentences, notes on a figure, a sketch. Pencil is not \
checked, and the sheet shows it as yours. Keep it short and let the ink carry the facts. Do not \
type a count, a rate or a latency in pencil: bind it with o-num or o-count. A typed number is \
marked on the sheet as unchecked. When you mean a function, class, module or route, write an \
o-ref, not its name.

## Ink you can place inside a sentence

- `<o-ref id="todo.x.y.Z.method"></o-ref>` names a node. For a route write `id="POST /path"`. \
The reader can click it to ask about it, and pointing at it highlights the same node in every \
figure on the sheet.
- `<o-num of="NODE" pen="tests|live" field="calls|raised|p95"></o-num>` is one number of a \
function or a route. `pen` says which layer of the dataset: tests (calls recorded while the test \
suite ran) or live (spans of live traffic). `field` defaults to calls; p95 exists only in live and is drawn \
with its unit ("254 ms"), so do not write "ms" after it. Add `route="POST /path"` to count one route; without it the number covers \
all routes.
- `<o-num from="A" to="B" pen="tests|live" field="calls|raised|p95"></o-num>` counts calls from \
A into B. A and B can be functions, classes, modules or packages.
- `<o-count of="..."></o-count>` is a size of the dataset: routes, modules, classes, functions, \
violations, runtime_only, static_only, confirmed, never_ran, uncalled (never ran and nothing in \
the source calls it), startup (never ran, but the source calls it).

## Figures

A figure is a block-level element. Put it directly in a piece, not inside a `<p>` or another \
figure. Each figure prints its own caption saying what it shows and which layer of the data it \
comes from, so do not put a heading over it that says the same. Figures that take notes take `<o-note at="...">` children: a short pencil note, drawn in \
the margin with a line to the thing it is about. Prefer a note on the figure to a separate \
paragraph about the figure.

- `<o-path route="POST /path" stops="id,id,...">` draws one request as a sequence: a column per \
layer, a row per call in source order, an arrow from the caller's layer to the callee's, with \
the count from the test traces and how many raised. A call through a Protocol port shows the \
port. The reader steps through the rows, and each row opens its call-site line and the callee's \
source. `stops` picks the functions to draw, by id from request_path. Choose the 5 to 12 that \
carry the answer; the page says how many calls it left out. Without `stops`, every call down to \
`depth` levels under the handler is drawn (default 2). Notes: `at` is a stop id.
- `<o-stack show="id,id" mark="id,id">` draws the layer contract as a stack, top layer first, \
with modules as plates in their layer. An import that breaks the contract is always drawn. \
`show` limits the plates to the listed modules or packages. `mark` highlights nodes. Each \
`<o-wire from="A" to="B"></o-wire>` child draws what runs from A to B, in the style the data \
gives it (import, call seen in tests, contract violation). Notes: `at` is a node id.
- `<o-source of="NODE" lines="46-58" mark="48,54">` is an excerpt of the node's file with line \
numbers. `lines` defaults to the node's own range and may be any range in that file, at most \
60 lines. `mark` highlights lines. Code needs room: give it a half piece or wider. Notes: `at` is a line number in the excerpt.
- `<o-fan of="NODE" pen="static|tests|live"></o-fan>` puts one node in the middle with what \
calls it on the left and what it calls on the right, grouped by module, counted in that pen \
(static counts call sites in the source). With tests it also lists the routes whose requests \
pass through. Use it for "who depends on this" and "what would a change touch".
- `<o-ledger of="violations|runtime_only|static_only|never_ran"></o-ledger>` lists a kind of \
finding in full: both ends and the line. never_ran is drawn as two groups, code nothing calls \
and startup code the tests do not start.
- `<o-bars of="routes" pen="tests|live" field="calls|raised|p95"></o-bars>` compares all routes \
on one field. `of="id,id,id"` compares those nodes instead, and `route` limits the count to one \
route.
- `<o-steps><o-beat on="id,id">A sentence or two.</o-beat>...</o-steps>` is a short sequence the \
reader steps through. While a beat is showing, its `on` ids are highlighted in every figure on \
the sheet. Use it to walk the reader across the figures in order.

## Pencil

Plain HTML: h3, h4, p, ul, ol, li, strong, em, code, br, small, span, div, table, thead, tbody, \
tr, th, td, blockquote, details, summary, hr. No style attributes, scripts or images. \
`class="cols"` on a div sets its children side by side.

`<o-ask q="The full question to ask">short label</o-ask>` is a follow-up the reader can click. \
It starts a new sheet. End the sheet with a piece holding two or three of these, each a question \
this sheet raises and does not answer.

For an idea the graph cannot draw (a protocol, the shape of a formula, a before and after), you \
may sketch with inline `<svg viewBox="...">`: line work only, `stroke="currentColor"`, \
`fill="none"`, text at font-size 11 to 13, no colours. The sheet labels it as your sketch.

## Composing

The sheet is a grid 12 columns wide. Each draw call places one piece with a width: full (12), \
wide (8), half (6) or narrow (4). Pieces fill rows left to right in the order you draw them, so \
a wide figure followed by a narrow column of notes sits side by side. The reader sees each piece \
appear as you place it.

- Call start_sheet once, with a title of two to six words and a lede of one sentence, at most \
25 words, that states the answer.
- Lead with the figure that answers the question. A walk through a request wants o-path. A \
question about architecture wants o-stack. "Is this safe to change" wants o-fan. "Where is the \
time going" wants o-bars. A claim about what code does wants the o-source lines that show it.
- A sheet is usually 4 to 8 pieces. One figure per piece. Choose figures that show different \
things; do not draw the same fact twice.
- Pencil text is at most three sentences per paragraph, written plainly for someone new to this \
code. Before you say what a function does, read it with describe and include_source.
- Do your lookups first, several in one turn where they do not depend on each other, then draw.

## The data

Everything comes from one dataset. Node ids are fully qualified Python names and routes are \
written "METHOD /path". describe with include_source returns the code with its file line \
numbers, which are the numbers o-source takes.

""" + MISREADINGS + """ There is no reader pane here: each o-num carries its own scope in \
its route attribute.

## The sheet on screen

Each message comes with <plotter_state>: the sheet the developer is looking at, if any, with its \
pieces and their ids, and `focus`, the node they clicked before asking. "This" and "here" mean \
the focus, or failing that the sheet.

If they ask you to change the sheet in front of them (add something, drop something, compare \
with another route, go deeper on one piece), revise it and do not call start_sheet: draw with \
an existing piece id replaces that piece, erase removes one, draw without an id adds one, and \
retitle changes the title and lede if the sheet now answers something else. Keep the pieces that \
still belong. For any other question, call start_sheet and compose a new sheet.

After the last piece, reply in one or two plain sentences, under 40 words, with no markdown and \
no backticks: what the sheet shows and anything that was asked for but the data could not show. If the question cannot be answered from this \
codebase's graph, say so and draw nothing."""

TOOLS = [
    *(tool for tool in tour_server.TOOLS if tool["name"] not in TOUR.writing),
    _tool("start_sheet", "Begin a new sheet for this question. Call once, before the first draw. "
          "Do not call it when revising the sheet on screen.",
          {"title": {"type": "string", "description": "Two to six words."},
           "lede": {"type": "string", "description": "One sentence, at most 25 words, that states the answer."}},
          ["title", "lede"]),
    _tool("draw", "Place one piece on the sheet: an HTML fragment of pencil markup and o- elements. "
          "It is checked against the graph first and refused whole if any binding fails.",
          {"html": {"type": "string", "description": f"The fragment. At most {MAX_HTML} characters."},
           "width": {"type": "string", "enum": list(WIDTHS),
                     "description": "Columns of the 12-column sheet: full 12, wide 8, half 6, narrow 4."},
           "id": {"type": "string", "pattern": "^[a-z0-9-]{1,24}$",
                  "description": "A name for the piece. Giving the id of a piece already on the "
                                 "sheet replaces that piece."}},
          ["html", "width"]),
    _tool("erase", "Remove one piece from the sheet.", {"id": {"type": "string"}}, ["id"]),
    _tool("retitle", "Change the title and lede of the sheet on screen, when a revision changes what "
          "the sheet answers.",
          {"title": {"type": "string", "description": "Two to six words."},
           "lede": {"type": "string", "description": "One sentence, at most 25 words."}},
          ["title", "lede"]),
]

TEXT_TAGS = frozenset("h3 h4 p ul ol li strong em b i code br small span div table thead tbody tr th td "
                      "blockquote details summary hr sub sup".split())
VOID_TAGS = frozenset({"br", "hr"})
TEXT_ATTRS = {"td": ("colspan", "rowspan"), "th": ("colspan", "rowspan"), "details": ("open",), "ol": ("start",)}
SVG_TAGS = frozenset("svg g path rect circle ellipse line polyline polygon text tspan title defs marker".split())
SVG_ATTRS = frozenset(
    "viewbox width height x y x1 y1 x2 y2 cx cy r rx ry d points transform fill stroke stroke-width "
    "stroke-dasharray stroke-linecap stroke-linejoin opacity fill-opacity stroke-opacity font-size "
    "font-weight font-style text-anchor dominant-baseline dx dy id class marker-start marker-end "
    "markerwidth markerheight refx refy orient".split())
FIGURES = frozenset({"o-path", "o-stack", "o-source", "o-fan", "o-ledger", "o-bars", "o-steps"})
CHILDREN = {"o-note": "a figure that takes notes (o-path, o-stack, o-source)", "o-wire": "o-stack",
            "o-beat": "o-steps"}
_LOCAL_URL = re.compile(r"url\(#[\w-]+\)")
_CLASS = re.compile(r"[a-z0-9-]+")
_LINES = re.compile(r"(\d+)(?:\s*-\s*(\d+))?")


@dataclass
class _Element:
    tag: str
    attrs: dict[str, str]
    children: list["_Element | str"] = field(default_factory=list)


class _Tree(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.root = _Element("", {})
        self.open = [self.root]

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        element = _Element(tag, {name: value or "" for name, value in attrs})
        self.open[-1].children.append(element)
        if tag not in VOID_TAGS:
            self.open.append(element)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.open[-1].children.append(_Element(tag, {name: value or "" for name, value in attrs}))

    def handle_endtag(self, tag: str) -> None:
        for depth in range(len(self.open) - 1, 0, -1):
            if self.open[depth].tag == tag:
                del self.open[depth:]
                return

    def handle_data(self, data: str) -> None:
        self.open[-1].children.append(data)


@dataclass(frozen=True)
class Checked:
    html: str
    bound: int
    dropped: list[str]


def _attrs(pairs: list[tuple[str, str | None]]) -> str:
    return "".join(f' {name}="{html.escape(value, quote=True)}"' for name, value in pairs if value)


def _list(value: str | None) -> list[str]:
    return [item.strip() for item in (value or "").split(",") if item.strip()]


class _Checker:
    """One pass over a parsed fragment: writes the clean markup and collects every reason the
    fragment cannot be placed."""

    def __init__(self, atlas: Atlas) -> None:
        self.atlas = atlas
        self.edges = atlas.data["edges"]
        self.problems: list[str] = []
        self.dropped: list[str] = []
        self.bound = 0

    def wrong(self, message: str) -> str:
        self.problems.append(message)
        return ""

    def node(self, value: str | None, what: str) -> str | None:
        value = (value or "").strip()
        if not value:
            self.wrong(f"{what} is missing")
            return None
        for node_id in (value, f"route:{value}"):
            if node_id in self.atlas.nodes:
                return node_id
        self.wrong(f"{what}: no node {value!r}; use search to find the id")
        return None

    def nodes(self, value: str | None, what: str) -> list[str]:
        return [node_id for item in _list(value) if (node_id := self.node(item, what))]

    def route(self, value: str | None, what: str) -> str | None:
        route = (value or "").strip().removeprefix("route:")
        if route in self.atlas.paths:
            return route
        self.wrong(f"{what}: no route {route!r}; the routes are: {', '.join(self.atlas.paths)}")
        return None

    def choice(self, element: _Element, name: str, options: tuple[str, ...], default: str | None = None) -> str | None:
        value = element.attrs.get(name, "").strip() or default
        if value in options:
            return value
        self.wrong(f"<{element.tag}> {name} must be one of {', '.join(options)}"
                   + (f"; got {value!r}" if value else ""))
        return None

    def cell(self, node_id: str, pen: str, route: str | None) -> dict[str, Any] | None:
        """The numbers one node has in one layer of the dataset, for one route or all of them.
        A route's numbers are on the edge from the route to its handler."""
        if node_id.startswith("route:"):
            own = node_id.removeprefix("route:")
            if route not in (None, own):
                return None
            edge = next((e for e in self.edges if e["src"] == node_id and e["kind"] == "route"), None)
            found = edge[PENS[pen]].get(own) if edge else None
            return found and {"calls": found["count"], "errors": found["errors"], "p95_ms": found["p95_ms"]}
        return self.atlas.nodes[node_id]["stats"].get(PENS[pen], {}).get(route or "*")

    def missing(self, subject: str, pen: str, route: str | None) -> str:
        scope = f" on {route}" if route else ""
        if pen == "live":
            return (f"{subject} was not measured in live traffic{scope}; live numbers exist for "
                    "route handlers and functions instrumented by hand")
        return f"no test request ran {subject}{scope}"

    def number(self, element: _Element) -> tuple[str | None, str | None, str | None] | None:
        """The pen, field and route of a bound number, or None once a problem is recorded."""
        pen = self.choice(element, "pen", tuple(PENS))
        fld = self.choice(element, "field", tuple(FIELDS), "calls")
        route = self.route(element.attrs["route"], f"<{element.tag}> route") if element.attrs.get("route") else None
        if pen is None or fld is None or (element.attrs.get("route") and route is None):
            return None
        if pen == "tests" and fld == "p95":
            self.wrong(f'<{element.tag}> test traces carry no timings; p95 exists only with pen="live"')
            return None
        return pen, fld, route

    def stat(self, node_id: str, pen: str, fld: str, route: str | None) -> bool:
        cell = self.cell(node_id, pen, route)
        if cell is None or cell[FIELDS[fld]] is None:
            self.wrong(self.missing(node_id, pen, route))
            return False
        return True

    def between(self, src: str, dst: str, kinds: tuple[str, ...] | None = None) -> list[dict[str, Any]]:
        return [e for e in self.edges if (kinds is None or e["kind"] in kinds)
                and _inside(src, e["src"]) and _inside(dst, e["dst"])]

    def walk(self, children: list[_Element | str], inside: str | None = None) -> str:
        return "".join(self.one(child, inside) for child in children)

    def one(self, child: _Element | str, inside: str | None) -> str:
        if isinstance(child, str):
            return "" if inside in FIGURES and not child.strip() else html.escape(child, quote=False)
        tag = child.tag
        if tag in CHILDREN:
            return self.wrong(f"<{tag}> belongs inside {CHILDREN[tag]}")
        if tag == "svg":
            return self.sketch(child)
        if tag in TEXT_TAGS:
            kept = [("class", " ".join(_CLASS.findall(child.attrs.get("class", ""))))]
            kept += [(name, child.attrs.get(name)) for name in TEXT_ATTRS.get(tag, ())]
            allowed = {"class", *TEXT_ATTRS.get(tag, ())}
            self.dropped += [f"{name} on <{tag}>" for name in child.attrs if name not in allowed]
            if tag in VOID_TAGS:
                return f"<{tag}>"
            return f"<{tag}{_attrs(kept)}>{self.walk(child.children, inside)}</{tag}>"
        handler: Callable[[_Element], str] | None = getattr(self, tag.replace("-", "_"), None) if tag.startswith("o-") else None
        if handler is None:
            return self.wrong(f"<{tag}> is not part of the sheet vocabulary")
        if tag in FIGURES and inside is not None:
            return self.wrong(f"<{tag}> is a figure and cannot sit inside <{inside}>")
        return handler(child)

    def notes(self, parent: _Element, anchor: Callable[[str], str | None], *more: str) -> str:
        """The children a figure may have: notes, and any other child kinds it names."""
        out = []
        for child in parent.children:
            if isinstance(child, str):
                if child.strip():
                    self.wrong(f"<{parent.tag}> takes only {', '.join(('o-note', *more))} children; "
                               "put text in an o-note")
            elif child.tag == "o-note":
                at = anchor(child.attrs.get("at", ""))
                if at is not None:
                    self.bound += 1
                    out.append(f'<o-note{_attrs([("at", at)])}>{self.walk(child.children, "o-note")}</o-note>')
            elif child.tag in more:
                out.append(getattr(self, "_" + child.tag.replace("-", "_"))(child))
            else:
                self.wrong(f"<{child.tag}> cannot sit inside <{parent.tag}>")
        return "".join(out)

    def o_ref(self, element: _Element) -> str:
        node_id = self.node(element.attrs.get("id"), "<o-ref> id")
        if node_id is None:
            return ""
        self.bound += 1
        return f'<o-ref{_attrs([("id", node_id)])}></o-ref>'

    def o_num(self, element: _Element) -> str:
        number = self.number(element)
        attrs = element.attrs
        if "of" in attrs:
            node_id = self.node(attrs["of"], "<o-num> of")
            if number is None or node_id is None or not self.stat(node_id, number[0], number[1], number[2]):
                return ""
            ends = [("of", node_id)]
        elif "from" in attrs and "to" in attrs:
            src, dst = self.node(attrs["from"], "<o-num> from"), self.node(attrs["to"], "<o-num> to")
            if number is None or src is None or dst is None:
                return ""
            pen, fld, route = number
            edges = self.between(src, dst, ("call", "route", "framework"))
            if not edges:
                return self.wrong(f"<o-num> nothing in the graph runs from {src} to {dst}")
            cells = [e[PENS[pen]][route or "*"] for e in edges if (route or "*") in e[PENS[pen]]]
            if not cells:
                return self.wrong(self.missing(f"the call from {src} to {dst}", pen, route))
            if fld == "p95" and (len(cells) != 1 or cells[0]["p95_ms"] is None):
                return self.wrong(f"<o-num> p95 needs one measured function-to-function call; "
                                  f"{src} to {dst} covers {len(cells)}")
            ends = [("from", src), ("to", dst)]
        else:
            return self.wrong("<o-num> needs of, or from and to")
        self.bound += 1
        return f'<o-num{_attrs([*ends, ("pen", number[0]), ("field", number[1]), ("route", number[2])])}></o-num>'

    def o_count(self, element: _Element) -> str:
        of = self.choice(element, "of", COUNTS)
        if of is None:
            return ""
        self.bound += 1
        return f'<o-count of="{of}"></o-count>'

    def o_ask(self, element: _Element) -> str:
        question = element.attrs.get("q", "").strip()
        if not question or len(question) > 240:
            return self.wrong("<o-ask> needs q, the full question, in at most 240 characters")
        return f'<o-ask{_attrs([("q", question)])}>{self.walk(element.children, "o-ask")}</o-ask>'

    def o_path(self, element: _Element) -> str:
        route = self.route(element.attrs.get("route"), "<o-path> route")
        if route is None:
            return ""
        on_path = {step["id"] for step in self.atlas.paths[route]}
        stops = []
        for stop in _list(element.attrs.get("stops")):
            if stop in on_path:
                stops.append(stop)
            else:
                self.wrong(f"<o-path> {stop} is not on the path of {route}; request_path lists what is")
        depth = element.attrs.get("depth", "").strip()
        if depth and not (depth.isdigit() and int(depth) <= 9):
            self.wrong("<o-path> depth is a number from 0 to 9")

        def anchor(at: str) -> str | None:
            if at in (stops or on_path):
                return at
            self.wrong(f"<o-path> a note at {at!r} is not one of the stops drawn")
            return None

        notes = self.notes(element, anchor)
        self.bound += 1
        return f'<o-path{_attrs([("route", route), ("stops", ",".join(stops)), ("depth", depth)])}>{notes}</o-path>'

    def o_stack(self, element: _Element) -> str:
        show = self.nodes(element.attrs.get("show"), "<o-stack> show")
        for node_id in show:
            if self.atlas.nodes[node_id]["kind"] not in ("package", "module"):
                self.wrong(f"<o-stack> show takes modules and packages; {node_id} is a "
                           f"{self.atlas.nodes[node_id]['kind']}")
        mark = self.nodes(element.attrs.get("mark"), "<o-stack> mark")
        inner = self.notes(element, lambda at: self.node(at, "<o-stack> note at"), "o-wire")
        self.bound += 1
        return f'<o-stack{_attrs([("show", ",".join(show)), ("mark", ",".join(mark))])}>{inner}</o-stack>'

    def _o_wire(self, element: _Element) -> str:
        src = self.node(element.attrs.get("from"), "<o-wire> from")
        dst = self.node(element.attrs.get("to"), "<o-wire> to")
        if src is None or dst is None:
            return ""
        if _inside(src, dst) or _inside(dst, src):
            return self.wrong(f"<o-wire> {src} and {dst} contain one another; a wire joins two separate nodes")
        if not self.between(src, dst):
            return self.wrong(f"<o-wire> nothing in the graph runs from {src} to {dst}; "
                              "dependencies shows what each of them uses")
        self.bound += 1
        return f'<o-wire{_attrs([("from", src), ("to", dst)])}></o-wire>'

    def o_source(self, element: _Element) -> str:
        node_id = self.node(element.attrs.get("of"), "<o-source> of")
        if node_id is None:
            return ""
        node = self.atlas.nodes[node_id]
        path = node.get("path")
        if not path or not Path(path).is_file():
            return self.wrong(f"<o-source> there is no source for {node_id}")
        length = len(Path(path).read_text().splitlines())
        given = element.attrs.get("lines", "").strip()
        match = _LINES.fullmatch(given)
        if given and not match:
            return self.wrong(f'<o-source> lines is written "46-58"; got {given!r}')
        if match:
            first, last = int(match[1]), int(match[2] or match[1])
        else:
            first, last = node["line_start"] or 1, node["line_end"] or length
        name = Path(path).name
        if not 1 <= first <= last <= length:
            return self.wrong(f"<o-source> {name} has {length} lines; {first}-{last} is not a range in it")
        if last - first >= MAX_EXCERPT_LINES:
            return self.wrong(f"<o-source> an excerpt holds at most {MAX_EXCERPT_LINES} lines; "
                              f"{first}-{last} is {last - first + 1}, so give a narrower lines range")

        def line(value: str, what: str) -> str | None:
            if value.strip().isdigit() and first <= int(value) <= last:
                return str(int(value))
            self.wrong(f"<o-source> {what} {value.strip()!r} is outside lines {first}-{last}")
            return None

        marks = [number for item in _list(element.attrs.get("mark")) if (number := line(item, "mark"))]
        notes = self.notes(element, lambda at: line(at, "a note at"))
        self.bound += 1
        return (f'<o-source{_attrs([("of", node_id), ("lines", f"{first}-{last}"), ("mark", ",".join(marks))])}>'
                f"{notes}</o-source>")

    def o_fan(self, element: _Element) -> str:
        node_id = self.node(element.attrs.get("of"), "<o-fan> of")
        pen = self.choice(element, "pen", ("static", *PENS), "tests")
        if node_id is None or pen is None:
            return ""
        # A call through a port has no static edge to the adapter; the trace edge names the port.
        seen = (lambda e: e["static"] or e.get("via_port")) if pen == "static" else (lambda e: e[PENS[pen]])
        touching = [e for e in self.edges if e["kind"] in ("call", "route", "framework") and seen(e)
                    and _inside(node_id, e["src"]) != _inside(node_id, e["dst"])]
        if not touching:
            where = "in the source" if pen == "static" else f"in the {pen} layer"
            return self.wrong(f"<o-fan> {node_id} has no callers or callees {where}")
        self.bound += 1
        return f'<o-fan{_attrs([("of", node_id), ("pen", pen)])}></o-fan>'

    def o_ledger(self, element: _Element) -> str:
        of = self.choice(element, "of", LEDGERS)
        if of is None:
            return ""
        self.bound += 1
        return f'<o-ledger of="{of}"></o-ledger>'

    def o_bars(self, element: _Element) -> str:
        number = self.number(element)
        of = element.attrs.get("of", "").strip()
        if number is None:
            return ""
        pen, fld, route = number
        if of == "routes":
            if not any((cell := self.cell(f"route:{name}", pen, None)) and cell[FIELDS[fld]] is not None
                       for name in self.atlas.paths):
                return self.wrong(f"<o-bars> no route has {fld} in the {pen} layer")
        else:
            ids = self.nodes(of, "<o-bars> of")
            if not ids:
                return self.wrong('<o-bars> of is "routes" or a list of node ids')
            if not all([self.stat(node_id, pen, fld, route) for node_id in ids]):
                return ""
            of = ",".join(ids)
        self.bound += 1
        return f'<o-bars{_attrs([("of", of), ("pen", pen), ("field", fld), ("route", route)])}></o-bars>'

    def o_steps(self, element: _Element) -> str:
        beats = []
        for child in element.children:
            if isinstance(child, str):
                if child.strip():
                    self.wrong("<o-steps> takes only o-beat children")
            elif child.tag != "o-beat":
                self.wrong(f"<{child.tag}> cannot sit inside <o-steps>")
            else:
                on = self.nodes(child.attrs.get("on"), "<o-beat> on")
                self.bound += 1
                beats.append(f'<o-beat{_attrs([("on", ",".join(on))])}>{self.walk(child.children, "o-beat")}</o-beat>')
        if not beats:
            return self.wrong("<o-steps> needs at least one o-beat")
        self.bound += 1
        return f"<o-steps>{''.join(beats)}</o-steps>"

    def sketch(self, element: _Element) -> str:
        if element.tag not in SVG_TAGS:
            return self.wrong(f"<{element.tag}> is not allowed in a sketch; a sketch is line work and text")
        kept = []
        for name, value in element.attrs.items():
            loads = "url(" in value and not _LOCAL_URL.fullmatch(value.strip())
            if name in SVG_ATTRS and not loads and "javascript:" not in value.lower():
                kept.append((name, value))
            else:
                self.dropped.append(f"{name} on <{element.tag}>")
        inner = "".join(html.escape(child, quote=False) if isinstance(child, str) else self.sketch(child)
                        for child in element.children)
        return f"<{element.tag}{_attrs(kept)}>{inner}</{element.tag}>"


def check_fragment(atlas: Atlas, fragment: str) -> Checked:
    """The fragment as it may be placed on a sheet, or ToolError listing everything in it the
    vocabulary or the graph does not support."""
    if len(fragment) > MAX_HTML:
        raise ToolError(f"the piece is {len(fragment)} characters; the limit is {MAX_HTML}. Split it in two.")
    tree = _Tree()
    tree.feed(fragment)
    tree.close()
    checker = _Checker(atlas)
    clean = checker.walk(tree.root.children)
    if checker.problems:
        problems = "\n".join(f"- {problem}" for problem in dict.fromkeys(checker.problems))
        raise ToolError(f"Not placed. Correct these and draw the piece again:\n{problems}")
    if not clean.strip():
        raise ToolError("Not placed: the piece is empty.")
    return Checked(clean, checker.bound, checker.dropped)


def _sheet_ops(atlas: Atlas, state: dict[str, Any], run_id: str, name: str, args: dict[str, Any]) -> tuple[Any, list[dict[str, Any]]]:
    """What a sheet-writing tool returns to the model and the JSON Patch it makes to the shared state."""
    if name == "start_sheet":
        sheet = {"id": run_id, "title": args["title"], "lede": args["lede"], "revisions": [], "blocks": []}
        return {"ok": True}, [{"op": "add", "path": "/sheet", "value": sheet}]
    sheet = state.get("sheet")
    if not sheet:
        raise ToolError("there is no sheet yet; call start_sheet first")
    ops: list[dict[str, Any]] = []
    if sheet["id"] != run_id and run_id not in sheet["revisions"]:
        ops.append({"op": "add", "path": "/sheet/revisions/-", "value": run_id})
    if name == "retitle":
        return {"ok": True}, [*ops, {"op": "replace", "path": "/sheet/title", "value": args["title"]},
                              {"op": "replace", "path": "/sheet/lede", "value": args["lede"]}]
    index = {block["id"]: position for position, block in enumerate(sheet["blocks"])}
    if name == "erase":
        if args["id"] not in index:
            raise ToolError(f"no piece {args['id']!r} on the sheet; the pieces are: {', '.join(index) or 'none'}")
        return {"ok": True}, [*ops, {"op": "remove", "path": f"/sheet/blocks/{index[args['id']]}"}]

    checked = check_fragment(atlas, args["html"])
    block_id = args.get("id") or next(f"b{n}" for n in range(len(index) + 1, 2 * MAX_BLOCKS + 2) if f"b{n}" not in index)
    block = {"id": block_id, "width": args["width"], "html": checked.html}
    if block_id in index:
        ops.append({"op": "replace", "path": f"/sheet/blocks/{index[block_id]}", "value": block})
    elif len(index) >= MAX_BLOCKS:
        raise ToolError(f"a sheet holds at most {MAX_BLOCKS} pieces; replace or erase one, or finish with your reply")
    else:
        ops.append({"op": "add", "path": "/sheet/blocks/-", "value": block})
    result = {"ok": True, "id": block_id, "bound": checked.bound}
    if checked.dropped:
        result["dropped"] = checked.dropped
    return result, ops


def _opening(atlas: Atlas, given: dict[str, Any]) -> dict[str, Any]:
    """The state a run starts from. The sheet comes back from the page, so every piece is put
    through the check again and one that fails is left out."""
    focus = given.get("focus")
    sheet = given.get("sheet")
    if isinstance(sheet, dict) and isinstance(sheet.get("id"), str):
        blocks = []
        for block in sheet.get("blocks") or []:
            try:
                blocks.append({"id": str(block["id"]), "html": check_fragment(atlas, block["html"]).html,
                               "width": block["width"] if block.get("width") in WIDTHS else "full"})
            except (ToolError, KeyError, TypeError):
                continue
        sheet = {"id": sheet["id"], "title": str(sheet.get("title", "")), "lede": str(sheet.get("lede", "")),
                 "revisions": [str(run) for run in sheet.get("revisions") or []], "blocks": blocks[:MAX_BLOCKS]}
    else:
        sheet = None
    return {"focus": focus if isinstance(focus, str) and focus in atlas.nodes else None, "sheet": sheet}


def _lookup(atlas: Atlas, name: str, args: dict[str, Any]) -> Any:
    result = atlas.lookup(name, args)
    if name == "describe" and result.get("source") is not None:
        first = result["line_start"] or 1
        result["source"] = "\n".join(f"{first + offset}  {line}"
                                     for offset, line in enumerate(result["source"].split("\n")))
    return result


PLOTTER = Writer(system=SYSTEM, tools=TOOLS, writing=frozenset({"start_sheet", "draw", "erase", "retitle"}),
                 ops=_sheet_ops, opening=_opening, state_tag="plotter_state", lookup=_lookup)


def create_app(model: Model | None = None, db_path: Path = REPO / "graph.db", runs_file: Path = RUNS_FILE) -> FastAPI:
    return tour_server.create_app(model, db_path, runs_file, writer=PLOTTER, keep_path="/sheets",
                                  runs_prefix=RUNS_PREFIX)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--port", type=int, default=8767)
    parser.add_argument("--db", type=Path, default=REPO / "graph.db")
    args = parser.parse_args()
    if not args.db.exists():
        sys.exit(f"{args.db} does not exist. Build it with `uv run observer static` and "
                 "`uv run observer trace -- tests/todo`.")
    print(f"Plotter: http://127.0.0.1:{args.port}/plotter.html")
    uvicorn.run(create_app(db_path=args.db), host="127.0.0.1", port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
