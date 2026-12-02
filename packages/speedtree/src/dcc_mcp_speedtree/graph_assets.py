"""Materials and curves of the observed SPM format.

A material is written in its shortest form; the Modeler fills in every other
setting with its defaults when it loads the project (verified with 10.2.0).
"""

from __future__ import annotations

import math
import re
import xml.etree.ElementTree as ET
from pathlib import Path

from .graph import GraphError

# Operation field -> Map name inside Material_v8.
TEXTURE_FIELDS = {
    "color_texture": "Color",
    "opacity_texture": "Opacity",
    "normal_texture": "Normal",
    "gloss_texture": "Gloss",
    "specular_texture": "Specular",
    "metallic_texture": "Metallic",
    "subsurface_texture": "SubsurfaceColor",
    "subsurface_amount_texture": "SubsurfaceAmount",
    "ao_texture": "AO",
    "height_texture": "Height",
}
TEXTURE_SUFFIXES = {".png", ".tga", ".jpg", ".jpeg", ".tif", ".tiff", ".exr", ".bmp", ".psd"}
MATERIAL_FIELDS = {"name", "color", "two_sided", *TEXTURE_FIELDS}
# Where each generator type keeps its material slots, in order of preference.
_SLOT = re.compile(r"(.+):(\d+):Material")
_SLOT_GROUPS = ("Materials:Branch", "Leaves:Type", "Material:Frond")
MAX_CURVE_POINTS = 64


def _assets(graph, create=False):
    assets = graph.root.find("Assets")
    if assets is None:
        if not create:
            return None
        assets = ET.Element("Assets")
        generators = graph.root.find("Generators")
        graph.root.insert(list(graph.root).index(generators), assets)
    return assets


def _numbered(element):
    return (element.get("ID") or "").lstrip("-").isdigit()


def materials(graph):
    assets = _assets(graph)
    return [] if assets is None else [m for m in assets.findall("Material_v8") if _numbered(m)]


def describe(graph):
    """Materials and meshes a generator can reference by ID."""
    assets = _assets(graph)
    if assets is None:
        return {"materials": [], "meshes": []}
    return {
        "materials": [
            {
                "id": int(m.get("ID")),
                "name": m.get("Name"),
                "two_sided": m.findtext("TwoSided") == "true",
                "textures": {
                    entry.get("Name"): entry.findtext("TexFilename")
                    for entry in m.findall("Map")
                    if (entry.findtext("TexFilename") or "").strip()
                },
            }
            for m in materials(graph)
        ],
        "meshes": [
            {"id": int(m.get("ID")), "name": m.get("Name")}
            for m in assets.findall("Mesh")
            if _numbered(m)
        ],
    }


def _texture(graph, value):
    if not isinstance(value, str) or not value.strip() or any(ord(c) < 32 for c in value):
        raise GraphError("Texture path must be a nonempty string")
    path = Path(value).expanduser()
    if not path.is_absolute():
        if graph.source is None:
            raise GraphError("Relative texture paths need a source project")
        path = graph.source.parent / path
    path = path.resolve()
    if path.suffix.lower() not in TEXTURE_SUFFIXES:
        raise GraphError(f"Unsupported texture type: {path.suffix or path.name}")
    if not path.is_file():
        raise GraphError(f"Texture not found: {value}")
    return path.as_posix()


def add_material(graph, op):
    name = op.get("name")
    if not isinstance(name, str) or not name.strip() or len(name) > 200:
        raise GraphError("Material name must contain 1..200 characters")
    if any(ord(c) < 32 for c in name):
        raise GraphError("Control characters are not allowed in material names")
    if any(m.get("Name") == name for m in materials(graph)):
        raise GraphError(f"Material already exists: {name}")
    if type(op.get("two_sided", False)) is not bool:
        raise GraphError("two_sided must be boolean")
    color = op.get("color")
    if color is not None and (
        not isinstance(color, list)
        or len(color) != 3
        or any(type(c) not in (int, float) or not 0 <= c <= 1 for c in color)
    ):
        raise GraphError("color must be three numbers between 0 and 1")
    assets = _assets(graph, create=True)
    used = [int(e.get("ID")) for e in assets if _numbered(e)]
    identity = max([0, *used]) + 1
    material = ET.Element("Material_v8", ID=str(identity), Name=name)
    ET.SubElement(material, "TwoSided").text = str(op.get("two_sided", False)).lower()
    for field, map_name in TEXTURE_FIELDS.items():
        texture = _texture(graph, op[field]) if field in op else None
        tint = color if map_name == "Color" else None
        if texture is None and tint is None:
            continue
        entry = ET.SubElement(material, "Map", Name=map_name)
        if tint is not None:
            for axis, value in zip("XYZ", tint):
                ET.SubElement(entry, "Color" + axis).text = repr(float(value))
        if texture is not None:
            ET.SubElement(entry, "TexFilename").text = texture
            ET.SubElement(entry, "TexEnabled").text = "true"
    existing = [i for i, e in enumerate(assets) if e.tag == "Material_v8"]
    assets.insert(existing[-1] + 1 if existing else 0, material)
    return {"op": "add_material", "material_id": identity, "name": name}


