# 3d-skills-mcp

MCP adapters that let an agent drive three content tools live, each running on a hidden
desktop so it never takes over the user's screen:

| Package | Tool | Python it runs in |
| --- | --- | --- |
| [`packages/speedtree`](packages/speedtree) (`dcc-mcp-speedtree`) | SpeedTree Modeler | 3.12 venv; drives the Modeler through UI Automation |
| [`packages/designer`](packages/designer) (`dcc-mcp-substance3d-designer`) | Substance 3D Designer | Designer's embedded 3.13 |
| [`packages/painter`](packages/painter) (`dcc-mcp-substance3d-painter`) | Substance 3D Painter | Painter's embedded 3.13 |

Together they form one pipeline: Designer renders stylised bark and leaf maps, Painter
shows them on a model and refreshes its layers by itself when Designer re-renders
(`painter-live`), and SpeedTree builds the tree that uses them.

Each package is still its own Python distribution with its own tests, README and
changelog. They started as forks of the [dcc-mcp](https://github.com/dcc-mcp) adapters;
their full history is kept under `packages/<name>`, and each keeps its MIT `LICENSE`.

## Development

Each package installs into the interpreter of the tool it serves:

```
cd packages/<name>
python -m pip install -e ".[dev]"      # speedtree: ".[test]" numpy pillow
python -m pytest -q
python -m ruff check . && python -m ruff format --check .
```

CI runs the same three checks for every package (`.github/workflows/ci.yml`). The
workflows under `packages/*/.github` come from the original repositories and do not run
here.
