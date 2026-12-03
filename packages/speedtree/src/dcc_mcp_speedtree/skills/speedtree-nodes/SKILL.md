---
name: speedtree-nodes
description: Build SpeedTree trees from an empty project or edit existing ones - generators, links, properties, curves and materials in native SPM/STT files. Pair with speedtree-live to see each edit in a running Modeler.
license: MIT
metadata:
  dcc-mcp:
    dcc: speedtree
    version: "0.2.0"
    tools: tools.yaml
    tags: "speedtree,generators,nodes,branches,leaves,grass,willow,templates,properties"
---

# SpeedTree generator files

A tree is a graph of generators under one `Tree` root: trunk -> branches ->
twigs -> leaves. These tools edit that graph in the project file; the Modeler
computes the geometry when it loads the file. Use `speedtree-live` to watch
the result after every edit, or `speedtree-export` to export it.

## Building a tree from nothing

1. `create_project` writes a new `.spm` holding only the `Tree` root.
2. `discover_templates` lists the installed generator templates (`.stt`):
   `____Trunks/` (Tube, _Old, _Split, _Tall, Several), `___Branches/` (__Big,
   __Little, __Twigs, __Bifurcating, _Tubes), `___Leaves/` (_Scattered,
   __Alternating, __Opposite, __Whorled), plus Vine, Frond, Roots, Knot, Cap.
3. `edit_graph` with `add` operations, each with a `parent_id`, builds the
   hierarchy. Add materials and assign them in the same call.
4. `inspect_properties` with a `query` finds the properties to tune; change
   them with `set_property` and `set_curve`.

For a stylized tree, make the inputs first: `create_texture` paints bark
(`streaks`) and leaf blades (`gradient`), and `create_leaf_mesh` writes a
rosette of leaf-shaped polygons, so no opacity texture is needed. Then
`add_mesh` embeds the OBJ, `add_material_set` mixes light and dark leaf
materials, and `set_material` + `set_mesh` put them on the leaf generator.

```json
[
  {"op": "add_material", "name": "Bark", "color_texture": "C:/tex/bark.png",
   "normal_texture": "C:/tex/bark_n.png"},
  {"op": "add_material", "name": "Leaf", "two_sided": true,
   "color_texture": "C:/tex/leaf.png", "opacity_texture": "C:/tex/leaf_a.png"},
  {"op": "add", "template_path": ".../____Trunks/_Old.stt", "node_id": "trunk",
   "parent_id": "Tree", "name": "Trunk"},
  {"op": "add", "template_path": ".../___Branches/__Big.stt", "node_id": "big",
   "parent_id": "trunk", "name": "Big branches"},
  {"op": "add", "template_path": ".../___Leaves/_Scattered.stt",
   "parent_id": "big", "name": "Leaves"},
  {"op": "set_material", "node_id": "trunk", "material": "Bark"},
  {"op": "set_material", "node_id": "big", "material": "Bark"},
  {"op": "set_material", "node_id": "Leaves", "material": "Leaf"}
]
```

## Addressing generators

Every reference (`node_id`, `parent_id`, `source_id`, `target_id`) accepts the
generator ID, its **name** when exactly one generator has it, or an alias.
A `node_id` given to `add` (or `new_id` to `duplicate`) is an **alias** for the
rest of that call only; the generator always receives a real GUID, returned in
the receipt. Give each generator a unique `name` so later calls can use it.
Do not invent IDs: the Modeler collapses every non-GUID ID into one on save.

## Operations

