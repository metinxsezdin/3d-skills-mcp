# Live Designer findings

Observed with Substance 3D Designer 16.0.5 (embedded Python 3.13.9) on Windows 11,
driving the embedded MCP server from outside. Read this before automating Designer.

## Running Designer unattended

- **Designer is single-instance per user.** A second launch finds the running instance
  over IPC (`[IPC] Found instance PID: …` in `%LOCALAPPDATA%/Adobe/Adobe Substance 3D
  Designer/16.0/log.txt`), hands it its arguments and exits. A Designer started without
  the adapter therefore blocks the adapter's launcher. `tools/hidden_designer.py start`
  refuses to start while another instance runs instead of waiting for nothing.
- **Hidden desktop.** `tools/hidden_designer.py` starts Designer through the receipted
  launcher on a separate, never-shown Windows desktop, so no window can appear on the
  user's screen or take focus. Startup to a registered MCP service takes about 9 s.
- **Window capture across desktops.** `GetWindowRect` and `PrintWindow` return nothing for
  a window on another desktop. Capture from a thread attached with `SetThreadDesktop`
  (`hidden_designer.py screenshot`).
- **Editable installs.** `PYTHONPATH` does not process `.pth` files, so a
  `pip install -e` adapter is invisible through site-packages alone and the plugin fails
  with `ModuleNotFoundError`. The launcher now adds the adapter's source root.
- **Bytecode cache.** Designer writes `__pycache__/*.pyc` into the plugin payload when it
  imports the plugin. The receipt check ignores bytecode caches.
- **Upgrade without a running Designer** rolls back, because verification needs a live
  ping. `uninstall` + `install` keeps the files and reports `partial` until Designer runs.

## MCP sessions

- Skills load per MCP session. `tools/mcp_call.py --load <skill>` loads them in the
  same session as the call. Tool names in `tools/list` are bare (`create_graph`).
- Long tools return a job (`core_poll`); `mcp_call.py` polls `jobs_get_status` until a
  terminal state.
- `dcc_admin__reload_skills` picks up edited skill scripts without restarting Designer.

## SD API pitfalls

- **`APIException` derives from `BaseException`, not `Exception`.** `except Exception`
  does not catch SDK errors; the job ends as "interrupted" with no traceback. Catch
  `sd.api.apiexception.APIException` explicitly.
- **`$outputsize` of a new graph is relative to its parent.** Setting log2 sizes without
  first calling `setPropertyInheritanceMethod(prop, SDPropertyInheritanceMethod.Absolute)`
  adds them to the parent size, clamped at 8192 px (`resolution=512` gave 8192×8192).
- **Enum inputs.** Atomic-node enums (e.g. `blend.blendingmode`) need an `SDValueEnum`;
  `SDValueInt` raises `InvalidType`. Enums declared inside a library package (e.g.
  `gradient_linear_1.rotation`) are not registered globally (`sFromValueId` raises
  `ItemNotFound`); those inputs take the enumerator's integer value as `SDValueInt`.
  Choose the value class from `prop.getType()`.
- There is no atomic `invert`; `levels` with `leveloutlow = 1`, `levelouthigh = 0` is 1 − x.
- `perlin_noise` is shipped as `perlin_noise_1.sbs` / `perlin_noise_2.sbs`;
  `directionalwarp` is an atomic node, not a library package.
- **Sawtooth seams.** `gradient_linear_1` anti-aliases its 1 → 0 wrap, so the wrap pixel
  is about 0.5. A gradient map that sends 0.5 to a bright value leaves a one-pixel bright
  line at every wrap. Use the triangle wave `gradient_linear_2` (0 → 1 → 0) for shapes
  that must be continuous.
- **`gradient_linear_2` is not a triangle wave** but the parabola 1 − (2u − 1)², measured
  exactly (exponent 2.0 at every sample). For a linear |2u − 1| map the sawtooth
  `gradient_linear_1` through keys (0 → 1, 0.5 → 0, 1 → 1); with Tiling 1 its wrap sits on
  the image edge, where both ends map to the same value.
- `gradient_linear_1` unrotated runs 1 at row 0 to 0 at the bottom row (v up).
- `blend` mode 8 (Divide) gives destination / source, clamped to 1.
- `emboss` saturates fast (shadow to black at intensity 2+) and is hard to calibrate;
  a gradient map over `height` mixed with the normal's x component gives measurable,
  painted light and shadow on ridge flanks.

## Matching a reference (stylized bark for SpeedTree)

- Palette: luminance-percentile classes of the reference bark (2-12, 20-35, 45-55,
  70-82, 93-99 %), class medians as colours. Tone positions: the same percentiles of the
  shade map, so each colour covers the reference's share of pixels.
- Close the loop on the render, not on the texture: compare the same classes in the
  SpeedTree screenshots and scale each palette colour by want/got. The renderer adds
  contrast of its own (the first texture-only calibration rendered 1.4–1.9× too dark in
  the grooves and 1.25× too bright in the highlights).
- Do not chase the groove class: much of its darkness is geometry shadow the texture
  cannot remove. Correcting it made the groove colour brighter than the dark class and
  pushed the mid tones 10 % too bright.

## Leaves

- `create_stylized_leaves` reproduces `dcc_mcp_speedtree.textures._leaf` in a node graph
  (mean colour difference 0.86/255 at the same base colour), so leaf meshes and textures
  share one outline (`LEAF_PROFILE`). Its normal omits the faint chevron veins.
- Palette work on bark: the render's shading pulls the dark class down and the mid class
  up, so per-class gains drive them apart. Keep the palette monotonic in luminance and put
  dark and mid close together (round sd4: mid 3 %, ridge and highlight within 2 %).

## Trunk height (displacement)

- `directionalwarp` shifts by `intensity` / 256 tile widths times its intensity map
  (measured: sway curve correlation 0.998, RMS error 2 px at 1024). A map in 0..1 only
  shifts one way, so a centred sway uses `intensity` 512 and the map at 0.5 ± w/2: the
  shift is 1 ± w tile widths, i.e. ± w around the unshifted pattern. Build that graph in
  16 bits; 8 bits quantise the map to steps of about 8 px.
- Mixing detail into a height map with a copy blend lifts the deepest point to m × detail
  (the lobe crevice sat at 0.09–0.15). Multiply by `levels(detail, out_low = 1 − m)`
  instead to keep it at 0.
- `blur` intensity is in 1/256 tile widths: at 1024 px, intensity 2 fits a box of half-width
  7 px and 6 fits 23 px. The blur wraps in V too, so blur before a twist or a fade that
  breaks V tiling, while everything is still periodic in v.
- The bark grooves are a few pixels wide. Displacement sampled at vertices aliases them,
  so blur the detail on its own before mixing it in.
- A normal map amplifies derivatives: the sway and width curves are piecewise linear in v,
  so their slope steps every few rows. At intensity 75 (sd4's 6 ÷ an 8 % ridge share)
  those steps became horizontal bands; normalising the lobe and the bark height at equal
  weight with intensity 12 removed them (green row-mean std 15.7 → 0.8; sd4 0.3).
