"""Build a soft, tileable trunk-lobe height map in Designer for geometric displacement.

One broad lobe across U per tile: a wide rounded crown (white) falling into a narrower
crevice (black) at u = 0 / 1, h(u) = ((1 - cos 2 pi u) / 2) ** crown_exponent. The crown
wanders gently along V. Optionally the stylized bark's ridges (same graph and seed as
create_stylized_bark) modulate it, height = lobe * (1 - m + m * ridge), so the crown
carries the small ridges while the crevice stays black.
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
    wander: float = 0.05,
    softness: float = 2.0,
    ridge_mix: float = 0.15,
    ridge_strands: int = 6,
    ridge_groove_width: float = 0.35,
    ridge_waviness: float = 0.06,
    ridge_softness: float = 8.0,
    seed: int = 0,
    file_name: str = "trunk_height",
    **_kwargs,
):
    try:
        if int(resolution) not in {256, 512, 1024, 2048}:
            raise ValueError("resolution must be 256, 512, 1024 or 2048")
        if not 0.1 <= float(crown_exponent) <= 4:
            raise ValueError("crown_exponent must lie in 0.1..4")
        if not 0 <= float(wander) <= 0.25:
            raise ValueError("wander must lie in 0..0.25 (fraction of the tile width)")
        if not 0 <= float(softness) <= 32:
            raise ValueError("softness must lie in 0..32")
        if not 0 <= float(ridge_softness) <= 32:
            raise ValueError("ridge_softness must lie in 0..32")
        if not 0 <= float(ridge_mix) <= 1:
            raise ValueError("ridge_mix must lie in 0..1")
        if not 1 <= int(ridge_strands) <= 32:
            raise ValueError("ridge_strands must lie in 1..32")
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

    try:
        files = _build(
            package_file,
            texture_dir,
            int(resolution),
            float(crown_exponent),
            float(wander),
            float(softness),
            float(ridge_mix),
            int(ridge_strands),
            float(ridge_groove_width),
            float(ridge_waviness),
            float(ridge_softness),
            int(seed),
            file_name,
        )
    except LookupError as exc:
        return skill_error("Designer node is unavailable", str(exc))
    except (Exception, APIException):  # noqa: BLE001 - SDK errors carry no location; return one
        return skill_error("Building the trunk height graph failed", traceback.format_exc(limit=6))
    return skill_success(
        "Created and rendered the trunk height map", package_path=str(package_file), texture_files=files
    )


def _build(
    package_file,
    texture_dir,
    size,
    exponent,
    wander,
    softness,
    ridge_mix,
    strands,
    groove,
    waviness,
    ridge_soft,
    seed,
    name,
):
    from dcc_mcp_substance3d_designer.stylized_graph import BLEND_MULTIPLY, GraphBuilder

    g = GraphBuilder("trunk_height", size, size, bits16=True)

    # Lobe across u from the parabola p = 1 - (2u - 1)^2 (no wrap pixel; crevice on the edge).
    parabola = g.library("gradient_linear_2", 0, 0)
    g.set(parabola, Tiling=1)
    g.quarter_turn(parabola)
    lobe = g.curve(parabola, lambda p: lobe_profile(p, exponent), samples=65, column=1, row=0)

    if wander > 0:
        # Sway along v. A directional warp shifts by intensity / 256 widths times the map;
        # intensity 512 with the map at 0.5 +- wander/2 shifts by 1 +- wander, i.e. +-wander
        # around the unshifted lobe, so the crevice stays centred on u = 0 / 1.
        v = g.library("gradient_linear_1", 0, 2)
        g.set(v, Tiling=1)
        sway = g.curve(v, lambda x: 0.5 + 0.5 * wander * wander_curve(x, 0.3 + seed), samples=65, column=1, row=2)
        warp = g.atomic("directionalwarp", 3, 0)
        g.connect(lobe, warp, "input1")
        g.connect(sway, warp, "inputintensity")
        g.set(warp, intensity=512.0, warpangle=0.0)
        lobe = warp

    height = lobe
    if ridge_mix > 0:
        # The stylized bark's flat ridge height: same nodes and seed as create_stylized_bark.
        ridge_src = g.library("gradient_linear_2", 0, 4)
        g.set(ridge_src, Tiling=strands)
        g.quarter_turn(ridge_src)
        ridges = g.gradient_map(ridge_src, _ridge_keys(groove), 1, 4)
        noise = g.library("perlin_noise_1", 0, 6)
        g.set(noise, **{"$randomseed": seed})
        ridge_warp = g.atomic("directionalwarp", 3, 4)
        g.connect(ridges, ridge_warp, "input1")
        g.connect(noise, ridge_warp, "inputintensity")
        g.set(ridge_warp, intensity=waviness * 256.0, warpangle=0.0)
        ridge = ridge_warp
        if ridge_soft > 0:
            # The bark grooves are a few pixels wide; displaced only at vertices they alias,
            # so round them into soft waves before mixing.
            ridge = g.atomic("blur", 4, 4)
            g.connect(ridge_warp, ridge, "input1")
            g.set(ridge, intensity=ridge_soft)
        # Multiply, not mix: a mix would lift the crevice floor to m * ridge.
        ridge = g.levels(ridge, out_low=1.0 - ridge_mix, out_high=1.0, column=5, row=4)
        height = g.blend(ridge, lobe, BLEND_MULTIPLY, column=5, row=2)

    if softness > 0:
        blur = g.atomic("blur", 6, 2)
        g.connect(height, blur, "input1")
        g.set(blur, intensity=softness)
        height = blur

    g.output(name, height, "height", channels="L", color_space="Raw")
    return g.compute_and_save(package_file, texture_dir, "")


if __name__ == "__main__":
    from dcc_mcp_core.skill import run_main

    run_main(main)
