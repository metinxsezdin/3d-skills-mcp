# SpeedTree Modeler project file: observed behaviour

What we learned about SpeedTree Modeler 10.2.0 `.spm` projects while rebuilding a tree
from a reference drawing. Every claim here was observed by writing a file, opening it
in a licensed Modeler, then reading the Modeler's own save back or capturing the
viewport. Claims marked **unconfirmed** were not tested. None of this is a vendor
specification. Re-check after a Modeler upgrade.

Tooling used: `edit_graph` and `inspect_nodes` from the `speedtree-nodes` skill, plus
the `live` module, which opens a Modeler, saves through File > Save and captures the
viewport.

## 1. File and graph basics

- An `.spm` is gzip-compressed XML. `<Generators>` holds the generators (each has a
  `GUID`), `<Links>` holds parent → child edges and `<Nodes>` holds the generated
  instances. The Modeler only writes `<Nodes>` when it saves.
- **One parent per generator.** Each child generator has a single incoming link. Child
  rotation (`Generation:Shared:Rotation`) is measured relative to the parent, not as a
  world compass angle.
- **`Generation:Mode` = 3 means an absolute count.** With `Generation:Absolute:Number`
  = N and `Generation:First`/`Generation:Last` (0..1 along the parent), the generator
  makes exactly N nodes. There is no separate "hand-drawn" mode: the vine sample's
  hand-drawn generator is an ordinary Mode-3 generator.
- **Node positions are in the node names.** A Modeler save names every node
  `<Generator>_node_(X:.., Y:.., Z:..)`, which is its world start point.
  `inspect_nodes` reads these. A file that has not been through a Modeler save has no
  nodes.
- The Modeler keeps node GUIDs across load and save. The number of nodes is decided by
  the generator: a node you add by hand beyond that count is dropped on the next
  compute.

## 2. Hand-drawn branch spines

A node can carry an exact spine in `Node/Extra/HandDrawn`. The reference is the sample
`samples/Learning/Vines/Hand_Drawn_Vines.spm`, generator "Hand Drawn Vine". Array fields
are base64-encoded little-endian `float32`. `ControlPointStyles` is `int32`.