def _material_id(graph, reference):
    known = {int(m.get("ID")): m.get("Name") for m in materials(graph)}
    if type(reference) is int:
        if reference not in known:
            raise GraphError(f"Unknown material ID: {reference}")
        return reference
    matches = [i for i, name in known.items() if name == reference]
    if len(matches) != 1:
        raise GraphError(f"Unknown or ambiguous material: {reference}")
    return matches[0]


def set_material(graph, op):
    node = graph._node(op["node_id"])
    slot = op.get("slot", 0)
    if type(slot) is not int or slot < 0:
        raise GraphError("slot must be a non-negative integer")
    identity = _material_id(graph, op["material"])
    slots = {}
    for prop in node.findall("Properties/Property"):
        match = _SLOT.fullmatch(prop.findtext("Name") or "")
        if match and int(match.group(2)) == slot:
            slots[match.group(1)] = prop
    group = op.get("group")
    if group is None:
        group = next((g for g in _SLOT_GROUPS if g in slots), None)
        if group is None and len(slots) == 1:
            group = next(iter(slots))
    if group not in slots:
        raise GraphError(
            f"No material slot {slot} on this generator"
            + (f"; available groups: {sorted(slots)}" if slots else "")
        )
    value = slots[group].find("Value")
    if value is None:
        raise GraphError("Material slot has no value")
    value.text = str(identity)
    return {
        "op": "set_material",
        "node_id": op["node_id"],
        "material_id": identity,
        "property": f"{group}:{slot}:Material",
    }


def set_curve(graph, op):
    """Replace every control point of an existing curve."""
    component = op.get("component", "ProfileSpline")
    if not isinstance(component, str) or not re.fullmatch(
        r"[A-Za-z_][A-Za-z_0-9]*(?:/[A-Za-z_][A-Za-z_0-9]*)*", component
    ):
        raise GraphError("Invalid curve component path")
    props = [
        p
        for p in graph._node(op["node_id"]).findall("Properties/*")
        if p.findtext("Name") == op["name"]
    ]
    if len(props) != 1:
        raise GraphError(f"Unknown or ambiguous property: {op['name']}")
    curves = props[0].findall(component)
    if len(curves) != 1 or any(child.tag != "ControlPoint" for child in curves[0]):
        raise GraphError(f"{op['name']} has no curve at {component}")
    points = op["points"]
    if not isinstance(points, list) or not 2 <= len(points) <= MAX_CURVE_POINTS:
        raise GraphError(f"Provide 2..{MAX_CURVE_POINTS} curve points")
    previous = -math.inf
    cleaned = []
    for point in points:
        if (
            not isinstance(point, list)
            or len(point) != 2
            or any(type(v) not in (int, float) or not math.isfinite(v) for v in point)
        ):
            raise GraphError("Each curve point must be [x, y] with finite numbers")
        x, y = float(point[0]), float(point[1])
        if not 0 <= x <= 1 or x <= previous:
            raise GraphError("Curve x values must increase from 0 to 1")
        previous = x
        cleaned.append((x, y))
    curve = curves[0]
    for child in list(curve):
        curve.remove(child)
    for x, y in cleaned:
        point = ET.SubElement(curve, "ControlPoint")
        for tag, value in (("X", x), ("Y", y), ("TangentX", 1), ("TangentY", 0), ("Length", 0)):
            ET.SubElement(point, tag).text = repr(value) if isinstance(value, float) else str(value)
    return {"op": "set_curve", "node_id": op["node_id"], "name": op["name"], "points": len(cleaned)}


OPERATIONS = {
    "add_material": (add_material, MATERIAL_FIELDS),
    "set_material": (set_material, {"node_id", "material", "slot", "group"}),
    "set_curve": (set_curve, {"node_id", "name", "component", "points"}),
}
