"""Build painted leaf textures (several colour variants + one shared normal) in Designer."""

from __future__ import annotations

import math
import re
import traceback
from pathlib import Path

from dcc_mcp_core.skill import skill_entry, skill_error, skill_success


def default_profile() -> list[float]:
    """Half-width outline, stem to tip, max 1 (same as dcc_mcp_speedtree.textures.LEAF_PROFILE)."""
    return [round(math.sin(math.pi * t) ** 0.8 * (0.7 + 0.6 * t) / 1.1166, 4) for t in (i / 32 for i in range(33))]


def _colors(value) -> dict:
    if not isinstance(value, dict) or not 1 <= len(value) <= 8:
        raise ValueError("colors must map 1..8 variant names to RGB triples")
    out = {}
    for name, rgb in value.items():
        if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{0,31}", str(name)):
            raise ValueError(f"invalid variant name {name!r}")
        rgb = tuple(float(c) for c in rgb)
        if len(rgb) != 3 or any(not 0 <= c <= 1 for c in rgb):
            raise ValueError(f"{name} must be an RGB triple in 0..1")
        out[str(name)] = rgb
    return out


def _rgb(value, label: str) -> tuple:
    rgb = tuple(float(c) for c in value)
    if len(rgb) != 3 or any(not 0 <= c <= 1 for c in rgb):
        raise ValueError(f"{label} must be an RGB triple in 0..1")
    return rgb


@skill_entry
def main(
    package_path: str,
    output_dir: str,
    colors: dict,
    width: int = 256,
    height: int = 512,
    profile=None,
    rim_color=(0.243, 0.259, 0.094),
    normal_intensity: float = 4.0,
    file_prefix: str = "",
    debug: bool = False,
    **_kwargs,
):
    try:
        variants = _colors(colors)
        outline = [float(v) for v in (profile or default_profile())]
        if not 3 <= len(outline) <= 129 or any(not 0 <= v <= 1 for v in outline):
            raise ValueError("profile must list 3..129 half widths within 0..1, stem to tip")
        if width not in {128, 256, 512, 1024} or height not in {128, 256, 512, 1024, 2048}:
            raise ValueError("width and height must be powers of two (width 128..1024, height 128..2048)")
        rim = _rgb(rim_color, "rim_color")
        if not re.fullmatch(r"[A-Za-z0-9_.-]{0,32}", file_prefix):
            raise ValueError("file_prefix may only contain letters, digits, '_', '.', '-'")
    except (TypeError, ValueError) as exc:
        return skill_error("Invalid leaf parameters", str(exc))

    package_file = Path(package_path).expanduser().resolve()
    if package_file.suffix.casefold() != ".sbs":
        return skill_error("package_path must end with .sbs", "INVALID_PACKAGE_EXTENSION")
    texture_dir = Path(output_dir).expanduser().resolve()
    package_file.parent.mkdir(parents=True, exist_ok=True)
    texture_dir.mkdir(parents=True, exist_ok=True)

    from sd.api.apiexception import APIException  # derives from BaseException

    try:
        files = _build(
            package_file, texture_dir, variants, outline, rim, width, height, normal_intensity, file_prefix, debug
        )
    except LookupError as exc:
        return skill_error("Designer node is unavailable", str(exc))
    except (Exception, APIException):  # noqa: BLE001 - SDK errors carry no location; return one
        return skill_error("Building the leaf graph failed", traceback.format_exc(limit=6))
    return skill_success(
        "Created and rendered stylized leaves",
        package_path=str(package_file),
        texture_files=files,
        size=[width, height],
    )


def _profile_at(outline: list[float], t: float) -> float:
    x = min(max(t, 0.0), 1.0) * (len(outline) - 1)
    i = min(int(x), len(outline) - 2)
    return outline[i] + (outline[i + 1] - outline[i]) * (x - i)


