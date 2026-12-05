# Live Painter: observed behaviour

Notes from driving Painter 12.2.0 live (hidden desktop, `tools/hidden_painter.py`).

## Talking to the right Painter

- The user may have their own Painter open next to the hidden one; both register in
  `~/.dcc-mcp/registry-live/services.json`. Picking "the entry with the newest
  heartbeat" sends calls to whichever Painter heartbeated last. `tools/mcp_call.py`
  therefore targets the PID in `~/.dcc-mcp/substance3d_painter/hidden_session.json`
  (written by `hidden_painter.py start`) and never falls back; use `--pid`/`--url` for
  anything else.

## Live texture links (`painter-live`)

- `resource.reload_modified_resources_async(ResourcesListFilter([...]))` returns `True`
  but does nothing for project-embedded textures: no `ReloadResourcesEnded` event, the
  layer keeps the old resource, `list_project_outdated_resources()` stays empty.
- Re-importing works: `import_project_resource(path, Usage.TEXTURE, name, group)` returns
  a resource whose URL version is a content hash
  (`resource://project0/<name>?version=<sha1>.image`), and
  `update_layer_stack_resource(old_id, new_resource)` swaps it into every stack in
  ~30 ms. The old version leaves `list_project_resources()`, so repeated refreshes do not
  grow the project. Same bytes give the same URL, which makes "did the pixels change"
  a string comparison.
- Assigning `node.active_channels` resets the sources of the layer: setting BaseColor,
  then assigning `active_channels = {BaseColor, Normal}`, leaves BaseColor a
  `SourceUniformColor`. Activate every channel once, then set sources, then read the
  sources back.
- `event.DISPATCHER.connect` keeps weak references: a lambda passed directly is collected
  at once and never fires. Keep the callbacks alive on an object
  (`connect_strong` also exists).
- The project resource context is renamed when a project is reopened (`project0` ->
  `project1`). Stored resource URLs are matched without the context segment.
- `project.Metadata(context)` survives save/reopen; live links are stored there.
- Measured loop: Designer renders `create_lobed_bark` to the linked paths in 2.4-3.5 s;
  Painter's layer follows 1.2-2.7 s later with the default 500 ms poll (one poll to see
  the change, one more to let the write settle).

## Hidden desktop quirks

- `textureset.get_active_stack()` can raise `RuntimeError: No active stack` although the
  UI shows a selected texture set. `painter_state.active_stack` falls back to the
  project's only stack.
- `QWidget.grab()` of the main window renders the 3D/2D viewports black (Vulkan).
  `hidden_painter.py screenshot` (PrintWindow) captures them.
