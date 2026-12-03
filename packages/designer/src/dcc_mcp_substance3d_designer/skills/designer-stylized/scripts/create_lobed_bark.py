"""Build a matched lobed-bark set in Designer: colour, OpenGL normal and soft height.

All three maps share one layout and tile in U and V. One broad lobe across U (crevice at
u = 0 / 1, h(u) = ((1 - cos 2 pi u) / 2) ** crown_exponent) carries the stylized bark
(the create_stylized_bark graph: ridges, fibres, palette at tone positions). The colour
paints the lobe: a darker crevice band, a highlight on the lit flank of the crown and a
slightly darker opposite flank. The height is for displacement (soft); the normal comes
from the crisp bark height plus the lobe.
"""

from __future__ import annotations

import importlib.util
import math
import traceback
from pathlib import Path

from dcc_mcp_core.skill import skill_entry, skill_error, skill_success

HERE = Path(__file__).parent

# Round "sd4": the stylized bark calibrated against the reference through SpeedTree renders.
SD4_PALETTE = (
    (0.4131, 0.2775, 0.1746),
    (0.4238, 0.2886, 0.1811),
    (0.4324, 0.2945, 0.1848),
    (0.5434, 0.3785, 0.2368),
    (0.6457, 0.5021, 0.3313),
)
SD4_TONE_POSITIONS = (0.3751, 0.6584, 0.7317, 0.7467, 0.7509)
# Normal intensity for the lobe slope and the red range it gives on the steepest flank.
LOBE_SLOPE_INTENSITY = 30.0
LOBE_SLOPE_SPAN = 0.2  # measured: red p1..p99 = 0.31..0.69 at intensity 30


