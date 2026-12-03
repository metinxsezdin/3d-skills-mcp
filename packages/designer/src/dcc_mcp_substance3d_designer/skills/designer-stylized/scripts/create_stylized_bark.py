"""Build a stylized tileable bark graph in Designer and render its PBR maps."""

from __future__ import annotations

import math
import re
import traceback
from pathlib import Path

from dcc_mcp_core.skill import skill_entry, skill_error, skill_success

SUPPORTED_RESOLUTIONS = {256, 512, 1024, 2048}
BLEND_COPY = 0
BLEND_MULTIPLY = 3
# Luminance-percentile classes the palette describes: groove, dark, mid, ridge, highlight.
DEFAULT_TONE_POSITIONS = (0.07, 0.27, 0.5, 0.76, 0.96)
DEFAULT_PALETTE = (
    (0.21, 0.145, 0.094),
    (0.275, 0.2, 0.141),
    (0.345, 0.259, 0.184),
    (0.467, 0.357, 0.259),
    (0.604, 0.482, 0.357),
)


def _identifier(value: str) -> str:
    identifier = re.sub(r"[^a-zA-Z0-9_]+", "_", str(value).strip()).strip("_").lower()
    if not identifier or not identifier[0].isalpha():
        raise ValueError("graph_identifier must start with a letter")
    return identifier


def _palette(value) -> list[tuple[float, float, float]]:
    colors = [tuple(float(c) for c in color) for color in value]
    if len(colors) != 5 or any(len(c) != 3 or any(not 0.0 <= x <= 1.0 for x in c) for c in colors):
        raise ValueError("palette must be five RGB colours in 0..1 (groove, dark, mid, ridge, highlight)")
    return colors


def _positions(value) -> list[float]:
    positions = [float(p) for p in value]
    if len(positions) != 5 or any(not 0.0 <= p <= 1.0 for p in positions):
        raise ValueError("tone_positions must be five values in 0..1")
    if any(b <= a for a, b in zip(positions, positions[1:])):
        raise ValueError("tone_positions must increase strictly")
    return positions


def ridge_profile_keys(groove_width: float) -> list[tuple[float, float]]:
    """(t, height) keys of one ridge over a triangle wave t = 1 - |2f - 1|.

    t = 0 is the groove centre, t = 1 the ridge centre. A triangle wave has no wrap
    discontinuity; a sawtooth's anti-aliased wrap pixel would map to the ridge top and
    leave a bright line in every groove.
    """
    g = min(max(groove_width, 0.02), 0.5)
    rise = [(0.0, 0.0), (g * 0.25, 0.4), (g * 0.5, 0.72), (g, 0.95), (min(0.5, g * 1.8), 1.0)]
    # The ridge top (t = 1) is always 1.0; keys from a wide flank must not displace it.
    return _strictly_increasing([(2.0 * f, h) for f, h in rise if 2.0 * f < 1.0] + [(1.0, 1.0)])


def fibre_keys() -> list[tuple[float, float]]:
    """Shallow, thin fibre grooves over a triangle wave: 0.9 in the groove, 1.0 elsewhere."""
    return [(0.0, 0.9), (0.24, 1.0), (1.0, 1.0)]


def _strictly_increasing(keys: list[tuple[float, float]]) -> list[tuple[float, float]]:
    out: list[tuple[float, float]] = []
    for position, value in keys:
        if out and position <= out[-1][0] + 1e-4:
            continue
        out.append((position, value))
    return out


