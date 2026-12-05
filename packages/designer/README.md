# dcc-mcp-substance3d-designer

<p align="center">
  <img src="docs/assets/dcc-mcp-substance3d-designer.svg" alt="DCC-MCP · SUBSTANCE3D-DESIGNER" width="600">
</p>

<!-- dcc-mcp-coverage-pointer:start -->
<!-- Generated from dcc-mcp-catalog.yml by scripts/generate_adapter_pointer.py in dcc-mcp/dcc-mcp-core. Do not edit by hand. -->
## Part of the DCC-MCP host matrix

**dcc-mcp-substance3d-designer** — Substance 3D Designer adapter for DCC-MCP.

It is one of **49 host adapters** in the DCC-MCP catalog. Every adapter speaks the same
MCP protocol and builds on the same core runtime contract; each one exposes the tools
its own host needs on top of that.

- [All host adapters and install metadata](https://dcc-mcp.github.io/ecosystem)
- [Host matrix on the core README](https://github.com/dcc-mcp/dcc-mcp-core#readme)
- [Showcase](https://dcc-mcp.github.io/showcase)

This block is generated from the catalog entry in
[`dcc-mcp-catalog.yml`](https://github.com/dcc-mcp/dcc-mcp-core/blob/main/dcc-mcp-catalog.yml).
Re-run the generator after changing the catalog.
<!-- dcc-mcp-coverage-pointer:end -->

## Showcase: reference image to Designer materials and Blender lookdev

A Codex-generated reference guided a **2.2 m wooden crate modeled in Blender**
with painted wood and rusted steel authored in **Substance 3D Designer 16**.
Wood scratches, metal scratches and rust are independent procedural layers in
the SD graphs. Their exported PBR maps drive the Blender materials. Layered
broken battens combine attached wood fibers with native SD height displacement;
fine wood grain uses a separate UV layer with consistent physical density.

| Codex-generated reference | Blender Cycles render using SD maps |
| --- | --- |
| ![Generated weathered-crate reference](docs/showcase/painted-wood/reference.png) | ![Elongated crate with procedural wood scratches and rusted hardware](docs/showcase/crate-lookdev/render.png) |

**Model UVs — coordinates and a rendered checker:**

| UV coordinates | Checker on the model |
| --- | --- |
| ![Actual BoardUV and WoodDetailUV coordinates](docs/showcase/crate-lookdev/uv-layout.png) | ![Metric wood UV checker rendered in Blender](docs/showcase/crate-lookdev/uv-checker.png) |

Wood detail uses one tile per 0.45 m. UVs intentionally tile and overlap;
the [UV review](docs/showcase/crate-lookdev/README.md#geometry-displacement-and-uvs)
explains the two layers and the existing steel UVs.

**Complete material graphs — unretouched Designer screenshots:**

| Painted wood: 37 nodes | Rusted steel: 35 nodes |
| --- | --- |
| ![Complete painted-wood and scratch workflow](docs/showcase/crate-lookdev/wood/designer-graph.png) | ![Complete rust and metal-scratch workflow](docs/showcase/crate-lookdev/steel/designer-graph.png) |

[Blender scene with packed textures](docs/showcase/crate-lookdev/crate.blend) ·
[Editable SBS, SBSAR, maps and workflow](docs/showcase/crate-lookdev/README.md) ·
[UV checker](docs/showcase/crate-lookdev/uv-checker.png) ·
[Broken wood detail](docs/showcase/crate-lookdev/detail.png) ·
[Blender showcase](https://github.com/dcc-mcp/dcc-mcp-blender/tree/main/docs/showcase/crate-lookdev) ·
[Website gallery](https://dcc-mcp.github.io/showcase) ·
[Earlier color-correction study](docs/showcase/painted-wood/README.md)

The crate is a reference-guided modeling and lookdev study. Its proportions,
board UVs and hardware were authored in Blender; it is not a scan of the
generated image. The material screenshots use the project's DCC-CUA route.

## Typed RGBA gradient edits

`designer-session` exposes `get_gradient_keys` and `set_gradient_keys` for native
`sbs::compositing::gradient` nodes. Inspect the current node and graph IDs first;
the setter requires the exact graph UID and 2..64 strictly increasing keys.
Positions, RGBA channels and midpoints must be finite values in 0..1.
It uses public SDK array/struct values, verifies native readback, and restores the
previous gradient when verification fails. See the skill's call example for a
three-stop color ramp. Other node types and connected/function-driven inputs
are rejected; native readback may include float32 rounding.

## Agent workflow

AI agents can use `dccmcp` for discovery and calls; the default local
profile may call an instance directly, while gateway routing is available.
IDE users may use the MCP endpoint. Prefer typed skills and tools over raw scripts.

### Install or update the CLI

`dccmcp` is the preferred control path for shell-capable agents.
The `dcc-mcp-cli` executable remains a compatibility alias. If `dccmcp` is
missing, even when an older `dcc-mcp-cli` exists, ask the user before
installing the latest official release:

```bash
# Linux/macOS
curl -fsSL https://raw.githubusercontent.com/dcc-mcp/dcc-mcp-core/main/scripts/install-cli.sh | sh

# Windows PowerShell
powershell -ExecutionPolicy Bypass -c "irm https://raw.githubusercontent.com/dcc-mcp/dcc-mcp-core/main/scripts/install-cli.ps1 | iex"
```

Keep an official build current through the release manifest:

```bash
dccmcp update check
dccmcp update
```

`update` checks, downloads, and stages the latest CLI for the next launch. It
does not update a running `dcc-mcp-server`; update that server in its own
environment.

```bash
dccmcp dcc-types
dccmcp list
dccmcp search --query "<task>" --dcc-type substance3d_designer
# Follow the returned next_step before calling the selected tool.
dccmcp call <tool-slug> --json '{"key":"value"}'
```

`dcc-types` reports release-catalog support; `list` reports live sessions. If a
search returns a `next_step`, follow it to load a skill, describe the tool, or call it as directed. For post-task improvement,
route task calls with `--require-gateway --agent-session-id <task-id>`, then
query `dccmcp stats --range 24h --session-id <task-id>`. Direct local MCP
calls are not included in gateway statistics. Pass the bounded evidence to
the `review_skill_improvement` prompt from `dcc-mcp-skills-creator`.


Substance 3D Designer adapter for the DCC Model Context Protocol (MCP).

The package runs an embedded Streamable HTTP MCP server inside Designer, so
tools execute through Designer's Qt main thread instead of a separate process.

## Install and load

Follow the canonical [Install SOP](install.md) for automatic host discovery, a zero-write plan,
staged installation, receipt-owned uninstall, and verify-to-usable diagnostics:

```bash
python3.11 -m pip install dcc-mcp-substance3d-designer
dcc-mcp-substance3d-designer install --dcc-path "/path/to/Designer" --python python3.11 --json --dry-run
dcc-mcp-substance3d-designer install --dcc-path "/path/to/Designer" --python python3.11 --json --yes
```

The receipted launcher preserves existing `SBS_DESIGNER_PYTHON_PATH` and `PYTHONPATH` values while
adding the dedicated plugin. A source checkout may still be loaded interactively through **Tools >
Plugin Manager** as documented in the SOP. Each adapter instance uses an OS-assigned port and
registers it for CLI discovery.
Connect through the stable gateway at `http://127.0.0.1:9765/mcp`; set
`DCC_MCP_SUBSTANCE3D_DESIGNER_PORT` only when a fixed direct endpoint is required.
Standard `DCC_MCP_GATEWAY_PORT` and `DCC_MCP_REGISTRY_DIR` settings are also honoured.

For unattended launches, pass Designer a persistent configuration with
`--config-file <path-to-default_configuration.sbscfg>`. This prevents a stale
session-specific configuration reference from opening a blocking startup
dialog.

## Bundled skills

### Offline SBS/SBSAR and mesh-position artifacts

With `dccmcp` installed as described above and official `sbscooker` and `sbsrender`
already installed, start the independent
artifact service without opening Designer:

```bash
dcc-mcp-designer-offline --designer-bin "/path/to/installed/Designer/bin"
dccmcp search --instance-id <returned-uuid> --query "offline cook render"
# Follow the returned next_step; describe the returned slug if requested.
dccmcp describe <returned-tool-slug>
dccmcp call <returned-tool-slug> --instance-id <returned-uuid> --json-file render.json --wait
```

The runtime is registered as `standalone`, with no GUI PID binding. Its bundled
skill root contains only `designer-offline`; graph editing remains on the
embedded Designer service. Existing GUI sessions can also load this skill when
their operator configures `DCC_MCP_SUBSTANCE3D_DESIGNER_BIN`.

`cook_package` takes an SBS path, its expected SHA256 and a fresh output directory.
It records actual source/archive/tool hashes. The cooker reads an owned snapshot
beside the original SBS, so its directory must be writable. Relative dependencies
retain that directory; their hashes are not separately collected.

`inspect_renderer` reads installed official render help and engine library
identities. `render_archive` accepts only documented engine identifiers:
`sse2` (default), `neon`, `d3d11`, `vk`, `ogl3` and `mtl`. The selected installed
library is resolved and hash-pinned; missing or ambiguous engines fail without
CPU fallback. Native warnings and the selected library hash remain in the
manifest. GPU-only graphs, including native 3D Perlin noise, require an actual
GPU render; inspecting a library does not establish hardware acceptance. See
[Adobe's renderer options](https://adobedocs.github.io/substance-automation-toolkit/pysbs/sat_commandlines/sbsrender_options.html).

`bake_position_map` uses installed `substance3d_baker` for a hash-pinned,
self-contained triangulated OBJ with positive UV0 indices and one UV tile.
It bakes bbox-normalized XYZ into Raw EXR twice, records native padding,
warnings and argv, and verifies every RGB float sample through installed FFmpeg.
Supply `--ffmpeg "/path/to/installed/ffmpeg"` on the standalone service or set
`DCC_MCP_SUBSTANCE3D_DESIGNER_FFMPEG`. No decoder is downloaded or installed.
Actual mesh/UV correspondence and complete coverage remain caller audits;
native warnings are retained without being treated as proof of coverage.

`inspect_mesh_baker` reads bounded help from the installed official Color or
Position baker. `bake_color_map` bakes caller-authored FBX vertex or material
colours twice into UV0 PNG, with exact input/tool hashes, fixed same-mesh
projection settings, complete PNG validation and retained warnings. Region
assignment, packed UV coverage and geometry correspondence remain caller audits;
the tool does not recognize anatomy or invent region colours from UV islands.

`render_archive` takes an SBSAR path and hash, a graph identifier, the **complete**
output set, a fresh directory and expected resolution. For example:

```json
{
  "archive_path": "/path/to/material.sbsar",
  "expected_archive_sha256": "replace-with-the-actual-64-character-lowercase-sha256",
  "graph_identifier": "Skin",
  "output_dir": "/path/to/fresh-material-run",
  "outputs": [
    {"name": "BaseColor", "bit_depth": 8, "color_space": "sRGB"},
    {"name": "Height", "bit_depth": 16, "color_space": "Raw"}
  ],
  "resolution": 2048
}
```

An optional `seed` override requires an exposed `$randomseed` input in the
compiled archive. Fixed graph defaults remain unchanged; a requested size must
match actual native PNG dimensions even when `$outputsize` is not exposed.
Optional image input identifiers must also appear in the compiled interface.

Each channel gets an explicit native bit depth and color space. The renderer
validates complete PNG chunks, checksums, dimensions, precision and compressed
scanlines, then compares two native renders byte for byte before publishing
`manifest.json`. Up to eight optional PNG inputs are independently hash pinned.
Constant channels are valid. Tangent normal conventions remain caller-declared;
displacement units and downstream shader acceptance belong to the consumer.
Offline artifact success does not prove a live Designer SDK session.

Host APIs are imported only while a tool runs, so metadata discovery remains safe
outside Designer.

| Skill | Coverage |
| --- | --- |
| `designer-session` | Core graph authoring: nodes, connections, parameters, outputs, packages, resources, map export, SBSAR. |
| `designer-diagnostics` | Read-only readiness probe proving main-thread dispatch works. |
| `designer-offline` | Hash-pinned SBS cooking, twice-verified SBSAR maps, mesh-position EXR and explicit FBX colour-ID artifacts without a GUI. |
| `designer-effects` | **Experimental** - procedural effect recipes: blur, warp, levels, sharpen, edge detect, blend, mask, and ordered chains. Recipes resolve at runtime; see the note below. |
| `designer-lighting` | **Experimental** - lighting-response maps: normal, ambient occlusion, curvature, thickness, emissive. Recipes resolve at runtime; see the note below. |
| `designer-particles` | Seed-variation tiles and sprite-sheet atlas packing for downstream particle systems. |
| `designer-dynamics` | Iteration-count sweeps producing ordered accumulation passes. |
| `designer-animation` | Time-like parameter sweeps producing ordered frame sets. |
| `designer-plugins` | Read-only inventory of the node modules that back built-in plugins. |

`designer-effects` and `designer-lighting` are **experimental**. Their catalog
declares 13 recipes (7 effects, 6 lighting) over 31 candidate node type URLs (17
effects, 14 lighting). Every candidate is inferred from Designer's naming
conventions and resolved at runtime against the live node-definition inventory,
because node type URLs differ between Designer builds; none of them is pinned to
a build verified on a real Designer session. Run the corresponding
`list_*_recipes` tool first and treat its `available` flag as the source of
truth: a recipe that resolves to nothing fails closed with `RECIPE_UNAVAILABLE`
and reports the candidates it tried.

Designer has no particle system, dynamics solver, or timeline. The
`designer-particles`, `designer-dynamics`, and `designer-animation` skills all
drive one shared engine that re-evaluates a deterministic graph after a typed
input changes, and each states that boundary in its `SKILL.md`.

## Development

```bash
python -m pip install -e ".[dev]"
python -m pytest
ruff check src tests tools
python -m build
```

Releases use release-please. The `release.yml` workflow publishes through the
`pypi` environment using PyPI Trusted Publishing.


### Reference-material reconstruction

`designer-session.create_imported_pbr_material` accepts either packed RMA/ARM maps
or separate `roughness_path` and `metallic_path`, alongside the required base-color
and normal maps. Separate AO is optional. `height_path` works with either mode;
packed and separate scalar maps cannot be mixed. Set `embed_resources: true` to
embed the source bitmaps in the editable `.sbs` instead of linking them.

Example tool arguments (replace the paths with existing source maps):

```json
{
  "package_path": "C:/materials/sample/material.sbs",
  "output_dir": "C:/materials/sample/maps",
  "base_color_path": "C:/sources/basecolor.png",
  "normal_path": "C:/sources/normal.png",
  "roughness_path": "C:/sources/roughness.png",
  "metallic_path": "C:/sources/metallic.png",
  "ambient_occlusion_path": "C:/sources/ao.png",
  "height_path": "C:/sources/height.png",
  "embed_resources": true,
  "open_in_editor": false
}
```

This creates an editable bitmap/output graph, not a recovered procedural material.
Use the existing node creation, connection and parameter tools to construct and
iterate procedural structure when needed. Source images must already be PBR maps;
a lit reference photograph is not directly a base-color map. A single image does
not uniquely determine roughness, metallic response, illumination or physical
height. Record these as estimates until checked against additional evidence.

For a Designer-to-Painter handoff, pass the returned `texture_files` to Painter's
`create_textured_pbr_layer`, mapping `AmbientOcclusion` to
`ambient_occlusion_path` and optional `Height` to `height_path`. Keep the normal
convention and color-management configuration consistent across both hosts.
The import helper writes PNG previews without a configurable bit-depth contract;
retain original high-precision height sources when precision matters.

Before accepting a result, reopen the saved `.sbs` and `.spp`, inspect graph
connections and layer channels, verify the exported maps, and compare actual host
renders under matched lighting, camera and scale. File existence and mocked SDK
tests do not verify the visual result. Use a fresh output directory per iteration.

See the [reference-material capability matrix](docs/reference-material-capabilities.md)
for node inspection, connection guards, resource instancing, persistence/export
contracts and remaining live-host validation. Parameter exposure uses public graph inputs and property function graphs; unsupported
SDK variable readers return `EXPOSE_API_UNAVAILABLE`. Native PNG exports report
actual channel count and bit depth, and graph input edits are verified by readback.
