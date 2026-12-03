"""Build a soft trunk-lobe height map in Designer for geometric displacement.

One broad lobe across U per tile: a wide rounded crown falling into a narrower crevice
at u = 0 / 1, h(u) = ((1 - cos 2 pi u) / 2) ** crown_exponent. The map tiles in U. Along
V (row 0 = v 1 = top) it can carry:

- a twist: phase = u + twist * v, so the crevice drifts by -twist tiles from foot to top;
- a gentle sway, a crevice width that varies, and a soft secondary undulation;
- the stylized bark's ridges (same graph and seed as create_stylized_bark), multiplied in
  as lobe * (1 - m + m * ridge) so the crevice stays at its lowest value;
- a contrast fade: per (v, contrast) keys the map eases towards ``fade_to``.

Everything V-dependent before the twist is periodic in v, so the blur (which wraps) never
mixes the foot with the top; the twist and the fade only act per row.
"""

from __future__ import annotations

import importlib.util
import math
import traceback
from pathlib import Path

from dcc_mcp_core.skill import skill_entry, skill_error, skill_success

BARK_SCRIPT = Path(__file__).with_name("create_stylized_bark.py")


def lobe_profile(p: float, exponent: float) -> float:
    """Lobe height over the parabola p = 1 - (2u - 1)^2 that gradient_linear_2 gives.

    |2u - 1| = sqrt(1 - p); h = ((1 + cos(pi |2u - 1|)) / 2) ** exponent, i.e.
    ((1 - cos 2 pi u) / 2) ** exponent: 0 in the crevice (u = 0, 1), 1 on the crown.
    """
    a = math.sqrt(max(0.0, 1.0 - p))
    return ((1.0 + math.cos(math.pi * a)) / 2.0) ** exponent


def wander_curve(x: float, phase: float) -> float:
    """Periodic sway in -1..1 along v: one slow wave plus a weaker second harmonic."""

    def raw(y: float) -> float:
        return 0.75 * math.sin(2 * math.pi * y + phase) + 0.25 * math.sin(4 * math.pi * y + 2.1 * phase + 1.0)

    peak = max(abs(raw(i / 512)) for i in range(512))
    return raw(x) / peak


def fade_contrast(v: float, keys) -> float:
    """Contrast at v from (v, contrast) keys, eased (smoothstep) between keys."""
    if not keys:
        return 1.0
    if v <= keys[0][0]:
        return keys[0][1]
    for (v0, c0), (v1, c1) in zip(keys, keys[1:]):
        if v <= v1:
            t = (v - v0) / (v1 - v0) if v1 > v0 else 1.0
            return c0 + (c1 - c0) * t * t * (3 - 2 * t)
    return keys[-1][1]


def _fade_keys(value) -> list:
    keys = sorted((float(v), float(c)) for v, c in (value or []))
    if any(not 0 <= v <= 1 or not 0 <= c <= 1 for v, c in keys):
        raise ValueError("fade keys must be [v, contrast] pairs within 0..1")
    return keys


