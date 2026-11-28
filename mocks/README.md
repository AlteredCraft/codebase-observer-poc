# UI mocks

Three interactive mocks of what the observer's view could be, made after the
POC to explore an "explore and learn" UX in place of the current "search" one.
They are design sketches. None of them is wired to `observer serve`, and
nothing in `src/` depends on this directory.

| File | Idea |
|---|---|
| `atlas.html` | The traditional three-pane tool at higher fidelity. Layer lanes, module cards that expand into functions, three lenses (structure, tests vs static, live traffic), step-through of one request, guided tours, a reader with source. |
| `metro.html` | HTTP routes as metro lines. Modules are stations, shared code is an interchange, layers are zones. Pick a line and ride the request stop by stop with the call site next to the callee. |
| `recon.html` | A strategy-game style survey with a shroud. One continuous world: layers are territories, modules are bases, functions are buildings, and module dependencies are the only roads the rover can drive. The shroud lifts for good where the rover has been. Routes are missions with waypoints in call order; findings are intel. |

## Open one

Open the HTML file in a browser. Each page loads `data.js` from the same
directory and nothing else local (fonts come from Google Fonts).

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
  route. The dataset stores edge counts per route but no call order, so
  `export_data.py` orders siblings by the line of the call site. A real
  version of any of these views would need call order from the trace pass.
- **Hand-placed:** station positions in `metro.html` are tuned for `relay`.
  `atlas.html` and `recon.html` lay themselves out from the data.

## Regenerate the data

```sh
uv run observer static
uv run observer trace -- tests/relay
# optional, for the live layer: observer serve + relay + scripts/traffic.py (see the top-level README)
uv run python mocks/export_data.py
```

## Known rough edges

- `atlas.html`: edges run behind cards; card text is small when the whole map
  is fitted.
- `metro.html`: the all-lines view has crossings left of the adapters zone;
  the train marker moves in a straight line between stations.
- `recon.html`: conduit and violation lanes share highway geometry for part of
  their path; signposts crowd the highways at the default zoom; an order given
  mid-drive waits until the rover reaches the next base.

`recon.html` replaced an earlier roguelike version of the same idea
(`depths.html`: ASCII rooms, one floor per layer). It is in the git history.