| Field | Meaning (observed) |
| --- | --- |
| `NumTransformedControlPoints`, `TransformedControlPoints` | **The spine the Modeler draws.** Piecewise cubic Bezier: points 0, 3, 6, … lie on the curve and the points between them are handles. The count is 3k+1, and 7, 10 and 16 all work. Coordinates are in the node's **start frame** (see below). |
| `NumHandDrawnPoints`, `HandDrawnPoints` | 100 world-space samples of the curve. **Ignored on load:** editing only these changes nothing. Keep them consistent anyway. |
| `ControlPointOffsets` | All zero is accepted. Purpose unconfirmed. |
| `m_vecStartPos`, `m_matStart`, `m_matStartInverse` | Start point and a 3×3 frame, stored with rows = local axes in world space, so `world = start + local @ M`. In the sample this maps the control points exactly onto `HandDrawnPoints`. **On load the Modeler uses its own frame, not this one** (identity written here still draws in the parent's frame). |
| `m_fAbsoluteStartPercent`, `m_fRelativeStartPercent`, `m_fRelativeStartPercentForParentCurve` | Where on the parent the branch starts. Keep them equal to the generator's `Generation:First`. |

Behaviour:

- **The frame comes from the parent at the start point.** Local z is the parent's spine
  direction there. Local x/y are the parent's own frame rolled about it: on a straight
  trunk, x pointed about 109° from world +X. The frame depends only on the parent's
  spine and the start position, not on the child's own curve.
- **Measuring the frame.** Attach a probe leaf generator (Mode 3, 40 leaves, First 0 →
  Last 1) to the branch. Draw a known probe curve with three perpendicular legs of
  unequal length (6, 4, 2.5) in local x, y and z. Save from the Modeler and read the
  probe leaves' world positions from their node names. Then fit the rotation that maps
  the probe curve onto them: ICP with Kabsch, about 60 random starts. Residuals were
  0.02–0.06 scene units. The world-to-local conversion is
  `local = (world − start) @ Mᵀ`.
- **Measure parents before children.** A child's frame depends on its parent's final
  spine, so measure level by level: trunk, then limbs, then sub-limbs. That costs one
  build and two Modeler saves per level.
- **Turn off anything that bends a spine after it is drawn:** `Spine:Droop:Enabled`
  (on in the vine sample, where it sags the curve between its pinned ends),
  `Forces:Allow forces` (or `m_bAllowForces` on the node), `Spine:Noise:*`, and
  `Spine:Shape:Gravity`.
- A trunk (child of the Tree node) can be hand-drawn the same way. Its start is the
  origin.
- The spine's length comes from the curve. `Spine:Length:Absolute` set to the curve's
  arc length is harmless.
- Children such as twigs and leaves of a hand-drawn branch follow its drawn spine.
- **How the frame behaves along a parent.** A child's frame z is exactly the
  parent's drawn spine direction at the start point. Its x is the parent's frame
  parallel-transported along the parent's spine, rolled by an angle that is
  constant for all children of one parent: +51.5° for every trunk child, −98° for
  every child of one limb, and so on. That roll is the Modeler's own and cannot be
  derived from the curves, so the frame still has to be measured. One reliable
  child per parent fixes it for its siblings, which helps for branches whose probe
  would hit the ground, such as roots.
- **`m_fAngleStartPercent` sets the roll.** With the Modeler sample's value
  (1.44233811) the measured frames reproduce. With 0 the frame changes, so keep the
  same value for probe and final curve (`draw_spine` writes the sample's value).
- **Turning the whole tree:** a hand-drawn trunk ignores `Generation:Shared:Rotation`.
  Rotating only the trunk's `TransformedControlPoints` about its local z (vertical at
  the foot) turns the entire tree rigidly, because every child spine is stored
  relative to its parent. This is how to show the side in the front orthographic view.
- **Ends below the ground break a branch.** A hand-drawn root whose curve ended at
  z = −0.05 rendered as a stub, and the frame measurement for it was 5× worse. Ending
  the curve just above the ground (z ≈ 0.1) works.
- **The thick part of a child can end up inside the parent.** Roots started at the
  trunk's spine, so most of their length was buried in the trunk's skin. Use a radius
  curve that stays thick for most of the length, and keep the parent's displacement
  (`Displacement:Shape`) modest, because it inflates the radius.

Implementation of the above (outside the package): `.dream-loop/product/skel.py`
(two-view reconstruction, Bezier, HandDrawn block, frame fitting) and
`.dream-loop/hd_pipeline.py` (level-by-level calibration and final injection).

## 3. Viewport (`Window` element)

- The perspective camera is `Window/Extra/Projection_Upper_Right/Camera`:
  `m_vecPivot_i`, `m_vecCameraToPivot_i` (eye − pivot) and
  `Special_Camera_Attributes/transform_r_c` with rows right / up / back / eye. A camera
  at compass azimuth *a* has screen-right = compass *a* + 90.
- **`Window/Extra/Current_Projection`:** 0 = top orthographic, 1 = front orthographic
  (looks along +Y, screen right = +X), 2 = perspective, 3 = side orthographic (screen
  right = +Y). The orthographic views fit the tree themselves. Writing
  `m_boxExtents_*` had no visible effect. No field of view was found for the
  perspective camera, so use the orthographic views when comparing with 2D art.
- **The side orthographic view frames the tree too low and cuts off its foot.** Its
  pan and zoom ignore `Statistics/Bounds`, `m_boxExtents_*`, `m_uiWidth`/`m_uiHeight`
  and the visible geometry, and no menu command refits it. Turn the tree instead (see
  §2) and use the front view.
- Window properties: `Viewport:Show *` (overlay, labels, light, height, axis, ground,
  grid), `Viewport:Background:Style` (0 = sky, 1 = solid colour) and
  `Viewport:Background:Color` (ARGB hex). `Viewport:Background:Image` exists. The
  manual lists image background styles (full frame, letterboxed, stretched). Using one
  as a tracing reference is **unconfirmed** so far.
- The scene light is in `<Light>`: `Environment:Ambient:Intensity` and
  `Environment:Directional:Intensity`.
- `DrawFlags8/DrawFlags` **bit 9 draws the grey ground-shadow disc**. Bits 0–4 control
  whether the tree itself is drawn, and clearing them leaves an empty view.
  `Fan/Hidden` hides the wind-fan icon.
- **Tools > Render ambient occlusion** is not saved in the project and has to be run
  again after every load. On this tree in 10.2 it made no visible difference to the
  viewport, so front/side captures with and without it were the same.
  `live_capture_views` can still run it per view (`ambient_occlusion`).
- `set_view` in `edit_graph` covers all of these: `azimuth`, `elevation`, `distance`,
  `target`, `background`, `overlays`, `ambient`, `sun` and `projection`.

## 4. Pitfalls

- **Orange, checker-marked render = missing textures.** Material texture paths are
  relative to the `.spm`. A copy saved in another folder renders orange with a checker
  pattern, which looks like a debug or selection mode.
- **"Menu item not found: File > Save" is transient.** The menu is not ready right after
  load. Wait longer and retry (2–3 tries).
- **A capture taken before the window is sized** can fail with `struct.error` or a crop
  with right < left. Retry.
- **Trunk gravity is very strong.** `Spine:Shape:Gravity` 0.25 tips a 16-unit trunk
  over. A lean from start angle ≈0.47 with gravity 0.07–0.095 and a profile
  [[0,0.2],[0.3,1],[0.6,0.6],[1,0.2]] kept the foot flat. Hand-drawn spines avoid this.
- **Leaf meshes:** +Z is the face normal. `Local Orientation:Face` = 1 turns leaves
  outward from the tree, and `Local Orientation:Sky influence` turns them up. A leaf
  mesh must be listed by its material.
- **Trunk foot:** `Displacement:Flares:Radius`/`Height` make the root flare. It needs
  enough radial segments (`Segments:Radial:*`) for round lobes.

- **Automating menus steals focus.** UI Automation `Expand`/`Invoke` on the menu bar
  (File > Save, Revert to saved) activates the Modeler window. Starting it with
  `SW_SHOWNOACTIVATE` and sending it to `HWND_BOTTOM` only covers the launch. To keep
  the user's desktop untouched, run the whole automation (the driving script and the
  Modeler it starts) on a separate desktop: `CreateDesktopW` plus `CreateProcessW` with
  `STARTUPINFO.lpDesktop`. UI Automation and `PrintWindow` screenshots both work there
  (`.dream-loop/hidden.py`).