def _sibling(name: str):
    spec = importlib.util.spec_from_file_location(f"_stylized_{name}", HERE / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def smoothstep(x: float) -> float:
    x = min(max(x, 0.0), 1.0)
    return x * x * (3 - 2 * x)


@skill_entry
def main(
    package_path: str,
    output_dir: str,
    resolution: int = 1024,
    file_prefix: str = "bark_lobed",
    crown_exponent: float = 0.6,
    width_variation: float = 0.35,
    wander: float = 0.02,
    undulation: float = 0.06,
    strands: int = 4,
    fibres_per_strand: int = 5,
    waviness: float = 0.06,
    groove_width: float = 0.35,
    palette=SD4_PALETTE,
    tone_positions=SD4_TONE_POSITIONS,
    light_mix: float = 0.5,
    crevice_dark: float = 0.45,
    crevice_width: float = 0.4,
    highlight: float = 0.45,
    shadow: float = 0.15,
    light_side: str = "left",
    height_ridge_mix: float = 0.08,
    height_ridge_softness_px: float = 16.0,
    height_softness_px: float = 6.0,
    normal_intensity: float = 6.0,
    seed: int = 0,
    debug: bool = False,
    **_kwargs,
):
    try:
        size = int(resolution)
        if size not in {256, 512, 1024, 2048}:
            raise ValueError("resolution must be 256, 512, 1024 or 2048")
        if not file_prefix.replace("_", "").replace("-", "").isalnum():
            raise ValueError("file_prefix may only contain letters, digits, '_' and '-'")
        colours = [tuple(float(c) for c in rgb) for rgb in palette]
        positions = [float(p) for p in tone_positions]
        if len(colours) != 5 or any(len(c) != 3 or not all(0 <= x <= 1 for x in c) for c in colours):
            raise ValueError("palette must list five RGB triples in 0..1")
        if len(positions) != 5 or positions != sorted(positions) or not all(0 <= p <= 1 for p in positions):
            raise ValueError("tone_positions must be five increasing values in 0..1")
        if light_side not in {"left", "right"}:
            raise ValueError("light_side must be left or right")
        checks = {
            "crown_exponent": (crown_exponent, 0.1, 4),
            "width_variation": (width_variation, 0, 0.8),
            "wander": (wander, 0, 0.25),
            "undulation": (undulation, 0, 0.5),
            "waviness": (waviness, 0, 1),
            "groove_width": (groove_width, 0.02, 0.5),
            "light_mix": (light_mix, 0, 1),
            "crevice_dark": (crevice_dark, 0, 1),
            "crevice_width": (crevice_width, 0.02, 1),
            "highlight": (highlight, 0, 1),
            "shadow": (shadow, 0, 1),
            "height_ridge_mix": (height_ridge_mix, 0, 1),
            "height_ridge_softness_px": (height_ridge_softness_px, 0, 128),
            "height_softness_px": (height_softness_px, 0, 128),
            "normal_intensity": (normal_intensity, 0, 50),
        }
        for label, (value, low, high) in checks.items():
            if not low <= float(value) <= high:
                raise ValueError(f"{label} must lie in {low}..{high}")
        if not 1 <= int(strands) <= 32 or not 0 <= int(fibres_per_strand) <= 16:
            raise ValueError("strands must lie in 1..32 and fibres_per_strand in 0..16")
    except (TypeError, ValueError) as exc:
        return skill_error("Invalid lobed bark parameters", str(exc))

    package_file = Path(package_path).expanduser().resolve()
    if package_file.suffix.casefold() != ".sbs":
        return skill_error("package_path must end with .sbs", "INVALID_PACKAGE_EXTENSION")
    texture_dir = Path(output_dir).expanduser().resolve()
    package_file.parent.mkdir(parents=True, exist_ok=True)
    texture_dir.mkdir(parents=True, exist_ok=True)

    from sd.api.apiexception import APIException  # derives from BaseException

    s = {
        "size": size,
        "prefix": file_prefix,
        "exponent": float(crown_exponent),
        "width_variation": float(width_variation),
        "wander": float(wander),
        "undulation": float(undulation),
        "strands": int(strands),
        "fibres": int(fibres_per_strand),
        "waviness": float(waviness),
        "groove_width": float(groove_width),
        "palette": colours,
        "positions": positions,
        "light_mix": float(light_mix),
        "crevice_dark": float(crevice_dark),
        "crevice_width": float(crevice_width),
        "highlight": float(highlight),
        "shadow": float(shadow),
        "light_left": light_side == "left",
        "height_ridge_mix": float(height_ridge_mix),
        "height_ridge_softness_px": float(height_ridge_softness_px),
        "height_softness_px": float(height_softness_px),
        "normal_intensity": float(normal_intensity),
        "seed": int(seed),
        "debug": bool(debug),
    }
    try:
        files = _build(package_file, texture_dir, s)
    except LookupError as exc:
        return skill_error("Designer node is unavailable", str(exc))
    except (Exception, APIException):  # noqa: BLE001 - SDK errors carry no location; return one
        return skill_error("Building the lobed bark graph failed", traceback.format_exc(limit=6))
    return skill_success("Created and rendered the lobed bark set", package_path=str(package_file), texture_files=files)


def _build(package_file, texture_dir, s):
    from dcc_mcp_substance3d_designer.stylized_graph import BLEND_COPY, BLEND_MULTIPLY, GraphBuilder

    bark = _sibling("create_stylized_bark")
    trunk = _sibling("create_trunk_height")
    g = GraphBuilder("lobed_bark", s["size"], s["size"], bits16=True)
    seed = s["seed"]
    px_to_blur = 256.0 / s["size"]  # blur intensity is in 1/256 tile widths

    def blur(src, px, column, row):
        node = g.atomic("blur", column, row)
        g.connect(src, node, "input1")
        g.set(node, intensity=px * px_to_blur)
        return node

    def warp_by(src, intensity_map, intensity, column, row):
        node = g.atomic("directionalwarp", column, row)
        g.connect(src, node, "input1")
        g.connect(intensity_map, node, "inputintensity")
        g.set(node, intensity=intensity, warpangle=0.0)
        return node

    def shift(src, offset_of_v, span, column, row):
        """Shift rows by offset_of_v(v) widths towards -u (see create_trunk_height)."""
        n = max(1, math.ceil(span + 0.01))
        amount = g.curve(v, lambda x: 0.5 + offset_of_v(x) / (2 * n), samples=257, column=column - 1, row=row + 1)
        return warp_by(src, amount, 512.0 * n, column, row)

    def factor(src, fn, column, row):
        """Colour map of a grey factor fn(x) (a colour node, so it multiplies colour)."""
        keys = [(i / 32, (fn(i / 32),) * 3) for i in range(33)]
        return g.gradient_map(src, keys, column, row)

    v = g.library("gradient_linear_1", 0, 12)
    g.set(v, Tiling=1)

    # --- the lobe (periodic in u and v) ---------------------------------------------
    parabola = g.library("gradient_linear_2", 0, 0)
    g.set(parabola, Tiling=1)
    g.quarter_turn(parabola)
    exponent, k = s["exponent"], s["width_variation"]
    lobe = g.curve(parabola, lambda p: trunk.lobe_profile(p, exponent), samples=65, column=1, row=0)
    if k > 0:
        sharp = g.curve(parabola, lambda p: trunk.lobe_profile(p, exponent * (1 - k)), samples=65, column=1, row=1)
        blunt = g.curve(parabola, lambda p: trunk.lobe_profile(p, exponent * (1 + k)), samples=65, column=1, row=2)
        mix = g.curve(v, lambda x: 0.5 + 0.5 * trunk.wander_curve(x, 1.7 + seed), samples=257, column=1, row=3)
        lobe = g.blend(blunt, sharp, BLEND_COPY, opacity=mix, column=2, row=1)
    if s["undulation"] > 0:
        twin = g.library("gradient_linear_2", 0, 4)
        g.set(twin, Tiling=2)
        g.quarter_turn(twin)
        dips = g.curve(twin, lambda p: math.sqrt(max(p, 0.0)), samples=33, column=1, row=4)
        dips = shift(dips, lambda x: 0.22 + 0.08 * trunk.wander_curve(x, 2.9 + seed), 0.3, 2, 4)
        dips = g.levels(dips, out_low=1.0 - s["undulation"], out_high=1.0, column=3, row=4)
        lobe = g.blend(dips, lobe, BLEND_MULTIPLY, column=4, row=1)
    if s["wander"] > 0:
        wander = s["wander"]
        lobe = shift(lobe, lambda x: wander * trunk.wander_curve(x, 0.3 + seed), wander, 5, 1)
    lobe_soft = blur(lobe, s["height_softness_px"], 6, 1) if s["height_softness_px"] > 0 else lobe

    # --- the stylized bark (same nodes as create_stylized_bark) ------------------------
    noise = g.library("perlin_noise_1", 0, 8)
    g.set(noise, **{"$randomseed": seed})
    ridge_src = g.library("gradient_linear_2", 0, 6)
    g.set(ridge_src, Tiling=s["strands"])
    g.quarter_turn(ridge_src)
    ridge = warp_by(
        g.gradient_map(ridge_src, bark.ridge_profile_keys(s["groove_width"]), 1, 6),
        noise,
        s["waviness"] * 256.0,
        2,
        6,
    )
    bark_height = ridge
    if s["fibres"] > 0:
        fibre_src = g.library("gradient_linear_2", 0, 7)
        g.set(fibre_src, Tiling=s["strands"] * s["fibres"])
        g.quarter_turn(fibre_src)
        fibre = warp_by(g.gradient_map(fibre_src, bark.fibre_keys(), 1, 7), noise, s["waviness"] * 256.0, 2, 7)
        bark_height = g.blend(fibre, ridge, BLEND_MULTIPLY, column=3, row=7)

    facing = g.grayscale(g.normal(ridge, 4.0, opengl=True, column=3, row=8), 4, 8, weights=(1.0, 0.0, 0.0, 0.0))
    if s["light_left"]:
        facing = g.levels(facing, out_low=1.0, out_high=0.0, column=5, row=8)
    shade = g.blend(facing, ridge, BLEND_COPY, amount=s["light_mix"], column=6, row=8)
    body = g.gradient_map(shade, list(zip(s["positions"], s["palette"])), 7, 8)

    # --- paint the lobe -----------------------------------------------------------------
    # Lobe slope from the soft lobe's normal: OpenGL red falls below 0.5 where the height
    # rises towards +u (that flank faces -u, screen left).
    lobe_red = g.grayscale(
        g.normal(lobe_soft, LOBE_SLOPE_INTENSITY, opengl=True, column=7, row=2), 8, 2, weights=(1.0, 0.0, 0.0, 0.0)
    )
    if not s["light_left"]:
        lobe_red = g.levels(lobe_red, out_low=1.0, out_high=0.0, column=9, row=2)
    span = LOBE_SLOPE_SPAN
    lit = g.curve(lobe_red, lambda x: smoothstep((0.5 - x) / span), samples=33, column=10, row=2)
    colour = g.blend(
        g.uniform(s["palette"][4], 8, 4), body, BLEND_COPY, opacity=lit, amount=s["highlight"], column=11, row=4
    )
    shadow, depth, width = s["shadow"], s["crevice_dark"], s["crevice_width"]
    dark_side = factor(lobe_red, lambda x: 1.0 - shadow * smoothstep((x - 0.5) / span), 10, 3)
    colour = g.blend(dark_side, colour, BLEND_MULTIPLY, column=12, row=4)
    crevice = factor(lobe_soft, lambda x: depth + (1.0 - depth) * smoothstep(x / width), 10, 5)
    colour = g.blend(crevice, colour, BLEND_MULTIPLY, column=13, row=4)

    # --- height (soft, for displacement) and normal (crisp combined height) ------------
    m = s["height_ridge_mix"]
    ridge_soft = ridge
    if s["height_ridge_softness_px"] > 0:
        ridge_soft = blur(ridge, s["height_ridge_softness_px"], 4, 10)
    height = g.blend(
        g.levels(ridge_soft, out_low=1.0 - m, out_high=1.0, column=5, row=10), lobe, BLEND_MULTIPLY, column=6, row=10
    )
    if s["height_softness_px"] > 0:
        height = blur(height, s["height_softness_px"], 7, 10)
    # Normal of the lobe and the bark height at equal weight, at twice the intensity, so
    # each keeps create_stylized_bark's strength. Scaling the ridges' 8 % share in the
    # displacement height up to that strength instead amplified the lobe's slope along v
    # (the piecewise-linear sway curves) into horizontal bands. The soft lobe: an unblurred
    # crevice is a kink that flips the normal within one pixel.
    combined = g.blend(bark_height, lobe_soft, BLEND_COPY, amount=0.5, column=6, row=11)
    normal = g.normal(combined, 2.0 * s["normal_intensity"], opengl=True, column=8, row=11)

    prefix = s["prefix"]
    g.output(prefix, colour, "baseColor")
    g.output(f"{prefix}_n", normal, "normal", color_space="Raw")
    g.output(f"{prefix}_height", height, "height", channels="L", color_space="Raw")
    if s["debug"]:
        for name, node in (
            ("dbg_v", v),
            ("dbg_lobe_red", lobe_red),
            ("dbg_lobe", lobe_soft),
            ("dbg_body", body),
            ("dbg_shade", shade),
        ):
            g.output(f"{prefix}_{name}", node, name, channels="L" if name != "dbg_body" else "RGBA", color_space="Raw")
    return g.compute_and_save(package_file, texture_dir, "")


if __name__ == "__main__":
    from dcc_mcp_core.skill import run_main

    run_main(main)
