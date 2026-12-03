import gzip
import json
import math
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

import dcc_mcp_speedtree
from dcc_mcp_speedtree.graph import GraphError
from dcc_mcp_speedtree.graph_assets import OPERATIONS as MATERIAL_OPERATIONS
from dcc_mcp_speedtree.graph_view import OPERATIONS as VIEW_OPERATIONS
from dcc_mcp_speedtree.node_tools import edit_graph, inspect_nodes
from dcc_mcp_speedtree.spines import OPERATIONS as SPINE_OPERATIONS

CAMERA_KEYS = [f"m_vecPivot_{i}" for i in range(3)] + [f"m_vecCameraToPivot_{i}" for i in range(3)]
TRANSFORM = "".join(f"<transform_{r}_{c}>0</transform_{r}_{c}>" for r in range(4) for c in range(4))
PROPERTIES = (
    "Viewport:Show overlay",
    "Viewport:Show labels",
    "Viewport:Show light",
    "Viewport:Show height",
    "Viewport:Show axis indicator",
    "Viewport:Show ground",
    "Viewport:Show grid",
    "Viewport:Background:Style",
    "Viewport:Background:Color",
)


def prop(name, value="1"):
    return f"<Property><Name>{name}</Name><Value>{value}</Value></Property>"


def project(path, nodes=""):
    camera = "".join(f"<{k}>0</{k}>" for k in CAMERA_KEYS)
    xml = (
        '<SpeedTree Version="8"><Window><Name>t</Name><Extra>'
        f"<Projection_Upper_Right><Camera>{camera}"
        f"<Special_Camera_Attributes>{TRANSFORM}</Special_Camera_Attributes></Camera>"
        "</Projection_Upper_Right><Current_Projection>0</Current_Projection></Extra>"
        f"<Properties>{''.join(prop(n) for n in PROPERTIES)}</Properties></Window>"
        "<DrawFlags8><DrawFlags>3615</DrawFlags></DrawFlags8>"
        "<Fan><Hidden>false</Hidden></Fan>"
        "<Light><Properties>"
        f"{prop('Environment:Ambient:Intensity', '0.75')}"
        f"{prop('Environment:Directional:Intensity', '2')}</Properties></Light>"
        '<Generators><Generator Type="Tree"><GUID>root</GUID><Name>Tree</Name>'
        "<Properties /></Generator>"
        '<Generator Type="Branch"><GUID>limb</GUID><Name>Limb</Name><Properties />'
        f"</Generator></Generators><Nodes>{nodes}</Nodes></SpeedTree>"
    )
    path.write_bytes(gzip.compress(xml.encode()))
    return path


def node(generator, name):
    return (
        f'<Node Type="Branch"><GeneratorGUID>{generator}</GeneratorGUID>'
        f"<Name>{name}</Name><Extra /><Properties /></Node>"
    )


def test_set_view_aims_the_saved_camera_and_hides_overlays(tmp_path):
    source = project(tmp_path / "a.spm")
    result = edit_graph(
        source,
        tmp_path / "b.spm",
        [
            {
                "op": "set_view",
                "azimuth": 225,
                "elevation": 10,
                "distance": 30,
                "target": [1, 2, 8],
                "background": [0.6, 0.6, 0.6],
                "overlays": False,
                "ambient": 1.8,
                "sun": 1.3,
            }
        ],
    )
    eye = result["operations"][0]["eye"]
    a, e = math.radians(225), math.radians(10)
    expected = [
        1 + 30 * math.cos(a) * math.cos(e),
        2 + 30 * math.sin(a) * math.cos(e),
        8 + 30 * math.sin(e),
    ]
    assert eye == pytest.approx(expected, abs=1e-3)

    root = ET.fromstring(gzip.decompress((tmp_path / "b.spm").read_bytes()))
    camera = root.find("Window/Extra/Projection_Upper_Right/Camera")
    rows = [
        [float(camera.findtext(f"Special_Camera_Attributes/transform_{r}_{c}")) for c in range(3)]
        for r in range(4)
    ]
    right, up, back, position = rows
    # an orthonormal, right-handed frame looking from the eye at the target
    cross = [
        right[1] * up[2] - right[2] * up[1],
        right[2] * up[0] - right[0] * up[2],
        right[0] * up[1] - right[1] * up[0],
    ]
    assert cross == pytest.approx(back, abs=1e-5)
    assert right[2] == pytest.approx(0) and up[2] > 0
    assert position == pytest.approx(expected, abs=1e-3)
    assert float(camera.findtext("m_vecPivot_2")) == 8
    assert root.findtext("Window/Extra/Current_Projection") == "2"
    values = {p.findtext("Name"): p.findtext("Value") for p in root.iter("Property")}
    assert values["Viewport:Show overlay"] == "false" and values["Viewport:Show labels"] == "0"
    assert values["Viewport:Background:Style"] == "1"
    assert values["Viewport:Background:Color"] == "ff999999"
    assert values["Environment:Ambient:Intensity"] == "1.8"
    assert root.findtext("DrawFlags8/DrawFlags") == str(3615 & ~512)
    assert root.findtext("Fan/Hidden") == "true"


