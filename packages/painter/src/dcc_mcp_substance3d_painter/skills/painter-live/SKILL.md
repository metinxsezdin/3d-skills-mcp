---
name: painter-live
description: >-
  Live texture links for Substance 3D Painter - bind image files (for example maps a
  Substance Designer graph renders) to a fill layer's channels and the layer refreshes
  by itself whenever a file changes on disk. Use to iterate on textures in another tool
  while Painter shows the result. Not for painting, baking or exporting.
license: MIT
compatibility: "Substance 3D Painter 12+ Python API; dcc-mcp-core 0.22+"
allowed-tools: Python
metadata:
  dcc-mcp:
    dcc: substance3d_painter
    version: "1.0.0"
    layer: domain
    stage: pipeline
    search-hint: "substance painter live link watch texture file refresh reload designer update hot reload"
    tags: "substance, painter, live, link, watch, refresh, reload, designer, texture"
    tools: tools.yaml
---

# Painter live links

`link_textures` imports each file into the project, sets it as the source of the given
channel of a fill layer (a new one on top of the stack when `layer_uid` is omitted) and
starts watching. A Qt timer on Painter's main thread polls the files (`interval_ms`,
default 500). A changed file is refreshed once it has stayed unchanged for one more poll,
so half-written files are never read.

A refresh imports the file again and swaps it in with
`resource.update_layer_stack_resource`. Painter names project resources by content hash,
so the source URL in `live_link_status` changes exactly when the pixels change, and the
old version leaves the project. `generation` counts refreshes: read it before writing
files and wait until it grows.

Painter's own `reload_modified_resources_async` does not reload project-embedded textures
(no event, unchanged source in 12.2), which is why links re-import.

Links are saved in the project metadata (`dcc_mcp_live_link`) and come back when the
project is reopened, as long as their resources are still in the project.

Typical Designer loop: render the graph outputs to fixed paths, `link_textures` once with
those paths, then re-render in Designer; Painter follows. Call `refresh_live_links` to skip
the poll wait, and `unlink_textures` to stop.