- **A crash-recovery question blocks start-up.** When the Modeler finds a recovery
  file (`~name.sbk`) it asks "Would you like to load this file now?" (Yes / No (and
  delete the file) / No) and waits. `live_open` answers "No", which keeps the file.
- **The File menu is empty while the Modeler computes.** After a reload, wait until Save
  appears before invoking it. That took 3–10 s on this tree, sometimes longer.
- **Displacement shapes:** `Displacement:Shape:Amount` 2.0 ballooned the trunk foot,
  while 0.4 with `Twist` 0.6 gave moderate spiral creases. `Displacement:Flares` reads
  as a skirt; separate hand-drawn roots give pointed root lobes.

## 5. Features from the manual worth using (from research)

Sources: the SpeedTree Modeler 10 manual at `docs.unity.com/en-us/speedtree-modeler/10/…`.

| Feature | Use | Page |
| --- | --- | --- |
| Background image | Show the reference behind an orthographic view | tree-window-properties, customize-the-viewport |
| Shape control (Sphere) on a second-tier generator | One rounded "puff" per branch, for distinct leaf clusters | shape-control |
| Geometry forces (mesh source, Attract/Avoid, Collide = Prune/Stop) | Clip branches to a silhouette volume | force-object-reference |
| Light projectors, leaf Puffiness | Soft, spherical leaf normals for a painted look | light-object-reference, leaf-mesh-generator-properties |
| Custom render mode (`render_modes/*.fx`, HLSL `RenderMode()`) | Flat or toon shading. Needs write access to the install folder (admin). No built-in outline. | make-a-custom-render-mode |
| Reference generator | Instances a Base generator's subtree at many places. Not an image reference. | reference-generator |
| Mesh converter | Tubular photogrammetry trunks only. Does not turn a mesh into branches. | mesh-converter-generator |
| Mesh helpers | Click-traced spines on a hero mesh (UI). Equivalent to writing HandDrawn spines. | mesh-helpers-add-spines |
| Rules (Lua) | Set properties and curves only. Cannot create generators or set points. | rules-speedtree-functions |
| Command-line export | Headless `-export` to FBX, for geometry checks. No screenshots. | export-from-the-command-line |

## 6. Not yet in the package

- A hand-drawn spine operation in `edit_graph`. It needs the frame measured by a Modeler
  round trip, so it would be a live tool (draw, save, measure, redraw) rather than a
  pure file edit.
- A background-image option for `set_view`.
