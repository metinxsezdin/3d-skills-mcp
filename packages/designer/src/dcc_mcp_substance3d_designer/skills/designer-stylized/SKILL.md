---
name: designer-stylized
description: >-
  Domain skill - build stylized (hand-painted look) tileable materials as editable
  Substance 3D Designer graphs and render their PBR maps, e.g. painted tree bark for
  SpeedTree or game assets.
license: MIT
compatibility: "Substance 3D Designer 12.1+; dcc-mcp-core 0.20.15+"
allowed-tools: Python
metadata:
  dcc-mcp:
    dcc: substance3d_designer
    version: "0.9.0" # x-release-please-version
    layer: domain
    stage: authoring
    search-hint: "substance designer stylized painted bark tree trunk tileable texture speedtree"
    tags: "substance,designer,stylized,painted,bark,tree,tileable,speedtree"
    tools: tools.yaml
---

# Designer Stylized

`create_stylized_bark` builds a procedural graph of vertical, wavy bark ridges with
painted light on one flank, shadow on the other, and fine fibres. Every map tiles in
both directions.

Graph: a `gradient_linear_2` triangle wave (no wrap seam) shaped into a ridge profile →
horizontal `directionalwarp` driven by `perlin_noise_1` → height (× fibres) → `normal`
and `ambient_occlusion_2`. Colour is a five-key gradient map over a shade value that
mixes the fibre-free height with how much each flank faces the light (normal x).

Match a reference by measurement, not by eye:

1. Take the bark pixels of the reference and split them into luminance-percentile
   classes 2-12, 20-35, 45-55, 70-82 and 93-99 %. Their median colours are the
   `palette` (multiply by your renderer's lighting compensation if it has one).
2. Render once, then set `tone_positions` to the 7/27/50/76/96th percentiles of the
   returned Shade map and render again. Each palette colour then covers the same share
   of pixels as in the reference.

`normal_format` is `opengl` (SpeedTree, Unity, Blender) or `directx` (Unreal).

## create_trunk_height

`create_trunk_height` renders one soft grayscale height map for geometric displacement of
a trunk: one broad lobe across U per tile, h(u) = ((1 - cos 2πu) / 2) ** `crown_exponent`
(wide crown, narrower crevice at u = 0 / 1). It always tiles in U; set how many lobes go
round the trunk with the displacement's U scale in SpeedTree.

Along V (row 0 = v 1 = top) it can carry a `twist` (phase = u + twist·v, for a map fitted
to the trunk once from foot to top), a `wander` sway, a varying crevice width
(`width_variation`), a soft secondary `undulation`, and a contrast `fade` given as
[v, contrast] keys that eases the map towards `fade_to`. `out_low` / `out_high` set the
crevice and crown values. `ridge_mix` multiplies in the stylized bark's ridges (same nodes
and seed as `create_stylized_bark`), softened by `ridge_softness_px`; the crevice stays
lowest. Displacement is sampled only at vertices, so keep the map soft (`softness_px`).
