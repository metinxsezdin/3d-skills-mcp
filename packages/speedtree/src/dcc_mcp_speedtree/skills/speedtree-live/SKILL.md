---
name: speedtree-live
description: Live co-design with a running SpeedTree Modeler on Windows - edit the open project, see the result reload in the user's window, capture it, save and undo, without taking the foreground, pointer or keyboard.
license: MIT
metadata:
  dcc-mcp:
    dcc: speedtree
    layer: domain
    version: "0.2.0"
    tools: tools.yaml
    search-hint: "SpeedTree live modeler apply reload revert screenshot save undo co-design GUI window"
---

# Live session with the Modeler

The Modeler has no scripting API, so the **project file on disk is the source of
truth**. `live_apply` writes graph operations into the open `.spm` and tells the
Modeler to `File > Revert to saved`; the user sees the tree change in their own
window a few seconds later.

Menus are invoked through the accessibility tree the Modeler publishes; the
pointer and keyboard are not used. Invoking a menu does activate the Modeler's
window, so `live_open` starts the Modeler on a **hidden desktop** by default:
its windows never appear on the user's screen and never take focus, while every
live tool and screenshot keeps working. Pass `visible: true` only when the user
wants to watch the Modeler; a Modeler the user started themselves stays on their
desktop and may come forward during menu commands.

## Loop

1. `live_status` lists running Modelers, the document each shows and whether it
   has GUI edits that may be unsaved. Start one with `live_open` if none runs.
2. Read the graph with `speedtree-nodes` (`inspect_graph`, `inspect_properties`)
   on the same project path.
3. `live_apply` with `edit_graph` operations. **Look at the returned screenshot**
   before deciding the next edit.
4. To compare with a front/side reference drawing, `live_capture_views` shoots
   both views (orthographic; the side by turning a hand-drawn trunk, see the
   `speedtree-nodes` skill), restores the project, and hands the two images to
   `compare_to_reference`.
5. `live_undo` steps back one `live_apply`. `live_save` has the Modeler write its
   own state to disk. Export with `speedtree-export` from the same path.

## Rules that protect the user's work

- Reloading discards anything edited in the GUI and not saved. While the
  Modeler has undo history, `live_apply`, `live_revert` and `live_undo` refuse
  with `unsaved_changes`. Ask the user, then either `live_save` first or pass
  `discard_unsaved: true`.
- `live_apply` keeps the previous file under `.speedtree-live/` next to the
  project; `live_undo` restores it.
- A Modeler started by `live_open` is bound to the full project path
  (`document_identity: full_path`). For one the user started, only the document
  **file name** is visible; the path you pass must have that name
  (`file_name_only`). Two projects with the same file name in different folders
  cannot be told apart in that case — prefer `live_open`.
- Exactly one project must be open in the targeted Modeler, and no dialog.
  With several Modelers running, pass `process_id`.

## What is verified

- The reload is confirmed by the Modeler's own "revert?" box closing after its
  affirmative button was clicked. That box publishes no accessible buttons, so
  they are located in a capture of the box; the capture is returned as
  `dialog_screenshot`. Any other dialog is left open and reported as
  `unexpected_dialog`.
- `live_save` succeeds only after the file on disk was rewritten and reads back
  as a valid project.
- Geometry and appearance are not checked by these tools: the screenshot is the
  evidence, and judging it is the caller's job.

Windows only. The window must not be minimized for screenshots.