| op | fields |
| --- | --- |
| `add` | `template_path`, optional `template_node_id`, `node_id` (alias), `name`, `parent_id` |
| `duplicate` | `node_id`, optional `new_id` (alias), `name`, `parent_id`; descendants are not copied |
| `remove` | `node_id`, `cascade: true` to remove descendants too |
| `connect` / `disconnect` | `source_id`, `target_id` |
| `rename` | `node_id`, `name` |
| `set_hidden` | `node_id`, `hidden` |
| `set_property` | `node_id`, `name`, `value`, optional `component` (default `Value`) |
| `set_curve` | `node_id`, `name`, `points: [[x, y], ...]` with x rising within 0..1, optional `component` (default `ProfileSpline`) |
| `add_material` | `name`, optional `color` `[r, g, b]` 0..1, `two_sided`, and textures: `color_texture`, `opacity_texture`, `normal_texture`, `gloss_texture`, `specular_texture`, `metallic_texture`, `subsurface_texture`, `subsurface_amount_texture`, `ao_texture`, `height_texture` |
| `add_material_set` | `name`, `members`: 2..16 material names or `{"material", "weight"}`; each leaf or branch gets one member at random by weight |
| `set_material` | `node_id`, `material` (name or ID, a set included), optional `slot` (default 0), `group` |
| `add_mesh` | `name`, `path` to an OBJ (triangles, quads or polygons; UVs used, normals optional); the geometry is stored in the project |
| `set_mesh` | `node_id` of a leaf or frond generator, `mesh` (name or ID; `-10` restores the material's own mesh), optional `slot` |
| `set_view` | the camera the project opens with: `azimuth` (compass degrees, 0 = +X, 90 = +Y), `elevation` degrees, `distance`, `target [x, y, z]`; optional `background` (`"sky"` or `[r, g, b]`), `overlays` (false hides grid, ground, the ground-shadow disc, the wind fan icon, labels and the stats overlay), `ambient` and `sun` light intensity, `projection` (`perspective`, or the orthographic `front` (screen right = +X), `side` (screen right = +Y) and `top` views, which frame the tree themselves). Needs a project the Modeler has saved or the Blank template |

| `draw_spine` | an exact branch shape: `points` (world `[x, y, z]`, base to tip) drawn into the single node of `node_id` with its measured `frame` and `start` (from `measure_spine_frames`), or `probe: true` to draw the measuring curve. Needs a Modeler-saved project with exactly one node for the generator |

A whole call is applied or nothing is. `edit_graph` writes a new file and
never touches its source; `live_apply` takes the same operations and edits the
open project in place.

## Properties worth knowing

A branch generator has about 380 properties; the name says what it does.
Search instead of dumping: `inspect_properties(..., query="spine length")`.

| Goal | Property (branch generators) |
| --- | --- |
| Length | `Spine:Length:Absolute`, `Spine:Length:+ % of parent` |
| Thickness | `Skin:Radius:Absolute`, `Skin:Radius:+ % of parent` |
| How many children | `Generation:Frequency`, and the group named by `Generation:Mode` |
| Where along the parent | `Generation:First`, `Generation:Last` |
| Angle from the parent | `Spine:Orientation:Start angle` |
| Droop or lift | `Spine:Shape:Gravity` |
| Twist, wobble | `Spine:Shape:Twist`, `Spine:Noise:Early:Amount`, `Spine:Noise:Late:Amount` |
| Variation between runs | `Random Seeds:Generation` |
| Leaf size | `Leaves:Size` (leaf generators) |

Most numeric properties carry two curves. `ProfileSpline` shapes the value
along the generator's own length (a trunk `Skin:Radius:Absolute` profile of
`[[0, 1], [0.12, 0.6], [1, 0.3]]` flares the base and tapers the top).
`CompoundParentSpline/Spline` varies it by position along the parent. A
`Variance` component, where present, randomizes the value.

## Meshes belong to materials

The Modeler only lets a generator use a mesh that its material lists, and
silently falls back to a flat card otherwise. `set_mesh` and `set_material`
keep that list in step, so give the slot its material and its mesh with these
two operations rather than with `set_property`. When the material is a set, the
generator cannot name a mesh at all: the mesh becomes the primary mesh of every
member and the generator's value stays `-10`.

A mesh should grow from the origin along +Y, the way a leaf leaves its twig;
`Leaves:Size` scales it. `create_leaf_mesh` follows that convention. The
mesh's +Z is the leaf's face: `Local Orientation:Sky influence` turns +Z
towards the sky and `Local Orientation:Face` turns it outward from the tree.
A rosette built around +Z with `Face` at 1 shows its star to a camera looking
at that side of the crown; one built around +Y is seen edge-on from the side.

## Looking at the result