def _build(package_file, texture_dir, variants, outline, rim, width, height, normal_intensity, prefix, debug):
    from dcc_mcp_substance3d_designer.stylized_graph import (
        BLEND_ADD,
        BLEND_COPY,
        BLEND_DIVIDE,
        BLEND_MULTIPLY,
        BLEND_SUBTRACT,
        GraphBuilder,
    )

    g = GraphBuilder("stylized_leaves", width, height, bits16=True)

    # v: 1 at row 0 (the tip), 0 at the bottom; gradient_linear_1 already runs that way.
    # a = |2u - 1| from the same sawtooth turned to run across. (gradient_linear_2 is not
    # a triangle but the parabola 1 - (2u - 1)^2, too coarse near the midrib.)
    v = g.library("gradient_linear_1", 0, 0)
    g.set(v, Tiling=1)
    across_src = g.library("gradient_linear_1", 0, 3)
    g.set(across_src, Tiling=1)
    g.quarter_turn(across_src)
    a = g.gradient_map(across_src, [(0.0, 1.0), (0.5, 0.0), (1.0, 1.0)], 1, 3)

    # t along the blade: the blade fills v 0.01..0.99.
    t = g.gradient_map(v, [(0.0, 0.0), (0.01, 0.0), (0.99, 1.0), (1.0, 1.0)], 2, 0)
    # The blade's half width at each row, in |2u - 1| units (the blade spans u 0.02..0.98).
    half = g.gradient_map(
        v,
        [(0.0, 0.0)] + [(0.01 + 0.98 * i / (len(outline) - 1), 0.96 * w) for i, w in enumerate(outline)] + [(1.0, 0.0)],
        2,
        2,
    )
    # across = a / half: 0 on the midrib, 1 on the outline, clamped to 1 outside the blade.
    across = g.blend(half, a, BLEND_DIVIDE, column=4, row=2)

    # Midrib: exp(-((u - 0.5) / 0.012)^2) fading out towards the tip (clamp(1.1 - t)).
    rib_across = g.curve(a, lambda x: math.exp(-((x / 0.024) ** 2)), samples=33, column=3, row=4)
    rib_along = g.curve(t, lambda x: min(max(1.1 - x, 0.0), 1.0), samples=9, column=3, row=5)
    midrib = g.blend(rib_along, rib_across, BLEND_MULTIPLY, column=5, row=4)
    # Rim: the outer 14 % of the half width, ramping over 8 %.
    edge = g.levels(across, in_low=0.86, in_high=0.94, column=5, row=2)

    files_out = {}
    for row, (name, base) in enumerate(variants.items()):
        r0 = 8 + row * 3
        # Painted grading: base * (0.86 + 0.18 t^0.7), plus a faint 6 % dome lift across.
        graded = g.gradient_map(
            t, [(i / 16, tuple(c * (0.86 + 0.18 * (i / 16) ** 0.7) for c in base)) for i in range(17)], 6, r0
        )
        lift = g.gradient_map(
            across, [(i / 16, tuple(c * 0.06 * (1 - (i / 16) ** 2) for c in base)) for i in range(17)], 6, r0 + 1
        )
        colour = g.blend(lift, graded, BLEND_ADD, column=7, row=r0)
        rib_colour = g.uniform(tuple(c + (1 - c) * 0.15 for c in base), 7, r0 + 1)
        colour = g.blend(rib_colour, colour, BLEND_COPY, opacity=midrib, amount=0.10, column=8, row=r0)
        rim_node = g.uniform(rim, 8, r0 + 1)
        colour = g.blend(rim_node, colour, BLEND_COPY, opacity=edge, column=9, row=r0)
        g.output(name, colour, "baseColor")
        files_out[name] = None

    # Normal: a gently domed blade with a shallow midrib groove.
    dome_across = g.curve(across, lambda x: 1 - x * x, samples=17, column=10, row=-2)
    dome_along = g.curve(t, lambda x: math.sin(math.pi * x) ** 0.5, samples=17, column=10, row=-3)
    dome = g.blend(dome_along, dome_across, BLEND_MULTIPLY, column=11, row=-2)
    dome = g.levels(dome, out_high=0.8, column=12, row=-2)
    groove = g.levels(midrib, out_high=0.19, column=12, row=-1)
    surface = g.blend(groove, dome, BLEND_SUBTRACT, column=13, row=-2)
    g.output("n", g.normal(surface, normal_intensity, opengl=True, column=14, row=-2), "normal", color_space="Raw")

    if debug:
        for name, node in (("dbg_v", v), ("dbg_a", a), ("dbg_across", across), ("dbg_height", surface)):
            g.output(name, node, name, channels="L", color_space="Raw")

    return g.compute_and_save(package_file, texture_dir, prefix)


if __name__ == "__main__":
    from dcc_mcp_core.skill import run_main

    run_main(main)