def _ridge_keys(groove_width: float):
    spec = importlib.util.spec_from_file_location("_stylized_bark", BARK_SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.ridge_profile_keys(groove_width)


@skill_entry
def main(
    package_path: str,
    output_dir: str,
    resolution: int = 1024,
    crown_exponent: float = 0.6,
    width_variation: float = 0.0,
    twist: float = 0.0,
    wander: float = 0.05,
    undulation: float = 0.0,
    softness_px: float = 6.0,
    ridge_mix: float = 0.15,
    ridge_strands: int = 6,
    ridge_groove_width: float = 0.35,
    ridge_waviness: float = 0.06,
    ridge_softness_px: float = 30.0,
    fade=None,
    fade_to: float = 0.5,
    out_low: float = 0.0,
    out_high: float = 1.0,
    seed: int = 0,
    file_name: str = "trunk_height",
    **_kwargs,
):
    try:
        size = int(resolution)
        if size not in {256, 512, 1024, 2048}:
            raise ValueError("resolution must be 256, 512, 1024 or 2048")
        if not 0.1 <= float(crown_exponent) <= 4:
            raise ValueError("crown_exponent must lie in 0.1..4")
        if not 0 <= float(width_variation) <= 0.8:
            raise ValueError("width_variation must lie in 0..0.8")
        if not -4 <= float(twist) <= 4:
            raise ValueError("twist must lie in -4..4 tiles")
        if not 0 <= float(wander) <= 0.25:
            raise ValueError("wander must lie in 0..0.25 (fraction of the tile width)")
        if not 0 <= float(undulation) <= 0.5:
            raise ValueError("undulation must lie in 0..0.5")
        if not 0 <= float(softness_px) <= 128 or not 0 <= float(ridge_softness_px) <= 128:
            raise ValueError("softness_px and ridge_softness_px must lie in 0..128")
        if not 0 <= float(ridge_mix) <= 1:
            raise ValueError("ridge_mix must lie in 0..1")
        if not 1 <= int(ridge_strands) <= 32:
            raise ValueError("ridge_strands must lie in 1..32")
        if not (0 <= float(out_low) < float(out_high) <= 1) or not 0 <= float(fade_to) <= 1:
            raise ValueError("need 0 <= out_low < out_high <= 1 and fade_to within 0..1")
        fade_keys = _fade_keys(fade)
        if not file_name.replace("_", "").replace("-", "").isalnum():
            raise ValueError("file_name may only contain letters, digits, '_' and '-'")
    except (TypeError, ValueError) as exc:
        return skill_error("Invalid trunk height parameters", str(exc))

    package_file = Path(package_path).expanduser().resolve()
    if package_file.suffix.casefold() != ".sbs":
        return skill_error("package_path must end with .sbs", "INVALID_PACKAGE_EXTENSION")
    texture_dir = Path(output_dir).expanduser().resolve()
    package_file.parent.mkdir(parents=True, exist_ok=True)
    texture_dir.mkdir(parents=True, exist_ok=True)

    from sd.api.apiexception import APIException  # derives from BaseException

    settings = {
        "size": size,
        "exponent": float(crown_exponent),
        "width_variation": float(width_variation),
        "twist": float(twist),
        "wander": float(wander),
        "undulation": float(undulation),
        "softness_px": float(softness_px),
        "ridge_mix": float(ridge_mix),
        "ridge_strands": int(ridge_strands),
        "ridge_groove_width": float(ridge_groove_width),
        "ridge_waviness": float(ridge_waviness),
        "ridge_softness_px": float(ridge_softness_px),
        "fade": fade_keys,
        "fade_to": float(fade_to),
        "out_low": float(out_low),
        "out_high": float(out_high),
        "seed": int(seed),
    }
    try:
        files = _build(package_file, texture_dir, file_name, settings)
    except LookupError as exc:
        return skill_error("Designer node is unavailable", str(exc))
    except (Exception, APIException):  # noqa: BLE001 - SDK errors carry no location; return one
        return skill_error("Building the trunk height graph failed", traceback.format_exc(limit=6))
    return skill_success(
        "Created and rendered the trunk height map", package_path=str(package_file), texture_files=files
    )


def _build(package_file, texture_dir, name, s):
    from dcc_mcp_substance3d_designer.stylized_graph import BLEND_COPY, BLEND_MULTIPLY, GraphBuilder

    g = GraphBuilder("trunk_height", s["size"], s["size"], bits16=True)
    seed = s["seed"]
    # Designer's blur intensity is in 1/256 tile widths (a box of about that half-width).
    px_to_blur = 256.0 / s["size"]

    def blur(src, px, column, row):
        node = g.atomic("blur", column, row)
        g.connect(src, node, "input1")
        g.set(node, intensity=px * px_to_blur)
        return node

    def shift(src, offset_of_v, span, column, row):
        """Shift each row by offset_of_v(v) tile widths towards -u (|offset| <= span).

        A directional warp moves content by intensity / 256 widths times its map, towards
        -u. With intensity 512 * n and the map at 0.5 + offset / (2n) the shift is
        n + offset widths, i.e. offset, for |offset| < n.
        """
        n = max(1, math.ceil(span + 0.01))
        warp = g.atomic("directionalwarp", column, row)
        amount = g.curve(v, lambda x: 0.5 + offset_of_v(x) / (2 * n), samples=129, column=column - 1, row=row + 1)
        g.connect(src, warp, "input1")
        g.connect(amount, warp, "inputintensity")
        g.set(warp, intensity=512.0 * n, warpangle=0.0)
        return warp

    # v = 1 at row 0 (top), 0 at the bottom row (foot); gradient_linear_1 runs that way.
    v = g.library("gradient_linear_1", 0, 8)
    g.set(v, Tiling=1)

    # Lobe across u from the parabola p = 1 - (2u - 1)^2 (no wrap pixel; crevice on the edge).
    parabola = g.library("gradient_linear_2", 0, 0)
    g.set(parabola, Tiling=1)
    g.quarter_turn(parabola)
    exponent = s["exponent"]
    lobe = g.curve(parabola, lambda p: lobe_profile(p, exponent), samples=65, column=1, row=0)
    if s["width_variation"] > 0:
        # Crevice width wanders along v: blend a sharper and a blunter lobe (periodic in v).
        k = s["width_variation"]
        sharp = g.curve(parabola, lambda p: lobe_profile(p, exponent * (1 - k)), samples=65, column=1, row=1)
        blunt = g.curve(parabola, lambda p: lobe_profile(p, exponent * (1 + k)), samples=65, column=1, row=2)
        mix = g.curve(v, lambda x: 0.5 + 0.5 * wander_curve(x, 1.7 + seed), samples=65, column=1, row=3)
        lobe = g.blend(blunt, sharp, BLEND_COPY, opacity=mix, column=2, row=1)
    height = lobe

    if s["undulation"] > 0:
        # A soft secondary undulation: two shallow dips per lobe, off centre, swaying.
        twin = g.library("gradient_linear_2", 0, 4)
        g.set(twin, Tiling=2)
        g.quarter_turn(twin)
        dips = g.curve(twin, lambda p: math.sqrt(max(p, 0.0)), samples=33, column=1, row=4)
        dips = shift(dips, lambda x: 0.22 + 0.08 * wander_curve(x, 2.9 + seed), 0.3, 2, 4)
        dips = g.levels(dips, out_low=1.0 - s["undulation"], out_high=1.0, column=3, row=4)
        height = g.blend(dips, height, BLEND_MULTIPLY, column=4, row=2)

    if s["ridge_mix"] > 0:
        # The stylized bark's flat ridge height: same nodes and seed as create_stylized_bark.
        ridge_src = g.library("gradient_linear_2", 0, 6)
        g.set(ridge_src, Tiling=s["ridge_strands"])
        g.quarter_turn(ridge_src)
        ridges = g.gradient_map(ridge_src, _ridge_keys(s["ridge_groove_width"]), 1, 6)
        noise = g.library("perlin_noise_1", 0, 7)
        g.set(noise, **{"$randomseed": seed})
        ridge = g.atomic("directionalwarp", 2, 6)
        g.connect(ridges, ridge, "input1")
        g.connect(noise, ridge, "inputintensity")
        g.set(ridge, intensity=s["ridge_waviness"] * 256.0, warpangle=0.0)
        if s["ridge_softness_px"] > 0:
            # Grooves a few pixels wide alias when displaced only at vertices: round them.
            ridge = blur(ridge, s["ridge_softness_px"], 3, 6)
        # Multiply, not mix: a mix would lift the crevice floor to m * ridge.
        ridge = g.levels(ridge, out_low=1.0 - s["ridge_mix"], out_high=1.0, column=4, row=6)
        height = g.blend(ridge, height, BLEND_MULTIPLY, column=5, row=2)

    if s["softness_px"] > 0:
        height = blur(height, s["softness_px"], 6, 2)

    twist, wander = s["twist"], s["wander"]
    if twist or wander:
        # phase = u + twist * v: content moves towards -u by twist * v (+ the sway).
        height = shift(height, lambda x: twist * x + wander * wander_curve(x, 0.3 + seed), abs(twist) + wander, 8, 2)

    height = g.levels(height, out_low=s["out_low"], out_high=s["out_high"], column=9, row=2)
    if s["fade"]:
        # Ease towards fade_to: out = fade_to + contrast(v) * (height - fade_to).
        flat = g.levels(height, out_low=s["fade_to"], out_high=s["fade_to"], column=10, row=3)
        keys = s["fade"]
        towards = g.curve(v, lambda x: 1.0 - fade_contrast(x, keys), samples=129, column=10, row=4)
        height = g.blend(flat, height, BLEND_COPY, opacity=towards, column=11, row=2)

    g.output(name, height, "height", channels="L", color_space="Raw")
    return g.compute_and_save(package_file, texture_dir, "")


if __name__ == "__main__":
    from dcc_mcp_core.skill import run_main

    run_main(main)