`set_view` stores the camera in the project, so the next `live_open` or
`live_apply` shows the tree from that angle (screen right is compass
`azimuth + 90`). Write one copy per view to compare front and side. After
`live_save`, `inspect_nodes` reports where every generated branch and leaf
starts, which tells you where a limb really went and where to aim the camera.

To start from a reference drawing, `analyze_reference` reads it: the trunk's
foot, centreline and width profile up to the fork (measured from the bark, not
guessed), the light leaf clusters, the colours, and with a front and a side view
a draft skeleton (origin, scale, trunk paired by height, clusters paired by
height). Trace the limbs yourself in both views and check the cluster pairing:
heights alone can pair the wrong clusters. Use the colours for `create_texture`
`leaf`/`ridges`. `trunk_grooves` shows how the trunk twists: match it with the
trunk's `UV Mapping:U:Twist:Amount` and `Displacement:Shape:Twist`, then compare
the render's grooves (`compare_to_reference`). Measure, do not assume the
direction: the reference tree twisted the opposite way to the first guess.

To match a reference drawing, capture the Modeler in the `front` orthographic
view (and the side, see below), then `compare_to_reference` with one entry per
view: it aligns render and reference at the trunk's foot and height and returns
IoU, extents, trunk widths and colour medians plus an overlay, a difference map
and a side-by-side strip. Look at the images too: colour and texture changes
barely move IoU. Needs the `[compare]` extra (Pillow, numpy).

## Exact branch shapes (hand-drawn spines)

To make a branch follow a given curve (for example one traced from a front and
a side drawing), draw its spine instead of tuning gravity and angles. The
Modeler draws a spine in the node's start frame, which comes from the parent
and is not stored reliably, so measure it first:

1. Give each branch its own generator with `Generation:Mode` 3,
   `Generation:Absolute:Number` 1 and `Generation:First`/`Last` = where it
   starts on the parent (0..1). Turn off what bends a drawn spine:
   `Forces:Allow forces` false, `Spine:Noise:*:Amount` 0, `Spine:Shape:Gravity` 0
   (and `Spine:Droop:Enabled` false where present).
2. Under each branch to measure, add a leaf generator named
   `Probe <branch name>` (Mode 3, Number 40, First 0, Last 1, small `Leaves:Size`).
3. Save from the Modeler so the nodes exist (`live_save`), then
   `draw_spine` with `probe: true` on each branch, reload and save again.
4. `measure_spine_frames` with the branch names returns each `start` and `frame`
   (fit error below ~0.1 is good). Remove the probe generators.
5. `draw_spine` with the real `points`, `start` and `frame`, then reload.

Measure parents before children: a child's frame depends on its parent's final
spine, so draw the trunk, then measure and draw the limbs, then their twigs.
Changing only skin, leaves or materials keeps the frames valid. Keep curve ends
above the ground (z > 0), because a spine that ends below it breaks. Roots work as
separate drawn branches that start inside the trunk. Rotating only the trunk's
drawn control points about its vertical axis turns the whole tree, which is a
way to show the side in the `front` orthographic view (the `side` view frames
the tree too low).

## Limits

- Give every generator one parent. A generator linked to several parent
  generators only grows on one of them in the Modeler (it kept one parent per
  level in a Modeler-saved project), and `Generation:Absolute:Number` is per
  parent branch of that one generator. Add one child generator per parent.
- `Generation:Shared:Rotation` turns a child around its parent in the
  parent's own frame, so it is not a world compass direction: rotating,
  leaning or re-seeding the parent moves every child. To aim a limb, save the
  project from the Modeler (`live_save`), read where its nodes ended up with
  `inspect_nodes`, then calibrate.
- Texture and OBJ paths must exist; relative ones resolve against the source
  project. Textures stay external files, meshes are copied into the project.
- A generator has one material slot here; use a material set to mix materials.
  Texture-derived cutouts, mesh LODs and anchors are not written.
- SPM/STT XML versions 5 and 8 are an observed format, not a published SDK.
  File readback proves structure only; geometry exists once a Modeler has
  loaded the file. Verified with Modeler 10.2.0.