@skill_entry
def main(
    package_path: str,
    output_dir: str,
    graph_identifier: str = "stylized_bark",
    resolution: int = 1024,
    strands: int = 6,
    fibres_per_strand: int = 5,
    waviness: float = 0.12,
    groove_width: float = 0.35,
    palette=DEFAULT_PALETTE,
    tone_positions=DEFAULT_TONE_POSITIONS,
    light_side: str = "left",
    light_mix: float = 0.5,
    normal_intensity: float = 6.0,
    normal_format: str = "opengl",
    seed: int = 0,
    open_in_editor: bool = False,
    **_kwargs,
):
    try:
        settings = {
            "identifier": _identifier(graph_identifier),
            "resolution": int(resolution),
            "strands": int(strands),
            "fibres": int(fibres_per_strand),
            "waviness": float(waviness),
            "groove_width": float(groove_width),
            "palette": _palette(palette),
            "tone_positions": _positions(tone_positions),
            "light_side": str(light_side),
            "light_mix": float(light_mix),
            "normal_intensity": float(normal_intensity),
            "normal_format": str(normal_format),
            "seed": int(seed),
            "open_in_editor": bool(open_in_editor),
        }
        if settings["resolution"] not in SUPPORTED_RESOLUTIONS:
            raise ValueError(f"resolution must be one of {sorted(SUPPORTED_RESOLUTIONS)}")
        if settings["normal_format"] not in {"opengl", "directx"}:
            raise ValueError("normal_format must be opengl or directx")
        if settings["light_side"] not in {"left", "right"}:
            raise ValueError("light_side must be left or right")
    except (TypeError, ValueError) as exc:
        return skill_error("Invalid stylized bark parameters", str(exc))

    package_file = Path(package_path).expanduser().resolve()
    if package_file.suffix.casefold() != ".sbs":
        return skill_error("package_path must end with .sbs", "INVALID_PACKAGE_EXTENSION")
    texture_dir = Path(output_dir).expanduser().resolve()
    package_file.parent.mkdir(parents=True, exist_ok=True)
    texture_dir.mkdir(parents=True, exist_ok=True)

    # The SDK's APIException derives from BaseException, not Exception.
    from sd.api.apiexception import APIException

    try:
        return _build(package_file, texture_dir, **settings)
    except LookupError as exc:
        return skill_error("Designer node is unavailable", str(exc))
    except (Exception, APIException):  # noqa: BLE001 - SDK errors carry no location; return one
        return skill_error("Building the bark graph failed", traceback.format_exc(limit=6))