@pytest.mark.parametrize(
    "op",
    [
        {"op": "set_view", "elevation": 95},
        {"op": "set_view", "distance": 0},
        {"op": "set_view", "target": [0, 0]},
        {"op": "set_view", "background": "night"},
        {"op": "set_view", "overlays": "no"},
        {"op": "set_view", "fov": 30},
        {"op": "set_view", "projection": "iso"},
    ],
)
def test_invalid_view_is_rejected(tmp_path, op):
    with pytest.raises(GraphError):
        edit_graph(project(tmp_path / "a.spm"), tmp_path / "b.spm", [op])


def test_set_view_needs_a_saved_viewport(tmp_path):
    bare = tmp_path / "bare.spm"
    bare.write_bytes(
        gzip.compress(
            b'<SpeedTree Version="8"><Generators><Generator Type="Tree"><GUID>r</GUID>'
            b"<Name>Tree</Name><Properties /></Generator></Generators></SpeedTree>"
        )
    )
    with pytest.raises(GraphError, match="viewport"):
        edit_graph(bare, tmp_path / "b.spm", [{"op": "set_view"}])


def test_inspect_nodes_reads_where_the_modeler_placed_each_generator(tmp_path):
    source = project(
        tmp_path / "a.spm",
        nodes=(
            node("limb", "Limb_node_(X:1.5, Y:-2, Z:3.25)")
            + node("limb", "Limb_node_(X:-4., Y:0., Z:1e-05)")
            + node("gone", "Other_node_(X:0., Y:0., Z:0.)")
            + node("limb", "not a position")
        ),
    )
    found = inspect_nodes(source)
    assert found["generated"] is True
    [limb] = found["generators"]
    assert limb["name"] == "Limb" and limb["count"] == 2
    assert limb["min"] == [-4.0, -2.0, 0.0] and limb["max"] == [1.5, 0.0, 3.25]
    assert inspect_nodes(project(tmp_path / "c.spm"))["generated"] is False


def test_edit_graph_schema_accepts_every_supported_operation_and_field():
    tools = Path(dcc_mcp_speedtree.__file__).parent / "skills/speedtree-nodes/tools.yaml"
    tool = next(
        t
        for t in json.loads(tools.read_text(encoding="utf-8"))["tools"]
        if t["name"] == "edit_graph"
    )
    item = tool["input_schema"]["properties"]["operations"]["items"]
    operations = {**MATERIAL_OPERATIONS, **VIEW_OPERATIONS, **SPINE_OPERATIONS}
    assert set(operations) <= set(item["properties"]["op"]["enum"])
    fields = set().union(*(f for _, f in operations.values()))
    assert fields <= set(item["properties"])


@pytest.mark.parametrize("shown, index", [("front", "1"), ("side", "3"), ("top", "0")])
def test_set_view_can_show_an_orthographic_view(tmp_path, shown, index):
    result = edit_graph(
        project(tmp_path / "a.spm"), tmp_path / "b.spm", [{"op": "set_view", "projection": shown}]
    )
    assert result["operations"][0]["projection"] == shown
    root = ET.fromstring(gzip.decompress((tmp_path / "b.spm").read_bytes()))
    assert root.findtext("Window/Extra/Current_Projection") == index


def test_capture_projects_turns_a_hand_drawn_trunk_for_the_side(tmp_path):
    import base64
    import struct

    from dcc_mcp_speedtree.graph_view import capture_projects

    source = project(tmp_path / "a.spm", nodes=node("limb", "Limb_node_(X:0., Y:0., Z:0.)"))
    root = ET.fromstring(gzip.decompress(source.read_bytes()))
    links = ET.SubElement(root, "Links")
    link = ET.SubElement(links, "Link")
    for tag, text in (("SourceGUID", "root"), ("TargetGUID", "limb"), ("GUID", "k")):
        ET.SubElement(link, tag).text = text
    source.write_bytes(gzip.compress(ET.tostring(root)))
    drawn = tmp_path / "b.spm"
    edit_graph(
        source, drawn, [{"op": "draw_spine", "node_id": "Limb", "points": [[0, 0, 0], [3, 0, 8]]}]
    )

    (front_label, front, _), (side_label, side, how) = capture_projects(drawn.read_bytes())[0]
    assert (front_label, side_label) == ("front", "side") and "turned" in how

    def controls(raw):
        tree = ET.fromstring(gzip.decompress(raw))
        text = tree.find("Nodes/Node/Extra/HandDrawn/TransformedControlPoints").text
        data = base64.b64decode(text)
        values = struct.unpack(f"<{len(data) // 4}f", data)
        return [values[i : i + 3] for i in range(0, len(values), 3)]

    for (x, y, z), (x2, y2, z2) in zip(controls(front), controls(side)):
        assert (x2, y2, z2) == pytest.approx((y, -x, z), abs=1e-5)
    assert ET.fromstring(gzip.decompress(side)).findtext("Window/Extra/Current_Projection") == "1"