def _build(
    package_file: Path,
    texture_dir: Path,
    *,
    identifier: str,
    resolution: int,
    strands: int,
    fibres: int,
    waviness: float,
    groove_width: float,
    palette: list,
    tone_positions: list,
    light_side: str,
    light_mix: float,
    normal_intensity: float,
    normal_format: str,
    seed: int,
    open_in_editor: bool,
):
    import sd  # Lazy imports: Designer host only.
    from sd.api.apiexception import APIException
    from sd.api.sbs.sdsbscompgraph import SDSBSCompGraph
    from sd.api.sdapplication import SDApplicationPath
    from sd.api.sdbasetypes import ColorRGBA, float2, float4, int2
    from sd.api.sdproperty import SDPropertyCategory, SDPropertyInheritanceMethod
    from sd.api.sdtypestruct import SDTypeStruct
    from sd.api.sdtypeusage import SDTypeUsage
    from sd.api.sdvaluearray import SDValueArray
    from sd.api.sdvaluebool import SDValueBool
    from sd.api.sdvaluecolorrgba import SDValueColorRGBA
    from sd.api.sdvalueenum import SDValueEnum
    from sd.api.sdvaluefloat import SDValueFloat
    from sd.api.sdvaluefloat4 import SDValueFloat4
    from sd.api.sdvalueint import SDValueInt
    from sd.api.sdvalueint2 import SDValueInt2
    from sd.api.sdvaluestruct import SDValueStruct
    from sd.api.sdvalueusage import SDUsage, SDValueUsage
    from sd.ui.graphgrid import GraphGrid

    application = sd.getContext().getSDApplication()
    packages = application.getPackageMgr()
    resources_dir = Path(application.getPath(SDApplicationPath.DefaultResourcesDir)) / "packages"
    package = packages.newUserPackage()
    graph = SDSBSCompGraph.sNew(package)
    graph.setIdentifier(identifier)
    power = int(math.log2(resolution))
    size_property = graph.getPropertyFromId("$outputsize", SDPropertyCategory.Input)
    graph.setPropertyInheritanceMethod(size_property, SDPropertyInheritanceMethod.Absolute)
    graph.setInputPropertyValueFromId("$outputsize", SDValueInt2.sNew(int2(power, power)))
    grid = GraphGrid.sGetFirstLevelSize()

    def place(node, column: float, row: float):
        node.setPosition(float2(column * grid * 1.5, row * grid * 1.5))
        return node

    def enumerators(prop_type) -> list[tuple[str, int]]:
        out = []
        for item in prop_type.getEnumerators():
            default = item.getDefaultValue() if hasattr(item, "getDefaultValue") else None
            out.append((item.getId(), int(default.get()) if default is not None else len(out)))
        return out

    def enum_value(prop_type, value):
        """Build an enum value from an enumerator id (str) or its integer value."""
        choices = enumerators(prop_type)
        for ident, number in choices:
            if (isinstance(value, str) and ident == value) or (not isinstance(value, str) and number == int(value)):
                try:
                    return SDValueEnum.sFromValueId(prop_type.getId(), ident)
                except APIException:
                    # Enums declared inside a library package are not registered globally;
                    # their inputs take the enumerator's integer value.
                    return SDValueInt.sNew(number)
        raise LookupError(f"{prop_type.getId()} has no enumerator {value!r}; choices: {choices}")

    def set_value(node, prop_id: str, value) -> None:
        """Set a scalar input using the value class its property type requires."""
        prop = node.getPropertyFromId(prop_id, SDPropertyCategory.Input)
        if prop is None:
            raise LookupError(f"{node.getDefinition().getId()} has no input {prop_id}")
        prop_type = prop.getType()
        kind = type(prop_type).__name__
        if kind == "SDTypeEnum":
            new = enum_value(prop_type, value)
        elif kind == "SDTypeInt":
            new = SDValueInt.sNew(int(value))
        elif kind == "SDTypeBool":
            new = SDValueBool.sNew(bool(value))
        elif kind == "SDTypeFloat":
            new = SDValueFloat.sNew(float(value))
        elif kind == "SDTypeFloat4":
            new = SDValueFloat4.sNew(float4(*(float(v) for v in value)))
        else:
            raise TypeError(f"{prop_id} has unsupported type {kind} ({prop_type.getId()})")
        node.setInputPropertyValueFromId(prop_id, new)

    def quarter_turn(node) -> None:
        """Rotate a linear gradient by 90 degrees so its stripes run vertically."""
        prop_type = node.getPropertyFromId("rotation", SDPropertyCategory.Input).getType()
        kind = type(prop_type).__name__
        if kind == "SDTypeEnum":
            choices = enumerators(prop_type)
            ident = next((i for i, _n in choices if "90" in i), None)
            if ident is None:
                raise LookupError(f"no 90-degree rotation in {choices}")
            set_value(node, "rotation", ident)
        else:
            set_value(node, "rotation", 1 if kind == "SDTypeInt" else 0.25)

    def library(name: str, column: float, row: float):
        loaded = packages.loadUserPackage(str(resources_dir / f"{name}.sbs"), True)
        resource = loaded.findResourceFromUrl(name) if loaded is not None else None
        if resource is None:
            raise LookupError(f"Designer library resource {name} is unavailable")
        return place(graph.newInstanceNode(resource), column, row)

    def atomic(kind: str, column: float, row: float):
        node = graph.newNode(f"sbs::compositing::{kind}")
        if node is None:
            raise LookupError(f"Designer atomic node {kind} is unavailable")
        return place(node, column, row)

    def first_output(node) -> str:
        return node.getProperties(SDPropertyCategory.Output)[0].getId()

    def connect(src, dst, dst_input: str) -> None:
        src.newPropertyConnectionFromId(first_output(src), dst, dst_input)

    def gradient_map(src, positions, colors, column: float, row: float):
        node = atomic("gradient", column, row)
        key_type = SDTypeStruct.sNew("sbs::compositing::gradient_key_rgba")
        array = SDValueArray.sNew(key_type, 0)
        for position, rgb in zip(positions, colors):
            key = SDValueStruct.sNew(key_type)
            key.setPropertyValueFromId("value", SDValueColorRGBA.sNew(ColorRGBA(*rgb, 1.0)))
            key.setPropertyValueFromId("position", SDValueFloat.sNew(float(position)))
            key.setPropertyValueFromId("midpoint", SDValueFloat.sNew(0.5))
            array.pushBack(key)
        node.setInputPropertyValueFromId("gradientrgba", array)
        connect(src, node, "input1")
        return node

    def grey_map(src, keys, column: float, row: float):
        mapped = gradient_map(src, [p for p, _v in keys], [(v, v, v) for _p, v in keys], column, row)
        return grayscale(mapped, column + 1, row)

    def grayscale(src, column: float, row: float, weights=None):
        node = atomic("grayscaleconversion", column, row)
        connect(src, node, "input1")
        if weights is not None:
            set_value(node, "channelsweights", weights)
        return node

    def warp(src, column: float, row: float):
        node = atomic("directionalwarp", column, row)
        connect(src, node, "input1")
        connect(noise, node, "inputintensity")
        # Directional warp shifts by intensity * noise, in 1/256ths of the image width.
        set_value(node, "intensity", waviness * 256.0)
        set_value(node, "warpangle", 0.0)
        return node

    def normal_of(src, intensity: float, column: float, row: float):
        node = atomic("normal", column, row)
        connect(src, node, "input1")
        set_value(node, "intensity", intensity)
        # Designer's normal node writes DirectX (green down) unless inversedy is set.
        set_value(node, "inversedy", normal_format == "opengl")
        return node

    noise = library("perlin_noise_1", 0, 6)
    set_value(noise, "$randomseed", seed)

    # gradient_linear_2 is a triangle wave (0 -> 1 -> 0) with no wrap discontinuity.
    triangle = library("gradient_linear_2", 0, 0)
    set_value(triangle, "Tiling", strands)
    quarter_turn(triangle)
    height_flat = warp(grey_map(triangle, ridge_profile_keys(groove_width), 1, 0), 3, 0)

    if fibres > 0:
        fibre_src = library("gradient_linear_2", 0, -2)
        set_value(fibre_src, "Tiling", strands * fibres)
        quarter_turn(fibre_src)
        fibre = warp(grey_map(fibre_src, fibre_keys(), 1, -2), 3, -2)
        height = atomic("blend", 4, -1)
        connect(fibre, height, "source")
        connect(height_flat, height, "destination")
        set_value(height, "blendingmode", BLEND_MULTIPLY)
    else:
        height = height_flat

    normal = normal_of(height, normal_intensity, 6, -2)
    occlusion = library("ambient_occlusion_2", 6, 0)
    connect(height, occlusion, "Source")

    # Painted shading value: ridge height mixed with how much each flank faces the light.
    # The flank term is the x component of the (fibre-free) surface normal; fibres stay in
    # the normal map only, so they do not paint lines into the colour.
    slope = normal_of(height_flat, 4.0, 4, 2)
    facing = grayscale(slope, 5, 2, weights=(1.0, 0.0, 0.0, 0.0))
    if light_side == "left":
        # There is no atomic invert; levels with swapped output range is 1 - x.
        flipped = atomic("levels", 6, 2)
        connect(facing, flipped, "input1")
        for prop_id, level in (("leveloutlow", 1.0), ("levelouthigh", 0.0)):
            kind = type(flipped.getPropertyFromId(prop_id, SDPropertyCategory.Input).getType()).__name__
            set_value(flipped, prop_id, (level,) * 4 if kind == "SDTypeFloat4" else level)
        facing = flipped
    shade = atomic("blend", 7, 1)
    connect(facing, shade, "source")
    connect(height_flat, shade, "destination")
    set_value(shade, "blendingmode", BLEND_COPY)
    set_value(shade, "opacitymult", light_mix)

    # Palette keys sit at the shade values where each luminance class falls, so the
    # tonal distribution follows the reference (see tone_positions).
    color = gradient_map(shade, tone_positions, palette, 8, 1)

    outputs = {
        "BaseColor": (color, "baseColor", "RGBA", "sRGB"),
        "Normal": (normal, "normal", "RGBA", "Raw"),
        "Height": (height, "height", "L", "Raw"),
        "AO": (occlusion, "ambientOcclusion", "L", "Raw"),
        "Shade": (shade, "shade", "L", "Raw"),
    }
    for row, (source, usage, channels, color_space) in enumerate(outputs.values()):
        output = place(graph.newNode("sbs::compositing::output"), 10, row * 2 - 3)
        usages = SDValueArray.sNew(SDTypeUsage.sNew(), 0)
        usages.pushBack(SDValueUsage.sNew(SDUsage.sNew(usage, channels, color_space)))
        output.setAnnotationPropertyValueFromId("usages", usages)
        connect(source, output, "inputNodeOutput")

    graph.compute()
    if not packages.savePackageAs(package, str(package_file)) and not package_file.is_file():
        return skill_error("Designer package was not saved", "PACKAGE_SAVE_FAILED")

    texture_files = {}
    for suffix, (source, *_rest) in outputs.items():
        value = source.getPropertyValueFromId(first_output(source), SDPropertyCategory.Output)
        if value is None:
            return skill_error("Designer graph output did not compute", suffix)
        path = texture_dir / f"{identifier}_{suffix}.png"
        value.get().save(str(path))
        if not path.is_file():
            return skill_error("Designer map was not written", suffix)
        texture_files[suffix] = str(path)

    if open_in_editor:
        application.getUIMgr().openResourceInEditor(graph)

    return skill_success(
        "Created and rendered stylized bark",
        package_path=str(package_file),
        graph_identifier=identifier,
        resolution=resolution,
        node_count=len(graph.getNodes()),
        texture_files=texture_files,
        normal_format=normal_format,
        tone_positions=tone_positions,
    )


if __name__ == "__main__":
    from dcc_mcp_core.skill import run_main

    run_main(main)
